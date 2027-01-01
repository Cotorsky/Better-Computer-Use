"""Only the explicitly enabled independent sample can touch a window."""
from contextlib import contextmanager
from copy import deepcopy
import json
import os
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

from bcu import scroll, text


class _FakeControl:
    def __init__(self):
        self.identity = {"class_name": "Edit", "chain": [[202, 4, "Edit", 101, 0x40000004]]}
        self.content = "原文"
        self.caret = 2
        self.limit = 64
        self.current = -1
        self.count = 5
        self.write_attempted = False
        self.calls = []
        self.foreground_changes = self.focus_changes = self.list_item_focus_events = 0
        self.background_only = Mock()

    def fingerprint(self, hwnd, pid, child):
        return deepcopy(self.identity)

    @contextmanager
    def watch(self, pid, child):
        def check():
            if self.foreground_changes or self.focus_changes:
                raise text._Stop("FOCUS_CHANGED")
        yield check

    def edit_state(self, child, name):
        return self.content, self.caret, self.limit

    def list_state(self, child, index):
        if index >= self.count:
            raise text._Stop("INVALID_INDEX")
        return self.count, self.current

    def append(self, child, caret, value):
        self.write_attempted = True
        self.calls.append((child, caret, value))
        self.content += value
        self.caret += text._units(value)

    def select(self, child, index):
        self.write_attempted = True
        self.calls.append((child, index))
        self.current = index


