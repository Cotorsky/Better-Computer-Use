"""No live window operations except the explicitly enabled independent sample."""
from contextlib import contextmanager
from copy import deepcopy
import os
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

from bcu import scroll


class _FakeDesktop:
    def __init__(self):
        self.target = {"class_name": "ListBox", "chain": [[202, 20, "ListBox", 10], [101, 20, "Root"]]}
        self.current = (0, 100, 90)
        self.moves = []
        self.write_attempted = False
        self.foreground_changes = self.focus_changes = 0
        self.background_only = Mock(return_value=1)

    def fingerprint(self, root, pid, child):
        return deepcopy(self.target)

    @contextmanager
    def watch(self, pid, child):
        def check():
            if self.focus_changes:
                raise scroll._Stop("FOCUS_CHANGED")
        yield check

    def position(self, child, name):
        return self.current

    def move(self, child, name, before, target):
        self.write_attempted = True
        self.moves.append((child, name, before, target))
        self.current = (target, *self.current[1:])


class ScrollProtocolTests(unittest.TestCase):
    def setUp(self):
        self.desktop = _FakeDesktop()
        for item in (patch.object(scroll, "_Desktop", return_value=self.desktop),
                     patch.object(scroll, "_process_birth", return_value="12345"),
                     patch.object(scroll.time, "sleep")):
            item.start()
            self.addCleanup(item.stop)

    def invoke(self, action="down", lines=5, expected=None):
        return scroll._worker(101, 30, 202, action, lines, expected is not None, expected)

    def test_invalid_requests_never_start_worker(self):
        with patch.object(scroll.subprocess, "run") as run:
            for args in (
                (1, 1, 1, "up"), (1, 2, 0xffff, "up"), (False, 2, 3, "up"),
                (0xffffffff, 2, 3, "up"), (1, 2, 3, "page"), (1, 0, 3, "up"),
                (1, 2, 3, "down", True), (1, 2, 3, "up", 11), (1, 2, 3, "down", 0),
            ):
                with self.subTest(args=args):
                    self.assertEqual(scroll.scroll_window(*args)["error"], "INVALID_ARGUMENT")
            self.assertEqual(scroll.scroll_window(1, 2, 3, "up", apply=True)["error"],
                             "SCROLL_PREVIEW_REQUIRED")
            run.assert_not_called()

    def test_preview_then_one_verified_move(self):
        preview = self.invoke()
        self.assertEqual(preview["requested"], 5)
        self.assertFalse(preview["write_attempted"])
        result = self.invoke(expected=preview["guard"])
        self.assertEqual(result["after"], 5)
        self.assertTrue(result["verified"])
        self.assertEqual(self.desktop.moves, [(202, "ListBox", 0, 5)])
        self.assertEqual(self.invoke(expected=preview["guard"])["error"], "SCROLL_PREVIEW_STALE")
        self.assertEqual(len(self.desktop.moves), 1)

    def test_clamps_at_both_ends_and_avoids_noop_messages(self):
        guard = self.invoke("up")["guard"]
        self.assertTrue(self.invoke("up", expected=guard)["at_boundary"])
        self.assertEqual(self.desktop.moves, [])
        self.desktop.current = (89, 100, 90)
        guard = self.invoke()["guard"]
        self.assertEqual(self.invoke(expected=guard)["after"], 90)

    def test_rejects_target_replacement_and_action_changes(self):
        guard = self.invoke()["guard"]
        self.assertEqual(self.invoke("up", expected=guard)["error"], "SCROLL_PREVIEW_STALE")
        self.assertEqual(self.invoke(lines=3, expected=guard)["error"], "SCROLL_PREVIEW_STALE")
        self.desktop.target["chain"][0][3] = 12
        self.assertEqual(self.invoke(expected=guard)["error"], "SCROLL_PREVIEW_STALE")
        self.assertEqual(self.desktop.moves, [])

    def test_position_change_between_validation_and_write_aborts(self):
        guard = self.invoke()["guard"]
        self.desktop.position = Mock(side_effect=[(0, 100, 90), (1, 100, 90)])
        self.assertEqual(self.invoke(expected=guard)["error"], "SCROLL_PREVIEW_STALE")
        self.assertFalse(self.desktop.write_attempted)

    def test_target_became_foreground_before_write(self):
        guard = self.invoke()["guard"]
        self.desktop.background_only.side_effect = scroll._Stop("TARGET_IN_FOREGROUND")
        result = self.invoke(expected=guard)
        self.assertEqual(result["error"], "TARGET_IN_FOREGROUND")
        self.assertFalse(result["write_attempted"])

    def test_focus_change_aborts_without_compensating_move(self):
        guard = self.invoke()["guard"]
        move = self.desktop.move

        def activated(*args):
            move(*args)
            self.desktop.focus_changes += 1

        self.desktop.move = activated
        result = self.invoke(expected=guard)
        self.assertEqual(result["error"], "FOCUS_CHANGED")
        self.assertTrue(result["outcome_unknown"])
        self.assertEqual(len(self.desktop.moves), 1)

    def test_wrong_readback_is_not_success(self):
        guard = self.invoke()["guard"]
        self.desktop.position = Mock(return_value=(0, 100, 90))
        result = self.invoke(expected=guard)
        self.assertEqual(result["error"], "SCROLL_READBACK_FAILED")
        self.assertTrue(result["outcome_unknown"])

    def test_worker_timeout_never_retries(self):
        with (patch.object(scroll.sys, "platform", "win32"),
              patch.object(scroll.subprocess, "CREATE_NO_WINDOW", 0, create=True),
              patch.object(scroll.subprocess, "run", side_effect=subprocess.TimeoutExpired("worker", 4)) as run):
            result = scroll.scroll_window(101, 30, 202, "down", 5, apply=True, expected={"test": 1})
            self.assertEqual(result["error"], "SCROLL_TIMEOUT")
            self.assertTrue(result["outcome_unknown"])
            run.assert_called_once()


