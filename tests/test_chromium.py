"""Pure package, rule and response tests. The optional isolated lab is a separate file."""
import hashlib
import io
import json
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from bcu import chromium as app
from bcu import chromium_rules as policy
from bcu import electron_native as stock
from bcu.scroll import _Stop

if __package__:
    from .test_chromium_live import _fixture_asar, _FIXTURE
else:
    from test_chromium_live import _fixture_asar, _FIXTURE


def rule(action="chromium.append", **overrides):
    base = dict(rule="notes", action=action, executable=r"C:\Sample\Panel.exe",
                archive="resources/app.asar", entry="index.html", window_class="Chrome_WidgetWin_1",
                role="Edit", automation_id="notes-input", selector="a"*64,
                exe_sha256="b"*64, archive_sha256="c"*64)
    if action == "chromium.scroll":
        base.update(role="Group", automation_id="reading-body")
    elif action == "chromium.expand":
        base.update(role="Button", automation_id="summary-target", parent_id="summary-parent",
                    panel_id="nested-panel", caption="Extra details")
    elif action == "chromium.select":
        base.update(role="ListItem", automation_id="part-one", parent_id="section-list", from_id="intro",
                    exe_sha256=stock._EXE_HASH, archive_sha256=policy._SELECTION_ARCHIVE)
    return {**base, **overrides}


def parse(*entries):
    return policy.parse_rules(json.dumps({"version": 1, "rules": list(entries)}).encode())


def response(**extra):
    return dict(ok=True, auto_focus=False, initially_active=False, activation_changed=False,
                keyboard_focus_changed=False, checks=5, focus_events=0, foreground_events=0, **extra)


