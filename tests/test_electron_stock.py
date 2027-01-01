"""Native Electron policy tests. No real windows unless explicitly running the private sample."""
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from bcu import electron_native as native
from scripts import probe_electron_stock as stock


def _rule(**changes):
    base = dict(rule="demo", executable=r"C:\trusted\electron.exe",
                window_class="Chrome_WidgetWin_1", document=r"C:\trusted\index.html",
                document_sha256="a"*64, role="Edit", automation_id="notes",
                selector="b"*64, action="electron.append")
    return {**base, **changes}


def _policy(*rules):
    return native.parse_rules(json.dumps({"version": 1, "rules": list(rules)}).encode())


def _report(**extra):
    return dict(ok=True, auto_focus=False, initially_active=False, checks=4,
                activation_changed=False, keyboard_focus_changed=False,
                focus_events=0, foreground_events=0, **extra)


class NativeElectronTests(unittest.TestCase):
    def setUp(self):
        self.root = dict(hwnd=12, pid=34, birth="1234", image=_rule()["executable"],
                         window_class="Chrome_WidgetWin_1")
        self.params = {"rule": "demo", "text": "测试🌟"}

    def test_default_rule_set_is_empty(self):
        source = Path(native.__file__).with_name("electron_native_rules.json")
        self.assertEqual(native.parse_rules(source.read_bytes())[0], {})
        with patch.dict(os.environ, BCU_ELECTRON_RULES=""):
            with self.assertRaisesRegex(native._Stop, "ELECTRON_RULE_REQUIRED"):
                native._authorize(self.root, "electron.append", self.params, None)

    def test_rule_uniqueness_and_scope(self):
        self.assertIn("demo", _policy(_rule())[0])
        for key, value in (
            ("executable", r"C:\trusted\chrome.exe"), ("executable", r"C:\trusted\msedge.exe"),
            ("document", r"\\server\docs\foo.html"), ("document", r"C:\a\..\b.html"),
            ("document", "https://example.com/"), ("document", r"C:\doc.js"),
            ("action", "electron.toggle"), ("action", "electron.select"),
            ("selector", "*"), ("role", "Group"), ("automation_id", ""),
            ("window_class", "Chrome_WidgetWin_*"), ("arbitrary", "value"),
        ):
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                _policy(_rule(**{key: value}))
        with self.assertRaises(ValueError):
            _policy(_rule(), _rule(rule="another"))
        with self.assertRaises(ValueError):
            native.parse_rules(b'{"version":1,"rules":[], "rules":[]}')

    def test_non_electron_hosts_blocked_before_native_call(self):
        for exe in ("msedge.exe", "chrome.exe", "Code.exe"):
            frame = SimpleNamespace(executable=exe, class_name="Chrome_WidgetWin_1")
            self.assertEqual(native.electron_action(
                frame, "electron.append", self.params)["error"], "EXPECTED_STOCK_ELECTRON")

    def test_rejects_arbitrary_operations_unbounded_steps_and_nontext(self):
        self.assertTrue(native.valid("electron.append", self.params))
        self.assertTrue(native.valid("electron.scroll", {"rule": "demo", "lines": -1}))
        for value in (0, 1.0, True, 2, -5):
            self.assertFalse(native.valid("electron.scroll", {"rule": "demo", "lines": value}))
        for text in ("", " ", "a\tb", "x\n", "\ud800", "x\x00", "a"*129):
            self.assertFalse(native.valid("electron.append", {"rule": "demo", "text": text}))
        self.assertFalse(native.valid("electron.invoke", {"rule": "demo"}))
        self.assertFalse(native.valid("electron.append", {**self.params, "url": "file:///x"}))

    def test_only_static_unambiguous_enabled_plain_inputs(self):
        # Test HTML classification independently of the OS drive check. The
        # opt-in real sample also exercises path canonicalization.
        with (tempfile.TemporaryDirectory(dir=".") as tmp,
              patch.object(native, "_check_file", side_effect=lambda path: path.stat())):
            file = Path(tmp).absolute() / "index.html"

            def markup(html):
                file.write_bytes(html.encode())
                return _rule(document=str(file), document_sha256=hashlib.sha256(html.encode()).hexdigest())

            good = '<input id="notes" type="text">'
            native._document(markup(good))
            for html in ('<input id="notes" type="password">', '<input id="notes" disabled>',
                         '<input id="notes" type="hidden">', good + good, '<input id="other">',
                         '<textarea id="notes"></textarea>', '<input id="notes" oninput="f()">'):
                with self.assertRaisesRegex(native._Stop, "UNSAFE_HTML_CONTROL"):
                    native._document(markup(html))
            item = markup(good)
            file.write_text("changed", encoding="ascii")
            with self.assertRaisesRegex(native._Stop, "DOCUMENT_CHANGED"):
                native._document(item)

    def test_all_guard_changes_are_terminal(self):
        report = _report(attempted=True)
        native._validate(report, "apply")
        for field, value in (("auto_focus", True), ("initially_active", True),
                             ("activation_changed", True), ("keyboard_focus_changed", True),
                             ("foreground_events", 1), ("focus_events", 1), ("checks", 1)):
            with self.assertRaisesRegex(native._Stop, "ELECTRON_GUARD_FAILED"):
                native._validate({**report, field: value}, "apply")

    def test_preview_is_bound_to_policy_content_and_process(self):
        with patch.object(native, "_document"), patch.object(native, "_rules", return_value=_policy(_rule())) as rules:
            _, stamp = native._authorize(self.root, "electron.append", self.params, None)
            guard = {"stamp": stamp, "identity": "c"*64}
            for root, params in ((dict(self.root, birth="different"), self.params),
                                 (self.root, dict(self.params, text="other"))):
                with self.assertRaisesRegex(native._Stop, "PREVIEW_STALE"):
                    native._authorize(root, "electron.append", params, guard)
            rules.return_value = _policy(_rule(selector="c"*64))
            with self.assertRaisesRegex(native._Stop, "PREVIEW_STALE"):
                native._authorize(self.root, "electron.append", self.params, guard)

    def test_second_process_readback_has_no_write_or_text_payload(self):
        def invoke(req):
            seen.append(req)
            if req["phase"] == "preview":
                return _report(attempted=False, before=0, identity="d"*64)
            if req["phase"] == "apply":
                return _report(attempted=True, before=0, after=4, post_identity="e"*64)
            return _report(attempted=False, after=4)
        seen = []
        with patch.object(native, "_document"), patch.object(native, "_rules", return_value=_policy(_rule())):
            preview = native._perform(self.root, "electron.append", self.params, None, 80, invoke)
            result = native._perform(self.root, "electron.append", self.params, preview["guard"], 80, invoke)
        self.assertTrue(result["verified"])
        self.assertEqual([req["phase"] for req in seen], ["preview", "apply", "verify"])
        self.assertEqual(seen[-1]["text"], "")
        self.assertEqual(seen[-1]["identity"], "e"*64)
        self.assertNotIn(self.params["text"], str(result))

    def test_inventory_redacts_labels_paths_and_values(self):
        report = {"truncated": False, "nodes": [
            dict(role="Edit", selector="1"*64, id_hash="2"*64, enabled=True,
                 offscreen=False, value="private", path="private", label="private")
        ]}
        self.assertNotIn("private", str(native._inventory(report, 80)))

    def test_fixture_has_no_page_scripts_or_control_bridge(self):
        source = stock._FIXTURE.read_text(encoding="utf-8")
        for forbidden in ("preload", "ipcMain", "executeJavaScript", "sendInputEvent",
                          "debugger.attach", "remote-debugging-port", "openDevTools"):
            self.assertNotIn(forbidden, source.replace("injected preload", ""))
        page = stock._FIXTURE.with_name("index.html").read_text(encoding="utf-8")
        self.assertNotIn("<script", page.lower())
        self.assertIn("default-src 'none'", page)
        self.assertIn("showInactive()", source)
        self.assertIn("SetAutoFocus(0)", native._script())
        self.assertNotIn("UIAutomationClient,", native._script())

    def test_passive_option_cannot_route_to_strict_writes(self):
        with self.assertRaisesRegex(stock._Stop, "STRICT_OPTIONS_UNSUPPORTED"):
            stock.probe("strict", passive=True)

    def test_nonmatching_provider_response_cannot_claim_success(self):
        with patch.object(native, "_document"), patch.object(native, "_rules", return_value=_policy(_rule())):
            attempt = Mock(return_value=_report(attempted=False, before=0, identity="f"*64))
            guard = native._perform(self.root, "electron.append", self.params, None, 80, attempt)["guard"]
            attempt.return_value = _report(attempted=True, before=0, after=1, post_identity="f"*64)
            with self.assertRaisesRegex(native._Stop, "TEXT_READBACK_FAILED"):
                native._perform(self.root, "electron.append", self.params, guard, 80, attempt)
            self.assertEqual(attempt.call_count, 2)


@unittest.skipUnless(sys.platform == "win32" and os.getenv("BCU_TEST_ELECTRON_STOCK") == "1",
                     "Requires the pinned Electron 41.0.0 x64 lab runtime; private desktop only.")
class IsolatedElectronTests(unittest.TestCase):
    def test_rules_preview_apply_and_independent_verification(self):
        report = stock.probe("strict")
        self.assertTrue(report["ok"], report)
        blank, existing, scroll = report["operations"]
        self.assertEqual(blank["result"]["after"], 6)
        self.assertEqual(existing["error"], "END_POSITION_UNAVAILABLE")
        self.assertTrue(all(not s["attempted"] for s in existing["phases"]))
        self.assertGreater(scroll["result"]["after"], scroll["result"]["before"])
        for row in (blank, scroll):
            self.assertTrue(row["result"]["independent_readback"])
            self.assertEqual(len(row["phases"]), 4)
            self.assertTrue(all(s["auto_focus"] is False and s["focus_events"] == 0
                                and s["foreground_events"] == 0 for s in row["phases"]))