class NativeGuardTests(unittest.TestCase):
    def test_exact_class_and_style_restrictions(self):
        child = 0x40000000
        scroll._validate_class("Edit", "Edit", child | 4)
        scroll._validate_class("ListBox", "ListBox", child)
        for name in ("RichEdit20W", "RICHEDIT50W"):
            scroll._validate_class(name, name, child | 4)
        for name, real, style in [
            ("Edit", "Edit", child), ("Edit", "Edit", child | 0x24),
            ("Edit", "Edit", 4), ("Edit", "CustomEdit", child | 4),
            ("ListBox", "ListBox", child | 0x10), ("ListBox", "ListBox", child | 0x20),
            ("ListBox", "ListBox", child | 0x200), ("ListBox", "ListBox", child | 0x2000),
            ("ComboLBox", "ComboLBox", child), ("RichEdit20A", "RichEdit20A", child | 4),
            ("RichEdit20W", "RichEdit20W", child), ("RICHEDIT50W", "RICHEDIT50W", child | 0x24),
        ]:
            with self.subTest(name=name, style=style), self.assertRaises(scroll._Stop):
                scroll._validate_class(name, real, style)

    def test_foreground_same_pid_rejected(self):
        d = object.__new__(scroll._Desktop)
        d.foreground = Mock(return_value=10)
        d.owner = Mock(return_value=(42, 30))
        with self.assertRaisesRegex(scroll._Stop, "TARGET_IN_FOREGROUND"):
            d.background_only(30)

    def test_foreign_nested_parent_rejected(self):
        d = object.__new__(scroll._Desktop)
        d._ancestor = Mock(return_value=101)
        d._child = d._visible = d._enabled = Mock(return_value=True)
        d._minimized = Mock(return_value=False)
        d.owner = Mock(side_effect=[(1, 30), (2, 99)])
        d._parent = Mock(return_value=303)
        d._style = Mock(return_value=0x40000004)
        d._id = Mock(return_value=1)

        def name(hwnd, buf, size):
            buf.value = "Edit"
            return len(buf.value)

        d._real = d._class = name
        with self.assertRaisesRegex(scroll._Stop, "TARGET_MISMATCH"):
            d.fingerprint(101, 30, 202)

    def test_standard_messages_only(self):
        d = object.__new__(scroll._Desktop)
        d._send = Mock()
        d.write_attempted = False
        for msg, wparam, lparam in [(0x000D, 0, 0), (0x000C, 0, 0), (0x999, 0, 0),
                                    (scroll._LB_SET_TOP, 4, 0), (scroll._EM_SCROLL, 0, 1),
                                    (scroll._EM_TOP, 12, 0)]:
            with self.assertRaisesRegex(scroll._Stop, "INVALID_CONTROL_MESSAGE"):
                d._number(202, msg, wparam, lparam)
        d._send.assert_not_called()

    def test_password_mask_rejected_before_position(self):
        d = object.__new__(scroll._Desktop)
        d._number = Mock(return_value=42)
        with self.assertRaisesRegex(scroll._Stop, "UNSUPPORTED_EDIT"):
            d.position(202, "Edit")
        d._number.assert_called_once_with(202, scroll._EM_PASSWORD)

    def test_each_control_uses_its_own_vertical_scroll_command(self):
        d = object.__new__(scroll._Desktop)
        d._number = Mock(return_value=1)
        d.move(202, "Edit", 9, 4)
        d._number.assert_called_once_with(202, scroll._EM_SCROLL, 0, -5)
        d._number = Mock(return_value=0)
        d.move(203, "ListBox", 9, 4)
        d._number.assert_called_once_with(203, scroll._LB_SET_TOP, 4, 0)

    def test_rich_edit_uses_lines_even_when_the_scrollbar_uses_pixels(self):
        d = object.__new__(scroll._Desktop)
        d._number = Mock(side_effect=[0, 100, 5])

        def pixels(_, bar, output):
            self.assertEqual(bar, 1)
            output._obj.maximum = 1449
            output._obj.page = 167
            output._obj.position = 72
            return True

        d._scroll = pixels
        self.assertEqual(d.position(302, "RICHEDIT50W"), (5, 100, 99))
        self.assertEqual(d.pixel_range, [1449, 167, 72])
        self.assertFalse(d.at_bottom)

    def test_only_expected_list_item_accessibility_event_is_classified_separately(self):
        d = object.__new__(scroll._Desktop)
        d.expected_list_item = (12, 4)
        d.list_item_focus_events = d.focus_changes = d.foreground_changes = 0
        d._event(scroll._FOCUS, 12, -4, 4)
        self.assertEqual(d.list_item_focus_events, 1)
        self.assertEqual(d.focus_changes, 0)
        for event in ((12, -4, 3), (11, -4, 4), (12, 0, 4), (12, -4, 0)):
            d._event(scroll._FOCUS, *event)
        self.assertEqual(d.focus_changes, 4)

    def test_background_action_does_not_mask_key_focus_change(self):
        d = object.__new__(scroll._Desktop)
        d.source_accessibility_events=d.focus_changes=0
        d.foreground=lambda: 42
        d._focus_state=lambda tid: (42, 45)
        d._source_event(45, -4, 3, 42, (42, 45))
        self.assertEqual((d.source_accessibility_events,d.focus_changes),(1,0))
        for event in ((45, -4, 0), (47,-4,2), (45,0,2)):
            d._source_event(*event,42,(42,45))
        d._focus_state=lambda tid:(42, 47)
        d._source_event(45, -4, 3, 42, (42, 45))
        self.assertEqual(d.focus_changes,4)


