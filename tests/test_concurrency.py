"""Pure event replay. No Windows API calls or changes to the user's desktop."""
from contextlib import contextmanager
import json
import os
import queue
import sys
import threading
import unittest
from unittest.mock import patch

from bcu import scroll

FG = scroll._FOREGROUND
FOCUS = scroll._FOCUS
TARGET_PID, TARGET_CHILD = 303, 31


class ScriptedDesktop(scroll._Desktop):
    """All handles are integers in a model. No real event is generated or read."""

    def __init__(self):
        # Never initialize the native desktop. All observations come from this map.
        self.windows = {
            10: (1001, 101), 11: (1001, 101), 12: (1001, 101),
            20: (2002, 202), 21: (2002, 202),
            30: (3003, 303), 31: (3004, 303), 32: (3005, 303),
        }
        self.fg = 10
        self.focus = {0: (10, 11), 3003: (None, None), 3004: (None, None)}
        self.root = 30
        self.root_owners = {11: 10, 12: 10, 21: 20, 31: 30}
        self.foreground_changes = self.focus_changes = 0
        self.list_item_focus_events = self.source_accessibility_events = 0
        self.foreground_events = dict(same=0, other=0, target=0, unavailable=0)
        self.expected_list_item = None
        self.strict_after_invoke = False
        self.write_attempted = False
        self.packets = queue.SimpleQueue()
        self.opened = self.closed = False
        self.hook_thread = None
        self.sample_changed = threading.Event()

    def owner(self, hwnd):
        if hwnd not in self.windows:
            raise scroll._Stop("TARGET_CHANGED")
        return self.windows[hwnd]

    def foreground(self):
        return self.fg

    def _focus_state(self, thread):
        state = self.focus[thread]
        if thread == 3004 and state != (None, None):
            self.sample_changed.set()
        return state

    def _ancestor(self, hwnd, kind):
        if kind == 3:
            return self.root_owners.get(hwnd, hwnd)
        return self.root

    @contextmanager
    def hooks(self, callback):
        self.opened = True
        self.hook_thread = threading.get_ident()

        def process():
            while True:
                try:
                    packet = self.packets.get_nowait()
                except queue.Empty:
                    return
                callback(*packet)
        try:
            yield process
        finally:
            self.closed = True

    def push(self, event, hwnd, obj=0, child=0, tid=None):
        thread = tid if tid is not None else self.windows.get(hwnd, (0, 0))[0]
        self.packets.put((event, hwnd, obj, child, thread))


# A trace is (event, handle, object id, child id), with the state at the final drain.
# These include unchanged controls as well as independent real focus transitions.
_EXTERNAL = {
    "idle": ([], 10, 11),
    "A_to_B": ([(FG, 20, 0, 0)], 20, 21),
    "A_to_B_to_A": ([(FG, 20, 0, 0), (FG, 10, 0, 0)], 10, 11),
    "field_change": ([(FOCUS, 12, -4, 0)], 10, 12),
    "field_roundtrip": ([(FOCUS, 12, -4, 0), (FOCUS, 11, -4, 0)], 10, 11),
    "virtual_item": ([(FOCUS, 11, -4, 2)], 10, 11),
    "other_app_accessibility": ([(FOCUS, 21, -4, 2)], 10, 11),
    "switch_then_focus": ([(FG, 20, 0, 0), (FOCUS, 21, -4, 0)], 20, 21),
}


def _legacy(events, fg, focused):
    """Replay the 0.4 global-change stop rule for these non-target traces."""
    d = ScriptedDesktop()
    d.fg, d.focus[0] = fg, (fg, focused)
    for event, h, obj, child in events:
        if event == FG:
            if h != 10 or fg != 10:
                d.foreground_changes += 1
        elif d.owner(h)[1] == 101:
            # Old focus hook only covered the original foreground and target.
            d._source_event(h, obj, child, 10, (10, 11))
    return bool(d.foreground_changes or d.focus_changes or fg != 10 or focused != 11)


def replay():
    """Compare decisions for identical inputs. These are scenarios, not field rates."""
    rows = {}
    for name, (events, fg, focused) in _EXTERNAL.items():
        d = ScriptedDesktop()
        try:
            with d.watch(TARGET_PID, TARGET_CHILD) as check:
                d.fg, d.focus[0] = fg, (fg, focused)
                for packet in events:
                    d.push(*packet)
                check()
        except scroll._Stop:
            pass
        rows[name] = {"old_stopped": _legacy(events, fg, focused),
                      "new_stopped": bool(d.concurrency["blocked_by"]),
                      "expected_events": len(events), "observed_events": d.concurrency["events_seen"]}
    return rows


