import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from bcu.blender import inspect_library


class BlenderTests(unittest.TestCase):
    @patch("bcu.blender.subprocess.run")
    def test_bad_path(self, run):
        for value in ("../out.blend", "x.py", "x.blend:stream", "-x/abc.blend", ""):
            self.assertFalse(inspect_library(value)["ok"])
        run.assert_not_called()

    @patch("bcu.blender.subprocess.run")
    def test_launch(self, run):
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder) / "blender.exe"
            exe.touch()
            (Path(folder) / "test.blend").touch()
            run.return_value.returncode = 0
            run.return_value.stdout = b'BCU_DATA={"objects":{"count":1}}'
            with patch.dict(os.environ, BCU_BLENDER_ROOT=folder, BCU_BLENDER_EXE=str(exe)):
                self.assertTrue(inspect_library("test.blend")["ok"])
                args = run.call_args.args[0]
                self.assertIn("--disable-autoexec", args)
                self.assertIn("--offline-mode", args)
                self.assertEqual(args[-2], "--")
