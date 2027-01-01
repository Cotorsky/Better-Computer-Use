"""Guard behavior, adverse controls and opt-in real Win32/UIA integration."""

from contextlib import contextmanager
from copy import deepcopy
import json
import os
import subprocess
import unittest
from unittest.mock import patch

from bcu import control, control_native, control_rules
from bcu.control_fixture import fixture, rules_for
from bcu.scroll import _Stop


def _rules():
    return rules_for({"executable": r"C:\Program Files\Example\App.exe", "window_class": "Sample"})


def _parse(doc):
    return control_rules.parse_rules(json.dumps(doc).encode())


class ControlPolicyTests(unittest.TestCase):
    def test_strict_defaults(self):
        with patch.dict(os.environ, BCU_CONTROL_RULES=""):
            self.assertEqual(control_rules.load_rules(), ({}, ""))
        with patch.object(control, "_request") as worker:
            for action, kwargs in (
                ("control.press", {}), ("control.check", {}), ("control.check", {"checked": 0}),
                ("control.select", {"index": True}), ("control.select", {"index": 1000}),
                ("control.select", {"index": -1}), ("control.invoke", {"checked": False}),
                ("control.invoke", {"index": 0}), ("control.invoke", {"apply": True}),
                ("control.invoke", {"expected": {"guard": 1}}),
            ):
                result = control.control_action(100, 200, action, 300, **kwargs)
                self.assertFalse(result["ok"])
            for invalid in (True, 0, -1, 100, 0xFFFF, 0xFFFFFFFF):
                self.assertFalse(control.control_action(100, 200, "control.invoke", invalid)["ok"])
            self.assertFalse(control.inspect_capabilities(10, 20, True)["ok"])
            worker.assert_not_called()

    def test_rules_require_concrete_identity_and_limited_semantics(self):
        doc = _rules()
        table, _ = _parse(doc)
        self.assertIsNotNone(control_rules.rule_for(
            table, r"C:\program files\example\App.exe", "Sample", 103, "control.invoke"))
        for exe, cls, cid, action in [
            ("App.exe", "Sample", 103, "control.invoke"),
            (doc["rules"][0]["executable"], "Other", 103, "control.invoke"),
            (doc["rules"][0]["executable"], "Sample", 105, "control.invoke"),
            (doc["rules"][0]["executable"], "Sample", 103, "control.check"),
        ]:
            self.assertIsNone(control_rules.rule_for(table, exe, cls, cid, action))
        for field, value in (
            ("message", 273), ("command", 102), ("caption", "Delete"),
            ("caption", "Remove"), ("caption", "Refresh now"), ("caption", "刷新并提交"),
            ("caption", "*"), ("control_id", 1), ("control_id", 0xF060),
            ("result_id", 103), ("result", {"kind": "any"}),
            ("result", {"kind": "exact_transition", "before": "0", "after": "0"}),
            ("executable", "App.exe"), ("executable", r"C:\*\App.exe"),
            ("executable", r"\\host\share\App.exe"), ("executable", r"C:\foo\..\App.exe"),
            ("window_class", "*"),
        ):
            bad = deepcopy(doc)
            bad["rules"][2][field] = value
            with self.subTest(field=field, value=value), self.assertRaisesRegex(_Stop, "INVALID_CONTROL_RULES"):
                _parse(bad)
        with self.assertRaises(_Stop):
            control_rules.parse_rules(b'{"rules":[],"version":1,"rules":[]}')
        with self.assertRaises(_Stop):
            _parse({"version": 1, "rules": doc["rules"] * 2})

    def test_native_roles_are_not_interchangeable(self):
        classify = control_native._classify
        child = 0x50000000
        self.assertEqual(classify("Button", child | 3), "control.check")
        self.assertEqual(classify("Button", child), "control.invoke")
        self.assertEqual(classify("ComboBox", child | 3), "control.select")
        for style in [1, 4, 5, 6, 7, 9, 11, 12, 0x40, 0x80]:
            self.assertIsNone(classify("Button", child | style))
        for style in [1, 2, 0x13, 0x23]:
            self.assertIsNone(classify("ComboBox", child | style))
        self.assertIsNone(classify("WindowsForms10.BUTTON", child))
        self.assertIsNone(classify("Button", 3))

    def test_semantic_match_requires_enabled_native_role(self):
        native = {"framework": "Win32", "role": "Button", "child_hwnd": 88,
                  "enabled": True, "can_invoke": True}
        self.assertTrue(control._supports(native, 88, "control.invoke"))
        for change in ({"framework": "WPF"}, {"framework": "Qt"}, {"framework": "Chrome"},
                       {"role": "Pane"}, {"child_hwnd": 0}, {"enabled": False}, {"can_invoke": False}):
            self.assertFalse(control._supports({**native, **change}, 88, "control.invoke"))

    def test_unknown_worker_outcome_is_not_retried(self):
        with (patch.object(control.sys, "platform", "win32"),
              patch.object(subprocess, "CREATE_NO_WINDOW", 0, create=True),
              patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("test", 9)) as run):
            value = control.control_action(10, 20, "control.invoke", 30, apply=True,
                                           expected={"fixture": True})
            self.assertEqual(value["error"], "CONTROL_TIMEOUT")
            self.assertTrue(value["outcome_unknown"])
            run.assert_called_once()