class ConcurrencyTests(unittest.TestCase):
    def test_all_external_events_accounted_for_without_unnecessary_stops(self):
        result = replay()
        self.assertEqual(sum(row["old_stopped"] for row in result.values()), 5)
        self.assertFalse(any(row["new_stopped"] for row in result.values()))
        for name, row in result.items():
            with self.subTest(case=name):
                self.assertEqual(row["observed_events"], row["expected_events"])

    def test_burst_keeps_all_counts_and_returns_no_identity(self):
        d = ScriptedDesktop()
        with d.watch(TARGET_PID, TARGET_CHILD) as check:
            for _ in range(100):
                for event, h in ((FG, 20), (FOCUS, 21), (FG, 10), (FOCUS, 11)):
                    d.push(event, h)
            check()
        report = scroll._event_report(d)
        stats = report["concurrency"]
        self.assertEqual(stats["events_seen"], 400)
        self.assertEqual(stats["external_focus_events"], 200)
        self.assertEqual(stats["external_foreground_events"], 200)
        self.assertEqual(sum(d.foreground_events.values()), 200)
        self.assertEqual((d.foreground_changes, d.focus_changes), (200, 200))
        for key in ("hwnd", "pid", "title", "executable", "process_name"):
            self.assertNotIn(key, json.dumps(report))
        self.assertTrue(d.opened and d.closed)

    def test_transient_target_activation_remains_latched_after_return(self):
        d = ScriptedDesktop()
        with self.assertRaisesRegex(scroll._Stop, "TARGET_IN_FOREGROUND"):
            with d.watch(TARGET_PID, TARGET_CHILD) as check:
                d.push(FG, 30)
                d.push(FG, 10)
                check()
        self.assertEqual(d.concurrency["events_seen"], 2)
        self.assertEqual(d.concurrency["target_foreground_events"], 1)
        self.assertTrue(d.closed)

    def test_same_process_other_window_and_focus_rejected(self):
        for event, hwnd, error in ((FG, 32, "TARGET_IN_FOREGROUND"),
                                   (FOCUS, 32, "TARGET_FOCUS_CHANGED"),
                                   (FOCUS, 31, "TARGET_FOCUS_CHANGED")):
            d = ScriptedDesktop()
            with self.subTest(event=event, hwnd=hwnd), self.assertRaisesRegex(scroll._Stop, error):
                with d.watch(TARGET_PID, TARGET_CHILD) as check:
                    d.push(event, hwnd)
                    check()

    def test_invalid_event_or_indeterminate_owner_stops_even_if_state_unchanged(self):
        for event, hwnd, sender in ((FG, 0, 0), (FOCUS, None, 1001), (FG, 999, 1001),
                                    (FG, 20, 0), (FOCUS, 11, 3022)):
            d = ScriptedDesktop()
            with (self.subTest(case=(event, hwnd, sender)),
                  patch.object(scroll, "_event_thread_pid", return_value=303),
                  self.assertRaisesRegex(scroll._Stop, "EVENT_OWNER_UNAVAILABLE")):
                with d.watch(TARGET_PID, TARGET_CHILD) as check:
                    d.push(event, hwnd, tid=sender)
                    check()
            self.assertEqual(d.concurrency["unknown_events"], 1)

    def test_known_second_notification_thread_from_same_external_process(self):
        d = ScriptedDesktop()
        with patch.object(scroll, "_event_thread_pid", return_value=101):
            with d.watch(TARGET_PID, TARGET_CHILD) as check:
                d.push(FOCUS, 11, tid=1002)
                check()
        self.assertEqual(d.concurrency["external_focus_events"], 1)
        self.assertIsNone(d.concurrency["blocked_by"])

    def test_target_foreground_detected_without_a_callback(self):
        d = ScriptedDesktop()
        with self.assertRaisesRegex(scroll._Stop, "TARGET_IN_FOREGROUND"):
            with d.watch(TARGET_PID, TARGET_CHILD) as check:
                d.fg = 32
                check()

    def test_helper_process_owned_by_target_is_not_an_independent_app(self):
        d = ScriptedDesktop()
        d.root_owners[20] = 30
        with self.assertRaisesRegex(scroll._Stop, "TARGET_IN_FOREGROUND"):
            with d.watch(TARGET_PID, TARGET_CHILD) as check:
                d.push(FG, 20)
                check()
        self.assertEqual(d.concurrency["target_foreground_events"], 1)

    def test_focus_on_target_in_global_gui_snapshot_is_not_external(self):
        d = ScriptedDesktop()
        with self.assertRaisesRegex(scroll._Stop, "TARGET_FOCUS_CHANGED"):
            with d.watch(TARGET_PID, TARGET_CHILD) as check:
                d.focus[0] = (10, 31)
                check()

    def test_continuous_sampling_runs_while_consumer_is_blocked(self):
        d = ScriptedDesktop()
        with self.assertRaisesRegex(scroll._Stop, "TARGET_FOCUS_CHANGED"):
            with d.watch(TARGET_PID, TARGET_CHILD):
                self.assertNotEqual(threading.get_ident(), d.hook_thread)
                d.focus[3004] = (30, 31)
                self.assertTrue(d.sample_changed.wait(timeout=1))
                d.focus[3004] = (None, None)
        self.assertEqual(d.concurrency["target_thread_changes"], 1)
        self.assertTrue(d.closed)

    def test_root_thread_change_or_parent_replacement_also_stops(self):
        for sample, code in (("root", "TARGET_FOCUS_CHANGED"), ("ancestor", "TARGET_CHANGED")):
            d = ScriptedDesktop()
            with self.subTest(case=sample), self.assertRaisesRegex(scroll._Stop, code):
                with d.watch(TARGET_PID, TARGET_CHILD) as check:
                    if sample == "root":
                        d.focus[3003] = (30, 30)
                    else:
                        d.root = 32
                    check()

    def test_no_active_desktop(self):
        d = ScriptedDesktop()
        d.fg = None
        with self.assertRaisesRegex(scroll._Stop, "NO_ACTIVE_DESKTOP"):
            with d.watch(TARGET_PID, TARGET_CHILD):
                self.fail("No action permitted")
        self.assertTrue(d.closed)

    def test_only_exact_list_notification_is_allowed(self):
        d = ScriptedDesktop()
        with self.assertRaisesRegex(scroll._Stop, "TARGET_FOCUS_CHANGED"):
            with d.watch(TARGET_PID, TARGET_CHILD) as check:
                d.expected_list_item = (31, 7)
                d.push(FOCUS, 31, -4, 7)
                check()
                self.assertEqual(d.list_item_focus_events, 1)
                d.push(FOCUS, 31, -4, 8)
                check()
        self.assertEqual(d.concurrency["target_focus_events"], 1)
        self.assertEqual(d.concurrency["list_item_events"], 1)

    def test_callback_activation_is_ambiguous_after_dispatch_but_not_before(self):
        d = ScriptedDesktop()
        with self.assertRaisesRegex(scroll._Stop, "INVOKE_ACTIVATION_UNCERTAIN"):
            with d.watch(TARGET_PID, TARGET_CHILD) as check:
                d.strict_after_invoke = True
                d.push(FG, 20)
                d.fg, d.focus[0] = 20, (20, 21)
                check()
                d.write_attempted = True
                d.push(FG, 10)
                check()
        self.assertEqual(d.concurrency["external_foreground_events"], 2)

    def test_hook_failure_is_not_a_permission_to_continue(self):
        d = ScriptedDesktop()
        with patch.object(d, "hooks", side_effect=RuntimeError("simulated")):
            with self.assertRaisesRegex(scroll._Stop, "FOCUS_MONITOR_UNAVAILABLE"):
                with d.watch(TARGET_PID, TARGET_CHILD):
                    self.fail("Guard unexpectedly started")


