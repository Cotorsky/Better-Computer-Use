"""Opt-in Shell writes are confined to a synthetic hidden view, never a user window."""
import os
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from bcu import explorer as ex

if __package__:
    from .test_concurrency import ScriptedDesktop, FG
else:
    from test_concurrency import ScriptedDesktop, FG


class _ShellEvents(ScriptedDesktop):
    """Simulated Explorer target and two pre-existing unrelated programs."""

    def __init__(self):
        super().__init__()
        self.windows[40] = (4004, 404)
        self.minimized = False
        self.classes = {10: "WindowA", 20: "WindowB", 30: "CabinetWClass",
                        32: "Other", 40: "CabinetWClass"}

    def _minimized(self, hwnd):
        return self.minimized

    def top_level(self, hwnd):
        if hwnd not in self.classes:
            return None
        return self.owner(hwnd), self.owner(hwnd), self.classes[hwnd]

    def initial_windows(self):
        return {hwnd: self.top_level(hwnd) for hwnd in self.classes}

    def is_app(self, hwnd):
        return hwnd in self.classes


class ShellConcurrency(unittest.TestCase):
    def setUp(self):
        self.d = _ShellEvents()
        self.guard = ex._ShellMonitor(self.d, 303, 30)

    def test_switches_between_existing_non_shell_windows_are_not_an_error(self):
        with self.guard.running():
            self.d.fg, self.d.focus[0] = 20, (20, 21)
            self.d.push(FG, 20)
            self.guard.check()
            self.d.fg, self.d.focus[0] = 10, (10, 11)
            self.d.push(FG, 10)
            self.guard.check()
        self.assertEqual(self.d.foreground_changes, 2)
        self.assertEqual(self.guard.stats["external_foreground_events"], 2)
        self.assertIsNone(self.guard.stats["blocked_by"])

    def test_shell_sibling_activation_in_same_or_another_process_stops(self):
        for h, code in [(32, "TARGET_IN_FOREGROUND"), (40, "SHELL_WINDOW_ACTIVATED")]:
            d = _ShellEvents()
            guard = ex._ShellMonitor(d, 303, 30)
            with self.subTest(window=h), self.assertRaisesRegex(ex._scroll._Stop, code):
                with guard.running():
                    d.push(FG, h)
                    d.push(FG, 10)
                    guard.check()

    def test_newly_activated_application_is_unknown(self):
        with self.assertRaisesRegex(ex._scroll._Stop, "NEW_OR_REPLACED_WINDOW"):
            with self.guard.running():
                self.d.windows[50] = (5005, 505)
                self.d.classes[50] = "NewApp"
                self.d.push(FG, 50)
                self.guard.check()

    def _hidden_start(self):
        # Model a pre-existing invisible top-level foreground window. It must
        # never grant a write or allow any other invisible window to activate.
        self.d.initial_windows = lambda: {20:self.d.top_level(20)}
        self.d.hidden_active_root = lambda h: self.d.top_level(h) if h==self.d.fg==10 else None

    def test_hidden_start_is_status_only(self):
        self._hidden_start()
        with patch.object(ex,"_ShellDesktop",return_value=self.d), patch.object(ex,"gui",Mock(),create=True):
            guard=ex._Guard(30,303)
            try:
                view=Mock()
                state=ex._State((30,303,"instance",1,2,False,"private"),3,0,view)
                self.assertTrue(ex._execute({"action":"status"},lambda:state,guard)["ok"])
                self.assertTrue(guard.report()["concurrency"]["hidden_foreground"])
                for apply in (False,True):
                    r=ex._execute({"action":"refresh","apply":apply},lambda:state,guard)
                    self.assertEqual(r["error"],"HIDDEN_FOREGROUND_READ_ONLY")
                    self.assertEqual(r["outcome"],"not_applied")
                    self.assertNotIn("_digest",r)
                with self.assertRaisesRegex(ex._Refused,"HIDDEN_FOREGROUND_READ_ONLY"):
                    guard.before_write()
                view.Refresh.assert_not_called()
                self.assertFalse(guard.attempted)
            finally:
                guard.close()

    def test_hidden_baseline_never_allows_foreground_switch(self):
        self._hidden_start()
        with self.assertRaisesRegex(ex._scroll._Stop,"FOREGROUND_CHANGED"):
            with self.guard.running():
                self.d.fg,self.d.focus[0]=20,(20,21)
                self.guard.check()

    def test_hidden_baseline_must_still_have_confirmed_external_identity(self):
        self._hidden_start()
        self.d.top_level=lambda h:None
        with self.assertRaisesRegex(ex._scroll._Stop,"EVENT_OWNER_UNAVAILABLE"):
            with self.guard.running():
                self.fail("Unknown owner was treated as a hidden baseline")

    def test_unknown_visible_application_after_dispatch_cannot_be_ignored(self):
        with self.assertRaisesRegex(ex._scroll._Stop, "NEW_OR_REPLACED_WINDOW"):
            with self.guard.running():
                self.d.write_attempted = True
                self.d.windows[50] = (5005, 505)
                self.d.classes[50] = "NewApp"
                self.d.push(ex._SHOW, 50)
                self.guard.check()

    def test_minimize_and_restore_are_latched_even_when_no_longer_minimized(self):
        with self.assertRaisesRegex(ex._scroll._Stop, "MINIMIZED_STATE_CHANGED"):
            with self.guard.running():
                self.d.push(ex._MIN_START, 30)
                self.d.push(ex._MIN_END, 30)
                self.guard.check()
        self.assertEqual(self.guard.stats["minimize_events"], 2)

    def test_minimize_snapshot_alone_stops(self):
        with self.assertRaisesRegex(ex._scroll._Stop, "MINIMIZED_STATE_CHANGED"):
            with self.guard.running():
                self.d.minimized = True
                self.guard.check()

    def test_unknown_effect_after_refresh_cannot_be_reported_as_not_applied(self):
        view = Mock()
        state = ex._State((30, 303, "instance", 1, 2, False, "private"), 3, 0, view)
        args = {"action": "refresh", "key": "11" * 32, "apply": True,
                "digest": state.digest("11" * 32)}
        view.Refresh.side_effect = lambda: self.d.push(FG, 40)
        with (patch.object(ex, "_ShellDesktop", return_value=self.d),
              patch.object(ex, "gui", Mock(), create=True),
              patch.object(ex.time, "sleep")):
            guard = ex._Guard(30, 303)
            try:
                result = ex._execute(args, lambda: state, guard)
                self.assertEqual(result["outcome"], "unknown")
                self.assertEqual(result["error"], "SHELL_WINDOW_ACTIVATED")
                view.Refresh.assert_called_once_with()
            finally:
                with self.assertRaisesRegex(ex._Refused, "SHELL_WINDOW_ACTIVATED"):
                    guard.close()


