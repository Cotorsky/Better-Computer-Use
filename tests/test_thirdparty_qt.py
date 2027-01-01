"""Synthetic Qt only. Never address a user application or its input desktop."""

from contextlib import nullcontext
from copy import deepcopy
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from bcu import thirdparty as qt, thirdparty_rules as policy


def ruleset():
    shared = {
        "executable": r"C:\Apps\Viewer.exe", "window_class": "Qt6QWindowIcon",
        "client": "CUIAutomation8", "framework": "Qt",
    }
    result = []
    for name in ("toggle", "select", "scroll", "value"):
        info = qt._sample_request(name)
        action = info["action"]
        role, widget = policy.SPECS[action][:2]
        rule = dict(shared, action=action, rule=name, role=role, widget_class=widget,
                    selector=info["selector"])
        if name == "toggle":
            rule["caption"] = "Show outline"
        if name == "select":
            rule["items"] = {"2": "Example 02"}
        result.append(rule)
    return {"version": 1, "rules": result}


def parse(doc):
    return policy.parse_rules(json.dumps(doc).encode())


class Rules(unittest.TestCase):
    def test_empty_does_not_probe_or_start_a_worker(self):
        self.assertEqual(parse({"version": 1, "rules": []})[0], {})
        with patch.dict(os.environ, BCU_QT_RULES=""), patch.object(qt, "_scoped") as run:
            self.assertEqual(qt.qt_action(None, "qt.check", {"rule": "test", "checked": True})["error"],
                             "QT_RULE_REQUIRED")
            run.assert_not_called()

    def test_exact_fields_and_no_arbitrary_text_replace(self):
        for action, params in [
            ("qt.check", {"checked": 1}), ("qt.check", {"checked": True, "pid": 4}),
            ("qt.select", {"index": 160}), ("qt.select", {"index": True}),
            ("qt.scroll", {"lines": 0}), ("qt.scroll", {"lines": -11}),
            ("qt.append", {"text": "a\nb"}), ("qt.append", {"text": "x"*257}),
            ("qt.append", {"text": "\u202e"}), ("qt.set", {"text": "overwrite"}),
        ]:
            self.assertFalse(qt.valid_qt(action, dict(params, rule="Example")))
        self.assertTrue(qt.valid_qt("qt.append", {"rule": "value", "text": "中文"}))
        self.assertFalse(qt.valid_qt("qt.append", {"rule": "*", "text": "sample"}))
        self.assertTrue(qt.valid_qt("qt.scroll", {"rule": "list", "lines": -2}))

    def test_rule_shape_and_no_wildcards(self):
        doc = ruleset()
        self.assertEqual(len(parse(doc)[0]), 4)
        for key, bad in (
            ("framework", "Chrome"), ("role", "Button"), ("action", "qt.set"),
            ("window_class", "*"), ("window_class", "Qt5QWindowIcon"),
            ("selector", "abc"), ("widget_class", "QLineEdit"), ("client", "AutomationElement"),
            ("command", 101), ("executable", "Viewer.exe"), ("executable", r"C:\Apps\*.exe"),
        ):
            sample = deepcopy(doc)
            sample["rules"][0][key] = bad
            with self.subTest(key=key), self.assertRaises(ValueError):
                parse(sample)
        with self.assertRaises(ValueError):
            policy.parse_rules(b'{"version":1,"rules":[],"rules":[]}')
        with self.assertRaises(ValueError):
            parse({"version": 1, "rules": [doc["rules"][0], doc["rules"][0]]})

    def test_immutable_guard_binds_process_and_parameters(self):
        root = {"image": r"C:\Apps\Viewer.exe", "window_class": "Qt6QWindowIcon", "birth": 17}
        params = {"rule": "value", "text": "中文"}
        with patch.object(policy, "rules", return_value=parse(ruleset())):
            _, key = qt._authorized(root, "qt.append", params, None)
            guard = {"stamp": key, "identity": "a"*64}
            for changed, data in ((dict(root, birth=18), params), (root, dict(params, text="other"))):
                with self.assertRaisesRegex(qt._Stop, "PREVIEW_STALE"):
                    qt._authorized(changed, "qt.append", data, guard)
            with self.assertRaisesRegex(qt._Stop, "QT_RULE_REQUIRED"):
                qt._authorized(dict(root, image=r"C:\New\Viewer.exe"), "qt.append", params, guard)
            with self.assertRaisesRegex(qt._Stop, "QT_OPTION_NOT_ALLOWED"):
                qt._authorized(root, "qt.select", {"rule": "select", "index": 0}, None)

    def test_no_managed_client_in_the_write_process(self):
        action = qt._script()
        self.assertNotIn("Add-Type -AssemblyName UIAutomationClient", action)
        self.assertIn("client.SetAutoFocus(0)", action)
        self.assertIn("PatternAs(id, ref iid)", action)
        self.assertIn("CompareEndpoints", action)
        self.assertIn("wanted = original + suffix", action)
        self.assertNotIn("provider.Set(suffix)", action)
        self.assertNotIn("SetForegroundWindow", action)
        self.assertNotIn("SendInput", action)
        self.assertNotIn("Clipboard", action)
        self.assertIn("Add-Type -AssemblyName UIAutomationClient", qt._script(verify=True))
        fixture = (Path(qt.__file__).parent / "thirdparty_sample.py").read_text("utf8")
        self.assertNotIn("from bcu", fixture)
        self.assertNotIn("socket", fixture)
        self.assertNotIn(".connect(", fixture)

    def test_target_activation_and_user_switch_are_distinct_failures(self):
        for attribute, reason in (("activation_changed", "QT_TARGET_ACTIVATED"),
                                  ("foreground_changed", "QT_FOREGROUND_CHANGED")):
            with self.assertRaisesRegex(qt._Stop, reason):
                qt._validate_output({"ok": False, attribute: True})
        with self.assertRaisesRegex(qt._Stop, "QT_CARET_AT_END_REQUIRED"):
            qt._validate_output({"ok": False, "native_stage": "caret"})

    def test_scoped_preview_apply_and_revocation(self):
        from bcu import control_native
        model = Mock()
        model.foreground_changes = 0
        model.focus_changes = 3
        model.background_only.return_value = 112
        model.concurrency = {"external_focus_events": 4, "external_foreground_switches": 0}
        model.root.return_value = {
            "image": r"C:\Apps\Viewer.exe", "window_class": "Qt6QWindowIcon", "birth": "22",
        }
        model.watch.side_effect = lambda *args: nullcontext(lambda: None)
        target = SimpleNamespace(hwnd=212, pid=213, class_name="Qt6QWindowIcon")
        args = (target, "qt.append", {"rule": "value", "text": "中文"})
        default = dict(ok=True, stage="verified", checks=4, initially_active=False, activation_changed=False,
                       foreground_changed=False, keyboard_focus_changed=False, focus_events=0, foreground_events=0,
                       auto_focus=False, before=8, desired=10, method="Value", extra="private document")
        with (patch.object(control_native, "NativeControls", return_value=model),
              patch.object(qt.sys, "platform", "win32"), patch.object(policy, "rules", return_value=parse(ruleset())),
              patch.object(qt, "_run") as run):
            run.return_value = dict(default, attempted=False, identity="a"*64)
            preview = qt.qt_action(*args)
            self.assertTrue(preview["ok"], preview)
            self.assertEqual(preview["focus_changes_seen"], 3)
            self.assertEqual(preview["concurrency"]["external_focus_events"], 4)
            self.assertNotIn("private", str(preview))
            run.return_value = dict(default, attempted=True, after=10)
            applied = qt.qt_action(*args, guard=preview["guard"])
            self.assertTrue(applied["verified"])
            self.assertEqual(applied["after"], 10)
            run.return_value = dict(default, attempted=True, auto_focus=True, after=10)
            self.assertTrue(qt.qt_action(*args, guard=preview["guard"])["outcome_unknown"])
            with patch.object(policy, "rules", return_value=({}, "")):
                self.assertEqual(qt.qt_action(*args, guard=preview["guard"])["error"], "QT_RULE_REQUIRED")
            self.assertEqual(run.call_count, 3)