class PolicyTests(unittest.TestCase):
    def test_defaults_are_empty_and_never_reuse_stock_rules(self):
        config = Path(policy.__file__).with_suffix(".json")
        self.assertEqual(policy.parse_rules(config.read_bytes())[0], {})
        with patch.dict(os.environ, BCU_ELECTRON_RULES="example", BCU_CHROMIUM_RULES=""):
            self.assertEqual(policy.rules()[0], {})
        self.assertNotIn("chromium.append", stock.ACTIONS)
        self.assertNotIn("electron.append", app.ACTIONS)

    def test_actions_have_no_arbitrary_dispatch_or_command_template(self):
        for op, params in (
            ("chromium.invoke", {"rule": "notes"}), ("chromium.click", {"rule": "notes"}),
            ("chromium.select", {"rule": "notes", "index": 2}),
            ("chromium.expand", {"rule": "notes", "expanded": 1}),
            ("chromium.expand", {"rule": "notes", "expanded": True, "caption": "Submit"}),
            ("chromium.append", {"rule": "notes", "text": "submit\r"}),
            ("chromium.append", {"rule": "notes", "text": "a"*129}),
            ("chromium.scroll", {"rule": "notes", "lines": 3}),
            ("chromium.scroll", {"rule": "notes", "lines": True}),
        ):
            self.assertFalse(app.valid(op, params))
        self.assertTrue(app.valid("chromium.select", {"rule": "notes"}))
        self.assertTrue(app.valid("chromium.append", {"rule": "notes", "text": "中文"}))
        self.assertTrue(app.valid("chromium.expand", {"rule": "notes", "expanded": False}))
        self.assertTrue(app.valid("chromium.scroll", {"rule": "notes", "lines": -1}))

    def test_browsers_are_rejected_before_worker(self):
        with patch.object(app, "_scoped") as worker:
            for exe in ("chrome.exe", "msedge.exe", "msedgewebview2.exe", "electron.exe", "brave.exe"):
                target = SimpleNamespace(executable=exe, class_name="Chrome_WidgetWin_1")
                result = app.chromium_action(target, "chromium.append", {"rule":"notes", "text":"A"})
                self.assertEqual(result["error"], "APP_OR_BROWSER_ROUTE_REQUIRED")
                with self.assertRaises(ValueError):
                    parse(rule(executable="C:\\Tools\\"+exe))
            worker.assert_not_called()

    def test_scope_is_exact_not_a_glob_or_remote_origin(self):
        for bad in (
            {"entry": "../index.html"}, {"entry": "https://example.net/"}, {"entry": "a.js"},
            {"executable": "Relative.exe"}, {"executable": r"\\server\share\app.exe"},
            {"archive": "versions/*/resources/app.asar"}, {"archive": "../resources/app.asar"},
            {"archive": "resources/app.asar:stream"}, {"window_class": "Chrome_*"},
            {"automation_id": "*"}, {"selector": "abc"}, {"extra": "input"},
        ):
            with self.assertRaises(ValueError):
                parse(rule(**bad))
        key = "versions/1.2.3-456/resources/app.asar"
        self.assertEqual(parse(rule(archive=key))[0]["notes"]["archive"], key)
        with self.assertRaises(ValueError):
            parse(rule(), rule(rule="duplicate"))
        with self.assertRaises(ValueError):
            policy.parse_rules(b'{"version":1,"rules":[],"rules":[]}')

    def test_declarative_fold_requires_parent_panel_and_benign_semantics(self):
        html = (_FIXTURE / "index.html").read_bytes()
        fold = rule("chromium.expand")
        policy.check_html(fold, html)
        for updated in (
            html.replace(b"Extra details", b"Run command"),
            html.replace(b'<span id="summary-target"', b'<span tabindex="0" id="summary-target"'),
            html.replace(b'role="button" aria-controls="nested-panel"', b'role="button" onclick="run()"'),
            html.replace(b'<summary id="summary-parent"', b'<summary id="other"'),
            html.replace(b'<div id="nested-panel"', b'<div id="wrong-panel"'),
            html.replace(b'</body>', b'<script src="commands.js"></script></body>'),
            html.replace(b'</body>', b'<form method="post"></form></body>'),
            html.replace(b'</body>', b'<iframe src="command"></iframe></body>'),
        ):
            with self.assertRaises(_Stop):
                policy.check_html(fold, updated)
        for caption in ("Send", "Execute", "Submit", "发送", "提交", "删除"):
            with self.assertRaises(ValueError):
                parse(rule("chromium.expand", caption=caption))

    def test_plain_text_only(self):
        raw = b'<input type="text" id="notes-input">'
        policy.check_html(rule(), raw)
        for data in (raw+raw, raw.replace(b"text", b"password"), raw.replace(b"text", b"submit"),
                     raw.replace(b"<input", b"<input oninput=\"send()\""), b"<div>button</div>"):
            with self.assertRaises(_Stop):
                policy.check_html(rule(), data)

    def test_selection_requires_pinned_app_code_and_finite_transitions(self):
        package = _fixture_asar(True)
        self.assertEqual(hashlib.sha256(package).hexdigest(), policy._SELECTION_ARCHIVE)
        chosen = rule("chromium.select")
        parse(chosen)
        policy.check_html(chosen, policy.archive_entry(io.BytesIO(package), "index.html"))
        changed = package.replace(b"aria-selected", b"aria-disabled", 1)
        for data in ({"archive_sha256": hashlib.sha256(changed).hexdigest()},
                     {"exe_sha256": "a"*64}, {"automation_id":"run"}, {"from_id":"part-one"},
                     {"parent_id":"other"}, {"entry":"send.html"}):
            with self.assertRaises(ValueError):
                parse({**chosen, **data})

    def test_package_is_read_without_extracting_or_following_links(self):
        original = _fixture_asar()
        entry = policy.archive_entry(io.BytesIO(original), "index.html")
        self.assertIn(b'summary-target', entry)
        for corrupt in (b"", original[:32], b"\xFF"*32, original.replace(b'"size"', b'"link"', 1),
                        original.replace(b'"size"', b'"aaaa"', 1)):
            with self.assertRaisesRegex(_Stop, "UNSUPPORTED_PACKAGE"):
                policy.archive_entry(io.BytesIO(corrupt), "index.html")
        with self.assertRaises(_Stop):
            policy.archive_entry(io.BytesIO(original), "missing.html")

    def test_marker_not_just_a_file_name_or_widget_class(self):
        with self.assertRaisesRegex(_Stop, "ELECTRON_IDENTITY_UNVERIFIED"):
            policy._hash(io.BytesIO(b"Chrome_WidgetWin_1"), True)
        sample = b"x" * (1024*1024-4) + policy._ELECTRON
        self.assertEqual(policy._hash(io.BytesIO(sample), True), hashlib.sha256(sample).hexdigest())