class TextProtocol(unittest.TestCase):
    def setUp(self):
        self.control = _FakeControl()
        for p in (patch.object(text, "_Control", return_value=self.control),
                  patch.object(scroll, "_process_birth", return_value="1234"),
                  patch.object(text.time, "sleep")):
            p.start()
            self.addCleanup(p.stop)

    def run_action(self, value="星海", index=None, guard=None):
        return text._worker(101, 1, "append" if index is None else "select", 202,
                            value if index is None else "", index, guard is not None, guard)

    def test_reject_invalid_inputs_without_touching_windows(self):
        with patch.object(subprocess, "run") as process:
            for value in ("", "\0", "\u0003", "x\ud800", "\ufffc", "测" * 1025,
                          "\n" * 513, "🌟" * 513, True, None):
                self.assertFalse(text.text_action(1, 2, "append", 3, text=value)["ok"])
            for index in (True, -1, 65535, 1.2, "0", None):
                self.assertFalse(text.text_action(1, 2, "select", 3, index=index)["ok"])
            for action in ("replace", "send", "paste", "submit", "clear", "copy"):
                self.assertFalse(text.text_action(1, 2, action, 3, text="x")["ok"])
            for data in ({"apply": True}, {"index": 1}, {"expected": {}}, {"apply": 1}):
                self.assertFalse(text.text_action(1, 2, "append", 3, text="x", **data)["ok"])
            self.assertFalse(text.text_action(1, 2, "select", 3, text="x", index=0)["ok"])
            self.assertFalse(text.text_action(1, 2, "append", 1, text="x")["ok"])
            self.assertFalse(text.text_action(1, 2, "append", 0xffff, text="x")["ok"])
            process.assert_not_called()

    def test_append_unicode_preserves_prefix_and_never_returns_document(self):
        value = "星海\n中文🌟"
        preview = self.run_action(value)
        self.assertTrue(preview["ok"])
        self.assertFalse(self.control.write_attempted)
        self.assertEqual(preview["append_units"], 8)
        result = self.run_action(value, guard=preview["guard"])
        self.assertTrue(result["verified"])
        self.assertTrue(result["prefix_preserved"])
        self.assertEqual(self.control.content, "原文星海\r\n中文🌟")
        for word in ("原文", "星海", "中文"):
            self.assertNotIn(word, json.dumps([preview, result], ensure_ascii=False))

    def test_guard_detects_equal_length_edits_and_different_requests(self):
        preview = self.run_action()
        self.assertEqual(self.run_action("星河", guard=preview["guard"])["error"], "TEXT_PREVIEW_STALE")
        self.control.content = "旧文"
        self.assertEqual(self.run_action(guard=preview["guard"])["error"], "TEXT_PREVIEW_STALE")
        self.assertFalse(self.control.write_attempted)

    def test_richedit_reflow_is_not_a_new_target(self):
        self.control.identity["class_name"]="RichEdit20W"
        guard=self.run_action()["guard"]
        append=self.control.append
        def reflow(*args):
            append(*args)
            self.control.identity["chain"][0][4]|=0x00200000
        self.control.append=reflow
        self.assertTrue(self.run_action(guard=guard)["verified"])

    def test_reject_style_change_outside_verified_reflow(self):
        self.control.identity["class_name"]="RICHEDIT50W"
        guard=self.run_action()["guard"]
        self.control.identity["chain"][0][4]|=0x00200000
        self.assertEqual(self.run_action(guard=guard)["error"],"TEXT_PREVIEW_STALE")
        self.assertFalse(self.control.write_attempted)
        guard=self.run_action()["guard"]
        append=self.control.append
        def other_change(*args):
            append(*args)
            self.control.identity["chain"][0][4]|=0x800
        self.control.append=other_change
        self.assertEqual(self.run_action(guard=guard)["error"],"TARGET_CHANGED")

    def test_last_moment_change_causes_refusal(self):
        guard = self.run_action()["guard"]
        self.control.edit_state = Mock(side_effect=[("原文", 2, 64), ("变化", 2, 64)])
        self.assertEqual(self.run_action(guard=guard)["error"], "TEXT_PREVIEW_STALE")
        self.assertFalse(self.control.write_attempted)

    def test_no_write_if_buffer_would_truncate(self):
        self.control.limit = 3
        self.assertEqual(self.run_action()["error"], "INSUFFICIENT_TEXT_CAPACITY")
        self.assertFalse(self.control.write_attempted)

    def test_newlines_rejected_for_single_line(self):
        self.control.identity["chain"][0][4] = 0x40000000
        self.assertEqual(self.run_action("x\ny")["error"], "SINGLE_LINE_EDIT")

    def test_failed_readback_never_overwrites_or_retries(self):
        guard = self.run_action()["guard"]

        def wrong(child, caret, value):
            self.control.write_attempted = True
            self.control.content = "变化" + value

        self.control.append = Mock(side_effect=wrong)
        result = self.run_action(guard=guard)
        self.assertEqual(result["error"], "APPEND_READBACK_FAILED")
        self.assertTrue(result["outcome_unknown"])
        self.control.append.assert_called_once()

    def test_focus_change_is_not_success(self):
        guard = self.run_action()["guard"]

        def untrusted(*args):
            self.control.write_attempted = True
            self.control.focus_changes += 1

        self.control.append = Mock(side_effect=untrusted)
        self.assertEqual(self.run_action(guard=guard)["error"], "FOCUS_CHANGED")
        self.control.append.assert_called_once()

    def test_single_selection_and_noop(self):
        self.control.identity["class_name"] = "ListBox"
        self.assertEqual(self.run_action()["error"], "CONTROL_ACTION_MISMATCH")
        self.assertEqual(self.run_action(index=5)["error"], "INVALID_INDEX")
        guard = self.run_action(index=4)["guard"]
        self.assertEqual(self.run_action(index=2, guard=guard)["error"], "TEXT_PREVIEW_STALE")
        result = self.run_action(index=4, guard=guard)
        self.assertTrue(result["verified"])
        self.assertEqual(result["selected_index"], 4)
        self.assertEqual(self.control.calls, [(202, 4)])
        noop = self.run_action(index=4)
        self.run_action(index=4, guard=noop["guard"])
        self.assertEqual(len(self.control.calls), 1)

    def test_worker_timeout_never_retries_or_exposes_input_on_command_line(self):
        secret = "请求文本"
        with (patch.object(text.sys, "platform", "win32"),
              patch.object(subprocess, "CREATE_NO_WINDOW", 0, create=True),
              patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("worker", 5)) as run):
            r = text.text_action(1, 2, "append", 3, text=secret, apply=True, expected={"state": "x"})
            self.assertTrue(r["outcome_unknown"])
            self.assertNotIn(secret, str(run.call_args.args))
            run.assert_called_once()