@unittest.skipUnless(sys.platform == "win32" and os.getenv("BCU_TEST_CONCURRENCY") == "1",
                     "Live guard on a self-owned window, never a real Explorer view")
class ShellObserverSample(unittest.TestCase):
    def test_shell_guard_on_own_sample_no_shell_operations(self):
        with ex._scroll._fixture() as sample:
            guard = ex._Guard(sample["hwnd"], sample["pid"])
            try:
                guard.check()
            finally:
                guard.close()
            stats = guard.report()["concurrency"]
            self.assertGreater(stats["samples"], 0)
            self.assertIsNone(stats["blocked_by"])
            self.assertEqual(stats["target_thread_changes"], 0)


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.run = Mock(return_value={"ok": True, "_digest": "private"})
        for stub in (patch.object(ex, "_plans", {}), patch.object(ex.sys, "platform", "win32"),
                     patch.object(ex, "_worker", self.run)):
            stub.start()
            self.addCleanup(stub.stop)

    def test_bad_arguments_do_not_start_worker(self):
        for kwargs in (dict(action="open"), dict(action="status", apply=True),
                       dict(item="foo"), dict(expected_state="bad"), dict(apply=1),
                       dict(tab_id="12"), dict(tab_id=True), dict(tab_id=-1)):
            self.assertFalse(ex.explorer_action(5, 7, **kwargs)["ok"])
        for name in ("", "a/b", "x:y", "..", "  ", "CON", "a*", r"c:\dir\a", "NUL.txt"):
            self.assertFalse(ex.explorer_action(5, 7, "select", item=name)["ok"])
        self.assertFalse(ex.explorer_action(False, 7)["ok"])
        self.run.assert_not_called()

    def test_folder_filters_have_no_io_and_require_local_absolute_paths(self):
        for folder in (None, "relative", "C:relative", r"C:\..\sibling",
                       r"\\server\share\folder", r"\\?\C:\dir", r"C:\folder:stream",
                       r"C:\a*\b", r"C:\CON", r"C:\folder."):
            self.assertFalse(ex.explorer_tabs(5, 7, folder=folder)["ok"])
        self.run.assert_not_called()
        self.run.return_value = {"ok": True, "tabs": []}
        self.assertTrue(ex.explorer_tabs(5, 7, folder=r"C:\safe\folder")["ok"])
        data = self.run.call_args.args[0]
        self.assertEqual(data["folder"], r"C:\safe\folder")
        self.assertFalse(data["apply"])

    def test_changing_tab_invalidates_one_use_plan(self):
        token = ex.explorer_action(5, 7, "refresh", tab_id=22)["state_token"]
        for tab in (23, 22):
            result = ex.explorer_action(5, 7, "refresh", tab_id=tab,
                                        apply=True, expected_state=token)
            self.assertEqual(result["error"], "INVALID_OR_EXPIRED_STATE")
        self.run.assert_called_once()

    def test_expiry_and_binding(self):
        with patch.object(ex.time, "monotonic", return_value=1):
            token = ex.explorer_action(5, 7, "refresh")["state_token"]
        with patch.object(ex.time, "monotonic", return_value=61):
            self.assertFalse(ex.explorer_action(5, 7, "refresh", apply=True, expected_state=token)["ok"])
        self.run.assert_called_once()

    def test_request_change_invalidates_plan(self):
        token = ex.explorer_action(5, 7, "select", item="a.txt")["state_token"]
        result = ex.explorer_action(5, 7, "select", item="b.txt", apply=True, expected_state=token)
        self.assertEqual(result["error"], "INVALID_OR_EXPIRED_STATE")
        self.run.assert_called_once()

    def test_no_replay_after_timeout(self):
        token = ex.explorer_action(5, 7, "refresh")["state_token"]
        self.run.return_value = {"ok": False, "outcome": "unknown"}
        call = lambda: ex.explorer_action(5, 7, "refresh", apply=True, expected_state=token)
        self.assertEqual(call()["outcome"], "unknown")
        self.assertEqual(call()["error"], "INVALID_OR_EXPIRED_STATE")
        self.assertEqual(self.run.call_count, 2)