class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.root = dict(hwnd=110, pid=120, birth="now", window_class="Chrome_WidgetWin_1",
                         image=rule()["executable"])
        self.params = {"rule": "notes", "text": "中文🎈"}

    def test_empty_rule_set_never_calls_native_provider(self):
        invoke = Mock()
        with patch.object(policy, "rules", return_value=({}, "")):
            with self.assertRaisesRegex(_Stop, "CHROMIUM_RULE_REQUIRED"):
                app._perform(self.root, "chromium.append", self.params, None, 80, invoke)
        invoke.assert_not_called()

    def test_preview_rejects_process_text_or_policy_changes(self):
        with patch.object(policy, "verify_package", return_value="local"), patch.object(
                policy, "rules", return_value=parse(rule())) as config:
            _, stamp = app._authorize(self.root, "chromium.append", self.params, None)
            guard = {"stamp": stamp, "identity": "c"*64}
            for root, args in (({**self.root, "birth": "other"}, self.params),
                               (self.root, {**self.params, "text": "other"})):
                with self.assertRaisesRegex(_Stop, "PREVIEW_STALE"):
                    app._authorize(root, "chromium.append", args, guard)
            config.return_value = parse(rule(selector="f"*64))
            with self.assertRaisesRegex(_Stop, "PREVIEW_STALE"):
                app._authorize(self.root, "chromium.append", self.params, guard)

    def test_inspect_returns_only_candidates_without_control_values(self):
        item = dict(role="Edit", id_hash="a"*64, selector="f"*64, label="private", value=True,
                    content="private", enabled=True, focusable=False, offscreen=False)
        result = app._inventory({"nodes":[item, item], "documents":1, "truncated":False}, 5)
        self.assertFalse(result["write_authorized"])
        self.assertTrue(result["candidate_only"])
        self.assertNotIn("private", str(result))
        self.assertFalse(result["nodes"][0]["unique_in_view"])

    def test_focus_and_unknown_provider_errors_fail_closed(self):
        with self.assertRaises(_Stop):
            app._validate(response(attempted=True) | {"focus_events":1}, "apply")
        with self.assertRaisesRegex(_Stop, "LOGICAL_FOCUS_CHANGED"):
            app._validate({"ok":False, "error":"LOGICAL_FOCUS_CHANGED"}, "apply")
        with self.assertRaisesRegex(_Stop, "CHROMIUM_PROVIDER_REFUSED"):
            app._validate({"ok":False, "error":"private"}, "apply")

    def test_fresh_readback_has_no_text_and_cannot_be_skipped(self):
        invoke = Mock(side_effect=[
            response(attempted=False, before=0, identity="a"*64),
            response(attempted=True, before=0, after=4, post_identity="b"*64),
            response(attempted=False, after=3),
        ])
        with patch.object(policy, "verify_package", return_value="local"), patch.object(
                policy, "rules", return_value=parse(rule())):
            preview = app._perform(self.root, "chromium.append", self.params, None, 80, invoke)
            with self.assertRaisesRegex(_Stop, "READBACK_MISMATCH"):
                app._perform(self.root, "chromium.append", self.params, preview["guard"], 80, invoke)
        self.assertEqual(invoke.call_args.args[0]["phase"], "verify")
        self.assertEqual(invoke.call_args.args[0]["text"], "")
        self.assertEqual(invoke.call_count, 3)

    def test_pinned_page_has_no_test_bridge_or_external_calls(self):
        body = (_FIXTURE / "main.cjs").read_text("utf-8")
        for forbidden in ("preload", "ipcMain", "executeJavaScript", "sendInputEvent",
                          "remote-debugging", "openDevTools", "require('net')"):
            self.assertNotIn(forbidden, body)
        handler = (_FIXTURE / "selection.js").read_text("utf-8")
        for forbidden in ("eval(", "fetch(", "submit(", "location", "ipcRenderer", "require("):
            self.assertNotIn(forbidden, handler)
