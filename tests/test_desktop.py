"""The normal suite never opens windows or asks for a screenshot."""

from dataclasses import replace
import os
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

from bcu import desktop


class DesktopTests(unittest.TestCase):
    def setUp(self):
        self.target = desktop._Window(101, 20, 7, "start", "DemoWindow", "demo.exe")
        self.identity = Mock(return_value=self.target)
        for item in (patch.object(desktop, "_bindings", {}),
                     patch.object(desktop, "_identity", self.identity),
                     patch.object(desktop.sys, "platform", "win32")):
            item.start()
            self.addCleanup(item.stop)

    def assertError(self, result, expected):
        self.assertEqual(result, {"ok": False, "error": expected})

    def bind(self):
        return desktop.bind_window(101, 20)["binding"]

    def test_invalid_input_never_reaches_windows(self):
        for result in (
            desktop.bind_window(0, 20),
            desktop.bind_window(101, True),
            desktop.list_windows(limit=0),
            desktop.list_windows(include_titles="yes"),
            desktop.inspect_controls("unknown", 201),
            desktop.inspect_controls("unknown", False),
            desktop.inspect_controls([]),
            desktop.snapshot("hidden", max_width=4096),
            desktop.snapshot("hidden", timeout_ms=False),
            desktop.snapshot([], timeout_ms=2000),
            desktop.self_test(rounds=-1),
            desktop.self_test(rounds=51),
        ):
            self.assertError(result, "INVALID_ARGUMENT")
        self.identity.assert_not_called()

    def test_mismatched_pid_cannot_bind(self):
        self.assertError(desktop.bind_window(101, 21), "TARGET_MISMATCH")
        self.assertEqual(desktop._bindings, {})

    def test_window_titles_are_opt_in_and_bounded(self):
        fake = Mock()
        fake.EnumWindows.side_effect = lambda visit, arg: [visit(i, arg) for i in (101, 102)]
        fake.GetWindowText.return_value = "z" * 500
        with patch.object(desktop, "gui", fake, create=True):
            windows = desktop.list_windows(limit=1)["windows"]
            self.assertEqual(len(windows), 1)
            self.assertNotIn("title", windows[0])
            fake.GetWindowText.assert_not_called()
            window = desktop.list_windows(limit=1, include_titles=True)["windows"][0]
            self.assertEqual(window["title"], "z" * 200)

    def mock_children(self):
        gui = Mock()
        proc = Mock()
        for item in (patch.object(desktop, "gui", gui, create=True),
                     patch.object(desktop, "proc", proc, create=True)):
            item.start()
            self.addCleanup(item.stop)

        def enumerate_children(root, callback, arg):
            self.assertEqual(root, self.target.hwnd)
            for hwnd in (102, 103, 104, 105):
                if not callback(hwnd, arg):
                    break

        gui.EnumChildWindows.side_effect = enumerate_children
        gui.IsIconic.return_value = False
        gui.GetParent.return_value = 101
        gui.GetClassName.return_value = "Edit"
        gui.GetDlgCtrlID.return_value = 1001
        gui.GetWindowRect.return_value = (-390, 240, -290, 258)
        gui.ClientToScreen.return_value = (-400, 220)
        gui.IsWindowVisible.return_value = True
        gui.IsWindowEnabled.return_value = False
        gui.IsChild.side_effect = lambda root, child: child != 105
        proc.GetWindowThreadProcessId.side_effect = lambda hwnd: (7, 21 if hwnd == 102 else 20)
        return gui

    def test_child_coordinates_and_no_text_or_control_messages(self):
        gui = self.mock_children()
        result = desktop.inspect_controls(self.bind())
        self.assertTrue(result["ok"])
        self.assertFalse(result["truncated"])
        self.assertEqual([c["hwnd"] for c in result["controls"]], [103, 104])
        self.assertEqual(result["controls"][0], {
            "hwnd": 103, "parent_hwnd": 101, "class_name": "Edit", "control_id": 1001,
            "x": 10, "y": 20, "width": 100, "height": 18, "visible": True, "enabled": False,
        })
        gui.GetWindowText.assert_not_called()
        gui.SendMessage.assert_not_called()
        gui.SetFocus.assert_not_called()

    def test_inspection_limit_and_unknown_token(self):
        gui = self.mock_children()
        self.assertError(desktop.inspect_controls("bad"), "BINDING_UNKNOWN_OR_EXPIRED")
        gui.EnumChildWindows.assert_not_called()
        result = desktop.inspect_controls(self.bind(), 1)
        self.assertTrue(result["truncated"])
        self.assertEqual(len(result["controls"]), 1)

    def test_inspection_discards_controls_after_target_replacement(self):
        self.mock_children()
        token = self.bind()
        self.identity.side_effect = [self.target, None]
        self.assertError(desktop.inspect_controls(token), "TARGET_CHANGED")

    def test_inspection_discards_controls_when_window_moves(self):
        gui = self.mock_children()
        gui.ClientToScreen.side_effect = [(-400, 220), (10, 20)]
        self.assertError(desktop.inspect_controls(self.bind()), "WINDOW_MOVED_OR_RESIZED")

    def test_minimized_windows_are_never_restored(self):
        gui = self.mock_children()
        gui.IsIconic.return_value = True
        self.assertError(desktop.inspect_controls(self.bind()), "WINDOW_MINIMIZED")
        gui.EnumChildWindows.assert_not_called()
        gui.ShowWindow.assert_not_called()

    def test_binding_expires_and_cannot_be_replayed(self):
        with patch.object(desktop.time, "monotonic", return_value=0):
            key = self.bind()
        with patch.object(desktop.time, "monotonic", return_value=300):
            self.assertError(desktop.snapshot(key), "BINDING_UNKNOWN_OR_EXPIRED")
            self.assertFalse(desktop.release_window(key)["released"])

    def test_new_binding_invalidated_when_handle_reused(self):
        with patch.object(desktop, "_run_worker") as worker:
            for change in ({"created": "later"}, {"tid": 99}, {"pid": 23},
                           {"class_name": "Other"}, {"executable": "other.exe"}):
                self.identity.return_value = self.target
                token = self.bind()
                self.identity.return_value = replace(self.target, **change)
                self.assertError(desktop.snapshot(token), "TARGET_CHANGED")
                self.assertFalse(desktop.release_window(token)["released"])
            worker.assert_not_called()

    def test_racing_close_discards_pixels(self):
        token = self.bind()
        self.identity.side_effect = [self.target, None]
        with patch.object(desktop, "_run_worker", return_value={"ok": True, "png_base64": "secret"}):
            self.assertError(desktop.snapshot(token), "TARGET_CHANGED")

    def test_racing_release_discards_pixels(self):
        token = self.bind()

        def release(*_):
            self.assertTrue(desktop.release_window(token)["released"])
            return {"ok": True, "png_base64": "secret"}

        with patch.object(desktop, "_run_worker", side_effect=release):
            self.assertError(desktop.snapshot(token), "BINDING_UNKNOWN_OR_EXPIRED")

    def test_child_timeout_is_bounded_and_no_retry(self):
        token = self.bind()
        with patch.object(subprocess, "CREATE_NO_WINDOW", 0, create=True), patch.object(
                subprocess, "run", side_effect=subprocess.TimeoutExpired("mock", 0.25)
        ) as run:
            self.assertError(desktop.snapshot(token, timeout_ms=250), "WORKER_TIMEOUT")
            run.assert_called_once()
            self.assertEqual(run.call_args.kwargs["timeout"], 0.25)
            self.assertEqual(run.call_args.args[0][-1], "capture")
            self.assertEqual(run.call_args.args[0][:3], [sys._base_executable,"-I","-S"])
            self.assertNotIn(token.encode(), run.call_args.kwargs["input"])

    def test_abnormal_worker_output_is_not_exposed(self):
        token = self.bind()
        with patch.object(subprocess, "CREATE_NO_WINDOW", 0, create=True), patch.object(
                subprocess, "run", return_value=subprocess.CompletedProcess([], 0, b"not json")
        ):
            self.assertError(desktop.snapshot(token), "WORKER_FAILED")

    def test_capacity_and_manual_release(self):
        with patch.object(desktop, "_MAX_BINDINGS", 1):
            token = self.bind()
            self.assertError(desktop.bind_window(101, 20), "BINDING_LIMIT")
            self.assertTrue(desktop.release_window(token)["released"])
            self.assertNotEqual(token, self.bind())

    def test_wgc_routing_is_explicit_and_window_scoped(self):
        from PIL import Image
        from bcu.wgc import WgcError
        image = Image.new("RGB", (100, 80))
        image.putpixel((12, 8), (12, 34, 56))
        token = self.bind()
        with patch("bcu.wgc.capture_window", return_value=image) as grab, patch.object(desktop, "_run_worker") as other:
            self.assertError(desktop.snapshot(token, backend="screen"), "INVALID_ARGUMENT")
            self.assertEqual(desktop.snapshot(token, backend="wgc")["method"], "Windows.Graphics.Capture")
            grab.assert_called_once_with(101, 20, 3.0)
            grab.side_effect = WgcError("WGC_TIMEOUT")
            self.assertError(desktop.snapshot(token, backend="wgc"), "WGC_TIMEOUT")
            other.assert_not_called()

    def test_busy_worker_returns_without_capture(self):
        with patch.object(desktop, "_CAPTURES", desktop.threading.BoundedSemaphore(0)):
            self.assertError(desktop.snapshot(self.bind()), "CAPTURE_BUSY")

    def test_no_desktop_or_credential_target_with_either_backend(self):
        with patch("bcu.wgc.capture_window") as grab, patch.object(desktop,"_run_worker") as other:
            for target in (replace(self.target,class_name="#32769"),replace(self.target,class_name="WorkerW"),
                           replace(self.target,executable="CredentialUIBroker.exe"),
                           replace(self.target,executable="KeePassXC.exe")):
                self.identity.return_value=target
                key=self.bind()
                for backend in ("printwindow","wgc"):
                    self.assertError(desktop.snapshot(key,backend=backend),"CAPTURE_PROTECTED")
            grab.assert_not_called()
            other.assert_not_called()


@unittest.skipUnless(
    sys.platform == "win32" and os.getenv("BCU_LIVE_DESKTOP") == "1",
    "Set BCU_LIVE_DESKTOP=1 on an interactive Windows desktop to run the isolated fixture.",
)
class DesktopFixtureIntegrationTests(unittest.TestCase):
    def test_only_our_offscreen_fixture(self):
        result = desktop.self_test(10)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["foreground_changes_seen"], 0)
        self.assertEqual(result["verified_rounds"], 10)
        self.assertEqual(result["capture"], "PrintWindow")
        self.assertTrue(result["image_changed"])
        self.assertEqual(result["control_classes"], ["Button", "Edit"])


if __name__ == "__main__":
    unittest.main()
