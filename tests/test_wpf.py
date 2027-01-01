"""WPF authorization tests. Optional integration tests use private desktops only."""

import json
import os
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from bcu import wpf, wpf_rules as policy


WINDOW = "HwndWrapper[Sample.exe;;806aab24-d2b2-44d5-a15a-b52793f8bd09]"
EXE = r"C:\Example\Viewer.exe"


def example():
    entries = []
    for op in ("toggle", "select", "scroll", "value"):
        data = wpf._sample_request(op)
        action = data["action"]
        role, widget = policy.SPECS[action][:2]
        record = dict(rule=op, executable=EXE, window_class=WINDOW,
                      role=role, widget_class=widget, action=action, framework="WPF",
                      client="CUIAutomation8", selector=data["selector"])
        if op == "toggle":
            record["caption"] = "Show outline"
        if op == "select":
            record["items"] = {"2": "Example 02"}
        entries.append(record)
    return {"version": 1, "rules": entries}


def parse(doc):
    return policy.parse_rules(json.dumps(doc).encode())


class WpfPolicy(unittest.TestCase):
    def test_empty_by_default_and_independent_of_other_frameworks(self):
        self.assertEqual(parse({"version": 1, "rules": []})[0], {})
        with (patch.dict(os.environ, BCU_WPF_RULES="", BCU_QT_RULES="other.json"),
              patch.object(wpf, "_scoped") as worker):
            result = wpf.wpf_action(None, "wpf.append", {"rule": "note", "text": "中文"})
            self.assertEqual("WPF_RULE_REQUIRED", result["error"])
            worker.assert_not_called()

    def test_rule_scope_and_verbs(self):
        self.assertEqual(set(parse(example())[0]), {"toggle", "select", "scroll", "value"})
        for key, invalid in (
            ("role", "Button"), ("widget_class", "QCheckBox"), ("framework", "Qt"),
            ("selector", "abc"), ("executable", "Viewer.exe"), ("executable", r"\\server\share\Viewer.exe"),
            ("action", "qt.check"), ("action", "wpf.invoke"), ("client", "Other"),
            ("window_class", "HwndWrapper[*]"), ("message", 123),
        ):
            sample = example()
            sample["rules"][0][key] = invalid
            with self.subTest(key=key), self.assertRaises(ValueError):
                parse(sample)
        with self.assertRaises(ValueError):
            policy.parse_rules(b'{"version":1,"rules":[],"rules":[]}')
        doc = example()
        doc["rules"].append(dict(doc["rules"][0], rule="same_target"))
        with self.assertRaises(ValueError):
            parse(doc)

    def test_parameters_are_strict(self):
        self.assertTrue(wpf.valid_wpf("wpf.scroll", {"rule": "viewer", "lines": -1}))
        self.assertTrue(wpf.valid_wpf("wpf.append", {"rule": "viewer", "text": "中文"}))
        for action, data in (
            ("wpf.check", {"checked": 1}), ("wpf.scroll", {"lines": 2}),
            ("wpf.scroll", {"lines": False}), ("wpf.select", {"index": 160}),
            ("wpf.append", {"text": "next\nline"}), ("wpf.append", {"text": "abc", "clear": True}),
            ("wpf.replace", {"text": "any"}), ("wpf.select", {"index": 0, "hwnd": 10}),
        ):
            self.assertFalse(wpf.valid_wpf(action, dict(data, rule="viewer")))

    def test_rejects_new_process_window_or_different_suffix(self):
        root = {"window_class": WINDOW, "image": EXE, "birth": "101"}
        data = {"rule": "value", "text": "中文"}
        with patch.object(policy, "rules", return_value=parse(example())):
            _, stamp = wpf._authorized(root, "wpf.append", data, None)
            token = {"stamp": stamp, "identity": "b"*64}
            for window, params in ((dict(root, birth="102"), data),
                                   (dict(root, window_class=WINDOW.replace("806a", "806b")), data),
                                   (dict(root, image=r"C:\Other\Viewer.exe"), data),
                                   (root, dict(data, text="different"))):
                with self.assertRaises(wpf._Stop):
                    wpf._authorized(window, "wpf.append", params, token)
            with self.assertRaisesRegex(wpf._Stop, "WPF_OPTION_NOT_ALLOWED"):
                wpf._authorized(root, "wpf.select", {"rule": "select", "index": 0}, None)

    def test_strict_monitor_and_script_separation(self):
        script = wpf._script()
        for token in ("SetAutoFocus(0)", "PatternAs(id, ref iid)", "CompareEndpoints",
                      "BCU_WPF_RULES", "wanted = original + suffix", "Get<Scroll>(element,10004).Step(2,"):
            self.assertIn(token, script)
        for token in ("Add-Type -AssemblyName UIAutomationClient", "BCU_QT_RULES",
                      "SendInput", "SetForegroundWindow", "Clipboard", "qt.append"):
            self.assertNotIn(token, script)
        self.assertIn("Add-Type -AssemblyName UIAutomationClient", wpf._script(verify=True))
        for item, error in (({"ok": True, "auto_focus": True}, "WPF_GUARD_FAILED"),
                            ({"ok": False, "native_stage": "caret"}, "WPF_CARET_AT_END_REQUIRED"),
                            ({"ok": False, "activation_changed": True}, "WPF_TARGET_ACTIVATED")):
            with self.assertRaisesRegex(wpf._Stop, error):
                wpf._validate_output(item)

    def test_real_counters_survive_refusal_and_late_foreground_switch(self):
        from bcu import control_native, thirdparty
        for module, prefix in ((wpf, "WPF"), (thirdparty, "QT")):
            desktop = SimpleNamespace(
                foreground_changes=2, focus_changes=3,
                concurrency={"external_foreground_events": 4, "external_foreground_switches": 2,
                             "external_focus_changes": 1, "samples": 80})
            with (self.subTest(prefix=prefix), patch.object(module.sys, "platform", "win32"),
                  patch.object(control_native, "NativeControls", return_value=desktop),
                  patch.object(module, "_guarded", return_value={"ok": True, "write_attempted": True})):
                result = module._scoped(900, 901, 60)
                self.assertFalse(result["ok"])
                self.assertEqual(prefix + "_FOREGROUND_CHANGED", result["error"])
                self.assertTrue(result["outcome_unknown"])
                self.assertEqual(2, result["foreground_changes_seen"])
                self.assertEqual(3, result["focus_changes_seen"])
                self.assertEqual(desktop.concurrency, result["concurrency"])
                self.assertIsNot(desktop.concurrency, result["concurrency"])
                failed = module._monitor_result(desktop, {"ok": False, "error": "TARGET_CHANGED"}, prefix)
                self.assertEqual("TARGET_CHANGED", failed["error"])
                self.assertEqual(2, failed["concurrency"]["external_foreground_switches"])