@unittest.skipUnless(sys.platform == "win32" and os.getenv("BCU_LIVE_SCROLL") == "1",
                     "Explicit opt-in for the independent off-screen sample")
class ScrollLiveTests(unittest.TestCase):
    def test_existing_window(self):
        report = scroll.self_test()
        self.assertTrue(report["ok"], report)
        self.assertTrue(report["separate_process"])
        self.assertEqual(report["positions"], {kind: [0, 5, 0] for kind in
                                               ("Edit", "ListBox", "RichEdit20W", "RICHEDIT50W")})
        self.assertIsNone(report["concurrency"]["blocked_by"])
        self.assertEqual(report["concurrency"]["target_foreground_events"], 0)
        self.assertEqual(report["concurrency"]["target_focus_events"], 0)
        self.assertEqual(report["concurrency"]["target_thread_changes"], 0)
        self.assertEqual(report["concurrency"]["unknown_events"], 0)
        self.assertLessEqual(report["foreground_changes_seen"],
                             report["concurrency"]["external_foreground_events"])
        self.assertLessEqual(report["focus_changes_seen"],
                             report["concurrency"]["external_focus_events"])

    def test_plan_roundtrip_on_the_independent_sample(self):
        from bcu import desktop, live

        with scroll._fixture() as sample, patch.dict(
                os.environ, BCU_WINDOW_ACTIONS="scroll.down,scroll.up"):
            attachment = desktop.bind_window(sample["hwnd"], sample["pid"])
            self.assertTrue(attachment["ok"], attachment)
            binding = attachment["binding"]
            try:
                items = desktop.inspect_controls(binding)["controls"]
                child = next(c["hwnd"] for c in items if c["class_name"] == "Edit")
                plans = live.WindowPlans()
                first = plans.preview(binding, "scroll.down", {"child_hwnd": child})
                self.assertTrue(first["ok"], first)
                replacement = plans.preview(binding, "scroll.down", {"child_hwnd": child, "lines": 4})
                self.assertTrue(replacement["ok"], replacement)
                self.assertEqual(plans.apply(first["plan"])["error"], "INVALID_OR_EXPIRED_PLAN")
                applied = plans.apply(replacement["plan"])
                self.assertTrue(applied["ok"], applied)
                self.assertEqual(applied["after"], 4)
                self.assertTrue(applied["verified"])
                self.assertEqual(plans.apply(replacement["plan"])["error"], "INVALID_OR_EXPIRED_PLAN")
                up = plans.preview(binding, "scroll.up", {"child_hwnd": child, "lines": 10})
                self.assertTrue(up["ok"], up)
                self.assertEqual(up["preview"]["requested"], 0)
                restored = plans.apply(up["plan"])
                self.assertTrue(restored["ok"], restored)
                self.assertEqual(restored["after"], 0)
            finally:
                desktop.release_window(binding)


if __name__ == "__main__":
    unittest.main()
