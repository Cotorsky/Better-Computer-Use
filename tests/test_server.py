import os
import unittest
from unittest.mock import patch
from bcu import server


class BoundaryTests(unittest.TestCase):
    @patch("bcu.desktop.snapshot")
    def test_no_capture_without_opt_in(self, capture):
        with patch.dict(os.environ, BCU_CAPTURE=""):
            self.assertEqual(server.bcu_snapshot("window")["error"], "CAPTURE_DISABLED")
        capture.assert_not_called()

    @patch("bcu.desktop.snapshot", return_value={"ok": True, "png_base64": "YWJj"})
    def test_image_is_not_returned_as_text(self, capture):
        with patch.dict(os.environ, BCU_CAPTURE="1"):
            output = server.bcu_snapshot("window", 320)
        self.assertEqual(output.type, "image")
        self.assertEqual(output.data, "YWJj")
        capture.assert_called_once_with("window", max_width=320, backend="printwindow", timeout_ms=3000)

    @patch("bcu.system._run_native")
    def test_write_plan_is_never_a_read(self, native):
        with patch.dict(os.environ, BCU_ALLOW_ACTIONS="volume.set"):
            self.assertFalse(server.bcu_system_read("volume.set", {"percent": 20})["ok"])
            plan = server.bcu_system_preview("volume.set", {"percent": 20})["plan"]
        native.assert_not_called()
        with patch.dict(os.environ, BCU_ALLOW_ACTIONS=""):
            self.assertFalse(server.bcu_system_apply(plan)["ok"])
        native.assert_not_called()

    def test_no_generic_fallback(self):
        self.assertFalse(server.bcu_route("unknown")["ok"])
        self.assertFalse(server.bcu_capabilities()["global_input"])
        self.assertFalse(server.bcu_capabilities()["arbitrary_window_writes"])