class NativeTextGuard(unittest.TestCase):
    def setUp(self):
        self.d = object.__new__(text._Control)
        self.d.write_attempted = False

    def test_exact_classes_and_styles(self):
        child = 0x40000000
        for name in ("Edit", "RichEdit20W", "RICHEDIT50W"):
            self.d.validate_control(name, name, child)
            for flag in (0x20, 0x800, 0x400, 0x2000, 0x8, 0x10):
                with self.assertRaises(text._Stop):
                    self.d.validate_control(name, name, child | flag)
        for flag in (0x8, 0x800, 0x4000, 0x20, 0x200):
            with self.assertRaises(text._Stop):
                self.d.validate_control("ListBox", "ListBox", child | flag)

    def test_sensitive_targets(self):
        with self.assertRaisesRegex(text._Stop, "SENSITIVE_TARGET"):
            text._safe_target("CREDENTIALUIBROKER.EXE", {"chain": [[1, 1, "Main"]]})
        with self.assertRaisesRegex(text._Stop, "SENSITIVE_TARGET"):
            text._safe_target("mock.exe", {"chain": [[1, 1, "Edit"], [3, 8, "#32770"]]})

    def test_rich_or_unknown_mode_refused_before_any_contents(self):
        self.d._number=Mock(return_value=0)
        for mode in (0,2,3,6,10,18,34):
            self.d._control_message=Mock(return_value=mode)
            with self.subTest(mode=mode), self.assertRaisesRegex(text._Stop,"RICH_RULE_REQUIRED"):
                self.d.edit_state(10,"RICHEDIT50W")
            self.d._control_message.assert_called_once_with(10,text._TEXTMODE)
            self.assertFalse(self.d.write_attempted)

    def test_password_and_selection_protection_precedes_any_content_read(self):
        self.d._number = Mock(return_value=42)
        self.d._control_message = Mock()
        with self.assertRaisesRegex(text._Stop, "MASKED_CONTROL"):
            self.d.edit_state(1, "Edit")
        self.d._control_message.assert_not_called()
        self.d._number.return_value = 0
        for packed in (-1, 0xffffffff, 0x00030001):
            self.d._control_message = Mock(return_value=packed)
            with self.assertRaisesRegex(text._Stop, "ACTIVE_OR_UNKNOWN_SELECTION"):
                self.d.edit_state(1, "Edit")
            self.d._control_message.assert_called_once_with(1, text._SELECTION)

    def test_caret_must_already_be_at_end(self):
        self.d._number = Mock(return_value=0)
        self.d._control_message = Mock(side_effect=[0x00020002, 10, 100])
        with self.assertRaisesRegex(text._Stop, "CARET_NOT_AT_END"):
            self.d.edit_state(1, "Edit")
        self.assertEqual(self.d._control_message.call_count, 3)

    def test_no_overwrite_selection_if_it_changes_immediately_before_append(self):
        self.d._number = Mock(return_value=0)
        self.d._control_message = Mock(return_value=0x00030003)
        with self.assertRaisesRegex(text._Stop, "SELECTION_CHANGED"):
            self.d.append(1, 2, "新文字")
        self.assertFalse(self.d.write_attempted)

    def test_rejects_unapproved_or_premature_messages(self):
        self.d._send = Mock()
        for msg in (0x0C, 0xB1, 0x302, 0x303, 0x100, 0x201, text._INSERT, text._LIST_SET):
            with self.assertRaisesRegex(text._Stop, "INVALID_CONTROL_MESSAGE"):
                self.d._control_message(1, msg)
        self.d._send.assert_not_called()


