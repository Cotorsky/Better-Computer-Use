"""Opt-in Shell writes are confined to a synthetic hidden view, never a user window."""
import os
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from bcu import explorer as ex


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.run = Mock(return_value={"ok": True, "_digest": "private"})
        for stub in (patch.object(ex, "_plans", {}), patch.object(ex.sys, "platform", "win32"),
                     patch.object(ex, "_worker", self.run)):
            stub.start()
            self.addCleanup(stub.stop)

    def test_bad_arguments_do_not_start_worker(self):
        for kwargs in (dict(action="open"), dict(action="status", apply=True),
                       dict(item="foo"), dict(expected_state="bad"), dict(apply=1)):
            self.assertFalse(ex.explorer_action(5, 7, **kwargs)["ok"])
        for name in ("", "a/b", "x:y", "..", "  ", "CON", "a*", r"c:\dir\a", "NUL.txt"):
            self.assertFalse(ex.explorer_action(5, 7, "select", item=name)["ok"])
        self.assertFalse(ex.explorer_action(False, 7)["ok"])
        self.run.assert_not_called()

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
                                  "minimized": True, "item_count": 20, "selected_count": 1})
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

    def test_duplicate_shell_targets_are_rejected(self):
        app = Mock()
        app.Windows.return_value.Count = 2
        app.Windows.return_value.Item.return_value.HWND = 5
        with self.assertRaisesRegex(ex._Refused, "AMBIGUOUS"):
            ex._single_browser(app, 5)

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
                return
            if report.get("error") in {
                "AMBIGUOUS_OR_UNAVAILABLE_VIEW",
                "LOCAL_FOLDER_REQUIRED", "LOCAL_FIXED_DRIVE_REQUIRED",
            }:
                continue
            self.assertTrue(report["ok"], report)
            self.assertEqual(window["minimized"], report["minimized"])
            self.assertEqual(report["foreground_changes_seen"], 0)
            self.assertEqual(report["action"], "status")
            return
        self.skipTest("No eligible single-tab background File Explorer window")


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