class ShellTests(unittest.TestCase):
    def setUp(self):
        self.view = Mock()
        self.guard = Mock()
        self.identity = (5, 7, "started", 12, 15, True, "private-directory-id")
        self.args = {"action": "refresh", "key": "00" * 32, "apply": False, "digest": ""}
        for stub in (patch.object(ex.time, "sleep"),
                     patch.object(ex, "shell", SimpleNamespace(PIDLAsString=lambda v: v), create=True),
                     patch.object(ex, "shellcon",
                                  SimpleNamespace(SVSI_SELECT=1, SVSI_NOTAKEFOCUS=0x40000000),
                                  create=True)):
            stub.start()
            self.addCleanup(stub.stop)

    def state(self, selected=0, count=20, candidate=None, same=False):
        return ex._State(self.identity, count, selected, self.view, candidate, same)

    def apply(self, initial, *states):
        self.args.update(apply=True, digest=initial.digest(self.args["key"]))
        return ex._execute(self.args, Mock(side_effect=[initial, *states]), self.guard)

    def test_status_is_private_and_minimized(self):
        self.args["action"] = "status"
        report = ex._execute(self.args, lambda: self.state(selected=1), self.guard)
        self.assertEqual(report, {"ok": True, "action": "status", "hwnd": 5, "pid": 7,
                                  "minimized": True, "tab_id": 12, "item_count": 20,
                                  "selected_count": 1})
        self.assertEqual(self.view.mock_calls, [])

    def test_block_refresh_during_preview_and_if_selection_changed(self):
        report = ex._execute(self.args, lambda: self.state(selected=1), self.guard)
        self.assertEqual(report["error"], "REFRESH_BLOCKED_BY_EXISTING_SELECTION")
        report = self.apply(self.state(), self.state(selected=1))
        self.assertEqual(report["error"], "REFRESH_BLOCKED_BY_EXISTING_SELECTION")
        self.assertEqual(self.view.mock_calls, [])

    def test_changed_item_count_stops_before_action(self):
        result = self.apply(self.state(), self.state(count=25))
        self.assertEqual(result["error"], "STALE_EXPLORER_STATE")
        self.assertEqual(self.view.mock_calls, [])

    def test_foreground_changes_abort_without_refresh(self):
        self.guard.check.side_effect = [None, ex._Refused("FOREGROUND_CHANGED")]
        result = self.apply(self.state(), self.state())
        self.assertEqual(result["error"], "FOREGROUND_CHANGED")
        self.assertEqual(self.view.mock_calls, [])

    def test_one_refresh_and_two_readbacks(self):
        result = self.apply(self.state(), self.state(), self.state(count=21), self.state(count=21))
        self.assertTrue(result["same_window_and_folder"])
        self.assertTrue(result["minimized"])
        self.assertEqual(result["item_count"], 21)
        self.view.Refresh.assert_called_once_with()
        self.view.SelectItem.assert_not_called()

    def test_no_retry_or_restore_after_state_change(self):
        moved = self.state()
        moved.identity = (*self.identity[:5], False, self.identity[-1])
        result = self.apply(self.state(), self.state(), moved)
        self.assertEqual(result["outcome"], "unknown")
        self.view.Refresh.assert_called_once_with()
        self.view.SelectItem.assert_not_called()

    def test_select_cannot_replace_another_selection(self):
        self.args["action"] = "select"
        result = self.apply(self.state(selected=1, candidate=b"candidate"))
        self.assertEqual(result["error"], "EXISTING_SELECTION")
        self.assertEqual(self.view.mock_calls, [])

    def test_selected_item_is_idempotent(self):
        self.args["action"] = "select"
        already = self.state(selected=1, candidate=b"target", same=True)
        report = self.apply(already, already)
        self.assertEqual(report["outcome"], "already_selected")
        self.assertEqual(self.view.mock_calls, [])

    def test_select_uses_only_select_and_no_focus(self):
        self.args["action"] = "select"
        first = self.state(candidate=b"target")
        after = self.state(selected=1, candidate=b"target", same=True)
        report = self.apply(first, first, after, after)
        self.assertTrue(report["ok"])
        self.view.SelectItem.assert_called_once_with(b"target", 0x40000001)
        self.view.Refresh.assert_not_called()

    def test_worker_timeouts_are_uncertain(self):
        with patch.object(subprocess, "Popen") as run:
            child = run.return_value
            child.pid = 777
            child.communicate.side_effect = subprocess.TimeoutExpired("test", 8)
            result = ex._worker({"apply": True, "item": "private-document"})
            self.assertEqual(result["outcome"], "unknown")
            self.assertNotIn("private-document", str(result))
            self.assertNotIn("private-document", str(run.call_args.args))
            self.assertEqual(run.call_args.args[0][:3], [sys._base_executable, "-I", "-S"])
            self.assertIn(b'"worker_pid": 777', child.communicate.call_args.args[0])
            child.kill.assert_called_once_with()
            child.wait.assert_called_once_with(timeout=2)
            run.assert_called_once()

    def test_redirector_must_not_run_an_orphaned_action(self):
        result = ex._main({"apply": True, "worker_pid": -1})
        self.assertEqual(result, {"ok": False, "error": "WORKER_PID_MISMATCH",
                                  "outcome": "not_applied"})