@unittest.skipUnless(os.name == "nt" and os.environ.get("BCU_TEST_THIRDPARTY_QT") == "1",
                     "Opt-in stock PySide6 on a non-input Windows desktop only")
class StockQtTests(unittest.TestCase):
    def test_pure_com_and_independent_readback(self):
        result = qt.qt_probe()
        self.assertTrue(result["ok"], result)
        self.assertFalse(result["interactive_desktop_writes"])
        expected = {"toggle": (0, 1), "select": (0, 2), "scroll": (0, 3), "value": (8, 10)}
        self.assertEqual(len(result["operations"]), 4)
        for op in result["operations"]:
            change = op["apply"]
            self.assertEqual((change["before"], change["after"]), expected[op["operation"]])
            self.assertFalse(change["auto_focus"])
            self.assertEqual(change["focus_events"] + change["foreground_events"], 0)
            self.assertFalse(op["readback"]["attempted"])
            self.assertEqual(op["readback"]["after"], change["after"])

    def test_selection_and_middle_caret_block_append(self):
        for initial in ("selection", "middle"):
            with self.subTest(initial=initial), tempfile.TemporaryDirectory() as temp:
                result = qt._isolated(qt._runtime(), "value", Path(temp), initial=initial)
                self.assertFalse(result["ok"])
                self.assertEqual(result["preview"]["native_stage"], "caret")
                self.assertFalse(result["preview"]["attempted"])