@unittest.skipUnless(sys.platform == "win32" and os.getenv("BCU_TEST_CONCURRENCY") == "1",
                     "Opt in to a pair of private offscreen samples")
class NativeSampleTests(unittest.TestCase):
    def test_replay_during_real_scroll_only_inside_the_test_observer(self):
        """Real control, real hooks, and explicitly simulated independent events.

        No WinEvent is emitted to Windows. No external program is activated.
        """
        from bcu import desktop
        with scroll._fixture() as target, scroll._fixture() as other:
            self.assertNotEqual(target["pid"], other["pid"])
            binding = desktop.bind_window(**target)["binding"]
            try:
                controls = desktop.inspect_controls(binding)["controls"]
                child = next(c["hwnd"] for c in controls if c["class_name"] == "ListBox")
                direction = ("down", 3)
                preview = scroll.scroll_window(target["hwnd"], target["pid"], child, *direction)
                self.assertTrue(preview["ok"], preview)
                replayed = []

                class WithReplay(scroll._Desktop):
                    @contextmanager
                    def hooks(self, notify):
                        with super().hooks(notify) as pump:
                            def process():
                                pump()
                                if self.write_attempted and not replayed:
                                    tid, pid = self.owner(other["hwnd"])
                                    if pid != other["pid"]:
                                        raise scroll._Stop("SAMPLE_CHANGED")
                                    for evt in (FG, FOCUS):
                                        notify(evt, other["hwnd"], 0, 0, tid)
                                        replayed.append(evt)
                            yield process

                d = WithReplay()
                self.assertEqual(d.owner(child)[1], target["pid"])
                self.assertEqual(d._parent(child), target["hwnd"])

                def execute(window):
                    return scroll._execute(d, window.hwnd, window.pid, child, *direction,
                                           True, preview["guard"])

                result = desktop._with_binding(binding, execute)
                self.assertTrue(result.get("verified"), result)
                self.assertEqual((result["before"], result["after"]), (0, 3))
                self.assertEqual(replayed, [FG, FOCUS])
                self.assertGreaterEqual(d.concurrency["external_foreground_events"], 1)
                self.assertGreaterEqual(d.concurrency["external_focus_events"], 1)
                self.assertEqual(d.concurrency["target_thread_changes"], 0)
                self.assertIsNone(d.concurrency["blocked_by"])
            finally:
                desktop.release_window(binding)


if __name__ == "__main__":
    unittest.main()