class TabTests(unittest.TestCase):
    def setUp(self):
        self.host = ex._Host(10, 20, "started", True, ((11, 21), (12, 22)))
        self.first = Mock()
        self.second = Mock()

    def test_select_requires_unambiguous_target(self):
        with self.assertRaisesRegex(ex._Refused, "AMBIGUOUS_OR_UNSUPPORTED_TABS"):
            self.host.target(0)
        with self.assertRaisesRegex(ex._Refused, "TAB_NOT_FOUND"):
            self.host.target(999)
        self.assertEqual(self.host.target(12)[3:5], (12, 22))
        single = ex._Host(10, 20, "started", True, ((11, 21),))
        self.assertEqual(single.target(0), single.target(11))

    def test_native_children_follow_ancestry_not_order_or_visibility(self):
        owns = lambda tab, view: tab + 10 == view
        pairs = ex._pair_children(10, [12, 11], [21, 22], owns)
        self.assertEqual(pairs, self.host.pairs)
        self.assertEqual(ex._pair_children(10, [], [20], owns), ((10, 20),))
        for tabs, views, check in [([11], [21, 22], owns),
                                   ([11, 12], [21, 22], lambda t, v: v == 21),
                                   ([11, 12], [21, 22], lambda t, v: True),
                                   ([11, 12], [21, 23], owns)]:
            with self.assertRaisesRegex(ex._Refused, "AMBIGUOUS"):
                ex._pair_children(10, tabs, views, check)

    def views(self, rows):
        windows = Mock(Count=len(rows))
        windows.Item.side_effect = lambda i: SimpleNamespace(HWND=rows[i][0], result=rows[i][1:])
        app = Mock()
        app.Windows.return_value = windows
        with patch.object(ex, "_browser_view", side_effect=lambda entry: entry.result):
            return ex._views(app, self.host)

    def test_com_mapping_is_unique_and_independent_of_enumeration_order(self):
        matched = self.views([(10, 12, 22, self.second), (77, 101, 102, Mock()),
                              (10, 11, 21, self.first)])
        self.assertEqual(matched, {11: self.first, 12: self.second})

    def test_mismatched_missing_or_duplicate_com_tabs_fail_closed(self):
        first = (10, 11, 21, self.first)
        for rows in ([first], [first, first], [first, (10, 12, 21, self.second)],
                     [first, (11, 12, 22, self.second)]):
            with self.assertRaises(ex._Refused):
                self.views(rows)

    def test_known_path_matching_exposes_only_matching_tab(self):
        private_path = r"C:\known"
        first = ex._State((*self.host.target(11), "opaque1"), 5, 0, self.first)
        second = ex._State((*self.host.target(12), "opaque2"), 7, 1, self.second)
        with (patch.object(ex, "_native", return_value=self.host),
              patch.object(ex, "_views", return_value={11: self.first, 12: self.second}),
              patch.object(ex, "_from_view", side_effect=[first, second, None, second])):
            all_tabs = ex._catalog(None, self.host, "")
            filtered = ex._catalog(None, self.host, private_path)
        self.assertEqual(len(all_tabs["tabs"]), 2)
        self.assertEqual(filtered["matched_count"], 1)
        self.assertEqual(filtered["tabs"], [{"tab_id": 12, "supported": True,
                                             "item_count": 7, "selected_count": 1}])
        for private in (private_path, "opaque1", "opaque2"):
            self.assertNotIn(private, str(filtered))
            self.assertNotIn(private, str(all_tabs))

    def test_tab_replacement_invalidates_even_matching_counts(self):
        changed = ex._Host(10, 20, "started", True, ((11, 21), (12, 99)))
        before = ex._State((*self.host.target(11), "same"), 5, 0, self.first)
        after = ex._State((*changed.target(11), "same"), 5, 0, self.first)
        args = {"key": "11" * 32, "action": "refresh", "apply": True}
        args["digest"] = before.digest(args["key"])
        result = ex._execute(args, Mock(return_value=after), Mock())
        self.assertEqual(result["error"], "STALE_EXPLORER_STATE")
        self.first.Refresh.assert_not_called()

    def test_inventory_discards_result_if_view_moves(self):
        changed = ex._Host(10, 20, "started", False, self.host.pairs)
        with (patch.object(ex, "_native", return_value=changed),
              patch.object(ex, "_views", return_value={11: self.first, 12: self.second}),
              patch.object(ex, "_from_view", return_value=None)):
            with self.assertRaisesRegex(ex._Refused, "VIEW_CHANGED"):
                ex._catalog(None, self.host, "")