class _FixtureModel:
    source_accessibility_events = 0
    foreground_events = {}
    def __init__(self):
        self.write_attempted = False
        self.focus_changes = self.foreground_changes = 0
        self.value = 0
        self.label = "Refresh"
        self.change_focus = False
        self.update = True
        self.birth = "started"
        self.writes = 0

    def root(self, hwnd, pid):
        return {"window_class": "Sample", "image": _rules()["rules"][0]["executable"],
                "birth": self.birth, "pid": pid, "hwnd": hwnd}

    def describe(self, root, child):
        return {"action": "control.invoke", "control_id": 103, "child_hwnd": child}

    def result_control(self, root, rule):
        return {"child_hwnd": 104}

    def caption(self, child):
        return self.label

    def state(self, info, rule, companion, checked, index, after=False):
        return self.value, self.value + 1, None

    def apply_one(self, *args):
        self.write_attempted = True
        self.writes += 1
        self.value += int(self.update)
        self.focus_changes += int(self.change_focus)

    def background_only(self, pid):
        return 5

    @contextmanager
    def watch(self, *args):
        def check():
            if self.focus_changes:
                raise _Stop("FOCUS_CHANGED")
        yield check


class GuardTests(unittest.TestCase):
    def setUp(self):
        self.model = _FixtureModel()
        self.rules = _parse(_rules())
        self.node = {"framework": "Win32", "role": "Button", "child_hwnd": 30,
                     "enabled": True, "can_invoke": True}
        for mock in (patch.object(control, "NativeControls", return_value=self.model),
                     patch.object(control_rules, "load_rules", side_effect=lambda: self.rules),
                     patch.object(control, "_uia", return_value={"nodes": [self.node]}),
                     patch.object(control.time, "sleep")):
            mock.start()
            self.addCleanup(mock.stop)

    def call(self, expected=None):
        return control._worker("action", [10, 20, "control.invoke", 30, expected is not None,
                                          expected, None, None])

    def test_missing_rule_only_returns_setup(self):
        self.rules = {}, ""
        result = self.call()
        self.assertTrue(result["ok"])
        self.assertFalse(result["authorized"])
        self.assertFalse(result["enabled"])
        self.assertIsNone(result["guard"])
        self.assertNotIn("App.exe", str(result))
        self.assertEqual(self.call({"bogus": True})["error"], "CONTROL_RULE_REQUIRED")
        self.assertFalse(self.model.write_attempted)

    def test_state_changed_and_rules_revoked(self):
        expected = self.call()["guard"]
        self.model.birth = "new instance"
        self.assertEqual(self.call(expected)["error"], "CONTROL_PREVIEW_STALE")
        self.model.birth = "started"
        self.rules = (self.rules[0], "new file")
        self.assertEqual(self.call(expected)["error"], "CONTROL_PREVIEW_STALE")
        self.rules = {}, ""
        self.assertFalse(self.call(expected)["ok"])
        self.assertFalse(self.model.write_attempted)

    def test_bad_label_or_missing_uia_refused(self):
        self.model.label = "Delete"
        self.assertEqual(self.call()["error"], "BUTTON_NOT_ALLOWED")
        self.model.label = "Refresh"
        self.node["role"] = "Pane"
        self.assertEqual(self.call()["error"], "CONTROL_UIA_MISMATCH")
        self.assertFalse(self.model.write_attempted)

    def test_confirmed_once_then_no_repeat_against_changed_state(self):
        guard = self.call()["guard"]
        result = self.call(guard)
        self.assertTrue(result["verified"])
        self.assertTrue(self.model.strict_after_invoke)
        self.assertEqual(result["after"], 1)
        self.assertEqual(self.call(guard)["error"], "CONTROL_PREVIEW_STALE")
        self.assertEqual(self.model.writes, 1)

    def test_no_result_is_not_a_success(self):
        self.model.update = False
        result = self.call(self.call()["guard"])
        self.assertEqual(result["error"], "CONTROL_READBACK_FAILED")
        self.assertTrue(result["outcome_unknown"])
        self.assertEqual(self.model.writes, 1)

    def test_delayed_notification_is_polled_without_resending(self):
        guard = self.call()["guard"]
        self.model.update = False
        states = iter([(0, 1, None)] * 4 + [(1, 2, None)])
        self.model.state = lambda *args, **kwargs: next(states)
        result = self.call(guard)
        self.assertTrue(result["verified"])
        self.assertEqual(result["after"], 1)
        self.assertEqual(self.model.writes, 1)

    def test_focus_change_stops_no_reverse_or_retry(self):
        self.model.change_focus = True
        result = self.call(self.call()["guard"])
        self.assertEqual(result["error"], "FOCUS_CHANGED")
        self.assertTrue(result["outcome_unknown"])
        self.assertEqual(self.model.writes, 1)


