"""Static checks plus opt-in Windows tests using the project's own fixture only."""
import os
from contextlib import contextmanager
import hashlib
from pathlib import Path
import struct
import subprocess
import sys
import time
import unittest
from unittest.mock import patch

from bcu import wgc


@contextmanager
def _sample():
    import win32gui as gui
    import win32process
    fixture = Path(wgc.__file__).with_name("desktop.py")
    with subprocess.Popen([sys.executable, "-I", str(fixture), "fixture"],
                          creationflags=subprocess.CREATE_NO_WINDOW,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as target:
        try:
            pid, hwnd = struct.unpack("<IQ", target.stdout.read(12))
            if (gui.GetClassName(hwnd) != f"BCU.DesktopProbe.{pid}"
                    or win32process.GetWindowThreadProcessId(hwnd)[1] != pid):
                raise RuntimeError("fixture identity mismatch")
            yield pid, hwnd
        finally:
            target.stdin.close()
            try:
                target.wait(timeout=2)
            except subprocess.TimeoutExpired:
                target.kill()
                target.wait(timeout=2)


class WgcTests(unittest.TestCase):
    def test_arguments_must_be_exact(self):
        with patch.object(wgc.subprocess, "run") as run:
            for args in [(None, 1), (0, 1), (1, -1), (True, 3), (1, 1, 90), (1, 1, float("nan"))]:
                with self.assertRaisesRegex(wgc.WgcError, "INVALID_ARGUMENT"):
                    wgc.capture_window(*args)
        run.assert_not_called()

    def test_frame_color_and_dimensions(self):
        image = wgc._image(2, 1, bytes([0, 0, 255, 255, 255, 0, 0, 255]))
        self.assertEqual(image.mode, "RGB")
        self.assertEqual(image.getpixel((0, 0)), (255, 0, 0))
        self.assertEqual(image.getpixel((1, 0)), (0, 0, 255))
        for w, h, data, code in [
            (1, 1, bytes(4), "BLANK_FRAME"),
            (1, 2, bytes(4), "WGC_INVALID_FRAME"),
            (8192, 8192, b"", "WINDOW_SIZE_UNSUPPORTED"),
            (0, 1, b"", "WINDOW_SIZE_UNSUPPORTED"),
        ]:
            with self.assertRaisesRegex(wgc.WgcError, code):
                wgc._image(w, h, data)

    def test_windows_error_translation(self):
        with self.assertRaises(wgc.WgcError) as exc:
            wgc._check(-2147024891, "CreateForWindow")
        self.assertEqual(exc.exception.code, "WGC_ACCESS_DENIED")

    def test_shell_handles_rejected_before_capture(self):
        def shell_only(_, name, *types):
            return {"GetDesktopWindow": lambda: 21, "GetShellWindow": lambda: 22}[name]
        with patch.object(wgc, "_bind", side_effect=shell_only):
            for hwnd in (21, 22):
                with self.assertRaisesRegex(wgc.WgcError, "TARGET_MISMATCH"):
                    wgc._guard(None, hwnd, 123)

    @unittest.skipUnless(sys.platform == "win32", "Windows worker launch")
    def test_timeout_reaps_silent_worker(self):
        children = []
        popen = subprocess.Popen

        def stalled(args, **kwargs):
            child = popen([args[0], "-I", "-S", "-c", "import time;time.sleep(20)"], **kwargs)
            children.append(child)
            return child

        with patch.object(subprocess, "Popen", side_effect=stalled):
            with self.assertRaisesRegex(wgc.WgcError, "WGC_TIMEOUT"):
                wgc.capture_window(1, 1, timeout=0.1)
        self.assertEqual(len(children), 1)
        self.assertIsNotNone(children[0].poll())

    @unittest.skipUnless(sys.platform == "win32" and os.getenv("BCU_TEST_WGC") == "1",
                         "BCU_TEST_WGC=1 runs a private offscreen Win32 fixture")
    def test_real_window(self):
        import win32gui as gui
        import win32process
        initial = gui.GetForegroundWindow()
        with _sample() as (pid, hwnd):
            with self.assertRaises(wgc.WgcError) as exc:
                wgc.capture_window(hwnd, pid + 1)
            self.assertEqual(exc.exception.code, "TARGET_MISMATCH")
            first = wgc.capture_window(hwnd, pid)
            self.assertEqual(gui.GetForegroundWindow(), initial)
            self.assertEqual(win32process.GetWindowThreadProcessId(hwnd)[1], pid)
            self.assertEqual(gui.GetClassName(hwnd), f"BCU.DesktopProbe.{pid}")
            gui.SetWindowText(hwnd, "BCU fixture - second title")
            time.sleep(0.1)
            second = wgc.capture_window(hwnd, pid)
            self.assertEqual(first.size, second.size)
            self.assertNotEqual(hashlib.sha256(first.tobytes()).digest(),
                                hashlib.sha256(second.tobytes()).digest())
            self.assertEqual(gui.GetForegroundWindow(), initial)


if __name__ == "__main__":
    unittest.main()