@unittest.skipUnless(sys.platform == "win32" and os.getenv("BCU_LIVE_EXPLORER_STATUS") == "1",
                     "Explicit opt-in required for read-only Explorer state.")
class ExplorerStatusOnly(unittest.TestCase):
    def test_existing_background_folder(self):
        from bcu.desktop import list_windows
        for window in list_windows(200)["windows"]:
            hwnd = window["hwnd"]
            if window["class_name"] != "CabinetWClass" or hwnd == ex.gui.GetForegroundWindow():
                continue
            report = ex.explorer_action(hwnd, window["pid"])
            if report.get("error") == "AMBIGUOUS_OR_UNSUPPORTED_TABS":
                self.assertFalse(report["ok"])
                self.assertEqual(report["outcome"], "not_applied")
                self.assertEqual(report["foreground_changes_seen"], 0)
            elif report.get("error") in {
                "AMBIGUOUS_OR_UNAVAILABLE_VIEW",
                "LOCAL_FOLDER_REQUIRED", "LOCAL_FIXED_DRIVE_REQUIRED",
            }:
                continue
            else:
                self.assertTrue(report["ok"], report)
                self.assertEqual(window["minimized"], report["minimized"])
                self.assertEqual(report["foreground_changes_seen"], 0)
                self.assertEqual(report["action"], "status")
            catalog = ex.explorer_tabs(hwnd, window["pid"])
            self.assertTrue(catalog["ok"], catalog)
            self.assertEqual(catalog["foreground_changes_seen"], 0)
            self.assertEqual(catalog["matched_count"], catalog["tab_count"])
            for tab in catalog["tabs"]:
                if not tab["supported"]:
                    continue
                status = ex.explorer_action(hwnd, window["pid"], tab_id=tab["tab_id"])
                self.assertTrue(status["ok"], status)
                self.assertEqual(status["tab_id"], tab["tab_id"])
                self.assertEqual(status["foreground_changes_seen"], 0)
                self.assertEqual(status["minimized"], window["minimized"])
                self.assertEqual(status["selected_count"], tab["selected_count"])
                self.assertEqual(status["item_count"], tab["item_count"])
            return
        self.skipTest("No eligible background File Explorer window")


@unittest.skipUnless(sys.platform == "win32" and os.getenv("BCU_TEST_SHELL_VIEW") == "1",
                     "Opt in to a temporary private desktop and in-process test view.")
class IsolatedShellTests(unittest.TestCase):
    def test_embedded_shell_refresh_and_select(self):
        if __package__:
            from ._isolated_shell_fixture import isolated_probe
        else:
            from _isolated_shell_fixture import isolated_probe
        report = isolated_probe()
        self.assertEqual(report["stage"], 0, report)
        self.assertEqual(report["foreground_changes_seen"], 0)