@unittest.skipUnless(os.name == "nt" and os.getenv("BCU_TEST_CONTROLS") == "1",
                     "Only the isolated, off-screen standard-control fixture")
class RealControls(unittest.TestCase):
    def test_real_controls_and_negative_paths(self):
        import win32gui
        from bcu.scroll import _Desktop
        observer = _Desktop()
        with fixture() as sample, observer.watch(sample["pid"], sample["hwnd"]) as check:
            w, pid, ids = sample["hwnd"], sample["pid"], sample["ids"]
            result = control.inspect_capabilities(w, pid)
            self.assertTrue(result["ok"], result)
            roles = {n["control_id"]: n["role"] for n in result["nodes"] if n["rule_present"]}
            self.assertEqual(roles, {101: "CheckBox", 102: "ComboBox", 103: "Button"})
            self.assertNotIn("Show preview", str(result))
            for cid, action, options, before, after in (
                (101, "control.check", {"checked": True}, False, True),
                (102, "control.select", {"index": 1}, 0, 1),
                (103, "control.invoke", {}, 0, 1),
            ):
                args = w, pid, action, ids[cid]
                preview = control.control_action(*args, **options)
                self.assertTrue(preview["ok"], preview)
                self.assertEqual(preview["before"], before)
                self.assertFalse(preview["write_attempted"])
                changed = control.control_action(*args, **options, apply=True, expected=preview["guard"])
                self.assertTrue(changed["ok"], changed)
                self.assertTrue(changed["verified"])
                self.assertEqual(changed["after"], after)
                stats = changed["concurrency"]
                self.assertIsNone(stats["blocked_by"])
                self.assertEqual(stats["target_foreground_events"], 0)
                self.assertEqual(stats["target_focus_events"], 0)
                self.assertEqual(stats["target_thread_changes"], 0)
                self.assertEqual(stats["unknown_events"], 0)
                self.assertLessEqual(changed["foreground_changes_seen"], stats["external_foreground_events"])
                self.assertLessEqual(changed["focus_changes_seen"], stats["external_focus_events"])
            self.assertEqual(win32gui.GetWindowText(ids[104]), "1")
            for cid, action, params, reason in (
                (105, "control.invoke", {}, "BUTTON_NOT_ALLOWED"),
                (106, "control.invoke", {}, "CONTROL_UNSUPPORTED"),
                (107, "control.check", {"checked": True}, "CONTROL_UNSUPPORTED"),
                (108, "control.select", {"index": 1}, "CONTROL_UNSUPPORTED"),
                (102, "control.select", {"index": 2}, "ITEM_MISSING_OR_AMBIGUOUS"),
            ):
                denied = control.control_action(w, pid, action, ids[cid], **params)
                self.assertEqual(denied.get("error"), reason, denied)
                self.assertFalse(denied["write_attempted"])
            self.assertEqual(win32gui.GetWindowText(ids[104]), "1")
            check()
        self.assertIsNone(observer.concurrency["blocked_by"])
        self.assertEqual(observer.concurrency["target_thread_changes"], 0)
        self.assertEqual(observer.concurrency["target_foreground_events"], 0)
        self.assertEqual(observer.concurrency["target_focus_events"], 0)