@unittest.skipUnless(sys.platform == "win32" and os.getenv("BCU_LIVE_TEXT") == "1",
                     "Only an explicitly requested synthetic off-screen sample")
class TextLiveTests(unittest.TestCase):
    def test_default_rich_mode_cannot_be_accessed_via_plain_append(self):
        from bcu import desktop
        with scroll._fixture("rich-fixture") as sample:
            b=desktop.bind_window(**sample)["binding"]
            try:
                children=desktop.inspect_controls(b)["controls"]
                targets=[c for c in children if c["class_name"] in scroll._RICH_EDIT]
                self.assertEqual(len(targets),2)
                for c in targets:
                    out=text.text_action(sample["hwnd"],sample["pid"],"append",c["hwnd"],text="测试")
                    self.assertEqual(out["error"],"RICH_RULE_REQUIRED",out)
                    self.assertFalse(out["write_attempted"])
            finally: desktop.release_window(b)

    def test_plan_keeps_original_text_local_and_handles_multiline_chinese(self):
        from bcu import desktop, live
        with scroll._fixture("text-fixture") as sample, patch.dict(
                os.environ, BCU_WINDOW_ACTIONS="text.append,list.select"):
            plans = live.WindowPlans()
            binding = desktop.bind_window(**sample)["binding"]
            try:
                rows = desktop.inspect_controls(binding)["controls"]
                handles = {r["control_id"]: r["hwnd"] for r in rows}
                for ident in (101, 103, 104):
                    addition = "中文追加\n下一行🌟"
                    plan = plans.preview(binding, "text.append", {
                        "child_hwnd": handles[ident], "text": addition})
                    self.assertTrue(plan.get("plan"), plan)
                    self.assertNotIn("guard", plan["preview"])
                    applied = plans.apply(plan["plan"])
                    self.assertTrue(applied.get("verified"), (ident, applied))
                    self.assertTrue(applied["prefix_preserved"])
                    self.assertFalse(plans.apply(plan["plan"])["ok"])
                    for word in ("保留原文", "中文追加"):
                        self.assertNotIn(word, json.dumps([plan, applied], ensure_ascii=False))
                selected = plans.preview(binding, "list.select", {
                    "child_hwnd": handles[102], "index": 2})
                self.assertTrue(selected.get("plan"), selected)
                applied = plans.apply(selected["plan"])
                self.assertTrue(applied.get("verified"), applied)
                self.assertEqual(applied["selected_index"], 2)
            finally:
                desktop.release_window(binding)

    def test_synthetic_append_and_selection(self):
        result = text.self_test()
        self.assertTrue(result["ok"], result)
        self.assertEqual(len(result["rejected"]), 3)
        self.assertEqual(result["verified"]["ListBox"], "index_3")
        for kind in ("Edit", "RichEdit20W", "RICHEDIT50W"):
            self.assertEqual(result["verified"][kind], "prefix_and_chinese_suffix")
        stats = result["concurrency"]
        self.assertIsNone(stats["blocked_by"])
        self.assertEqual(stats["target_foreground_events"], 0)
        self.assertEqual(stats["target_focus_events"], 0)
        self.assertEqual(stats["target_thread_changes"], 0)
        self.assertEqual(stats["unknown_events"], 0)
        self.assertLessEqual(result["foreground_changes_seen"], stats["external_foreground_events"])
        self.assertLessEqual(result["focus_changes_seen"], stats["external_focus_events"])
        if os.getenv("BCU_LIVE_TEXT_CAPTURE") == "1":
            self.assertEqual(result["changed_regions"], {name: True for name in result["verified"]})


if __name__ == "__main__":
    unittest.main()