@unittest.skipUnless(os.name == "nt" and os.getenv("BCU_TEST_WPF") == "1",
                     "Opt-in, disposable, non-input desktop WPF fixtures only")
class WpfPrivateDesktop(unittest.TestCase):
    def test_stock_wpf_controls(self):
        result = wpf.wpf_probe()
        self.assertTrue(result["ok"], result)
        self.assertFalse(result["interactive_desktop_writes"])
        expected = {"toggle": (0, 1), "select": (0, 2), "scroll": (0, 1), "value": (8, 10)}
        self.assertEqual(len(result["operations"]), 4)
        for item in result["operations"]:
            change, second = item["apply"], item["readback"]
            self.assertEqual((change["before"], change["after"]), expected[item["operation"]])
            self.assertEqual(change["after"], second["after"])
            self.assertFalse(change["auto_focus"])
            self.assertFalse(second["attempted"])
            self.assertEqual(0, change["focus_events"] + change["foreground_events"])

    def test_blank_chinese_input_and_private_controls(self):
        with tempfile.TemporaryDirectory() as temp:
            result = wpf._isolated("value", Path(temp), initial="blank")
            self.assertTrue(result["ok"], result)
            self.assertEqual(0, result["apply"]["before"])
            self.assertEqual(2, result["readback"]["after"])
        with tempfile.TemporaryDirectory() as temp:
            info = wpf._isolated("value", Path(temp), passive=True)
            self.assertTrue(info["ok"])
            self.assertFalse(info["attempted"])
            # The form includes two ordinary TextBoxes plus a separate PasswordBox.
            self.assertEqual(2, sum(n["role"] == "Edit" for n in info["nodes"]))
            self.assertNotIn("Original", str(info))

    def test_selection_caret_and_readonly_rejection(self):
        for initial in ("selection", "middle", "readonly"):
            with self.subTest(initial=initial), tempfile.TemporaryDirectory() as temp:
                result = wpf._isolated("value", Path(temp), initial=initial)
                self.assertFalse(result["ok"])
                self.assertFalse(result["preview"]["attempted"])
                if initial != "readonly":
                    self.assertEqual("caret", result["preview"]["native_stage"])
