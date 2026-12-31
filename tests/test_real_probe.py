"""Isolated Blender adapter tests. Only the explicitly enabled final test runs Blender."""

import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from bcu import real_probe as probe


class BlenderLocationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.exe = self.root / "blender.exe"
        self.exe.touch()
        self.source = self.root / "source.blend"
        self.source.write_bytes(b"fixture")
        self.digest = hashlib.sha256(b"fixture").hexdigest()
        self.output = self.root / "out.blend"
        self.args = dict(source=self.source.name, object_name="Cube", location=[1, 2, 3])
        env = patch.dict(os.environ, BCU_BLENDER_EXE=str(self.exe), BCU_BLENDER_ROOT=str(self.root))
        env.start()
        self.addCleanup(env.stop)

    def export(self, **kwargs):
        params = dict(self.args, destination=self.output.name, expected_sha256=self.digest)
        return probe.blender_location(**{**params, **kwargs})

    @staticmethod
    def worker(exe, job_dir, job):
        assert (job_dir / "source.blend").read_bytes() == b"fixture"
        report = {"ok": True, "before": [0, 0, 0]}
        if job["mode"] == "export":
            (job_dir / "result.blend").write_bytes(b"checked")
            report["verified_location"] = job["location"]
        return report

    @patch("bcu.real_probe._run_job")
    def test_only_leaf_filenames(self, run):
        for name in ("../outside.blend", "./a.blend", "dir/a.blend", r"dir\a.blend",
                     r"C:\a.blend", "a.blend:stream", "a.py", "a.blend ", "a.blend\x00"):
            self.assertFalse(self.export(source=name)["ok"])
            self.assertFalse(self.export(destination=name)["ok"])
        run.assert_not_called()

    @patch("bcu.real_probe._run_job")
    def test_names_and_positions(self, run):
        for name in ("", " ", None, "a\n", "b" * 256):
            self.assertFalse(self.export(object_name=name)["ok"])
        for xyz in ([], [1, 2], [float("inf"), 0, 0], [0, 0, float("nan")],
                    [1, 2, 3, 4], [0, "3", 0], [True, 2, 3], [10**1000, 0, 1], None):
            self.assertFalse(self.export(location=xyz)["ok"])
        run.assert_not_called()

    @patch("bcu.real_probe._run_job")
    def test_hash_required_and_rechecked(self, run):
        self.assertEqual(self.export(expected_sha256="")["error"], "PREVIEW_HASH_REQUIRED")
        self.assertEqual(self.export(expected_sha256="0" * 64)["error"], "FILE_CHANGED")
        self.source.write_bytes(b"changed since preview")
        self.assertEqual(self.export()["error"], "FILE_CHANGED")
        self.assertFalse(self.output.exists())
        run.assert_not_called()

    @patch("bcu.real_probe._run_job")
    def test_hardlinks_refused(self, run):
        os.link(self.source, self.root / "alias.blend")
        self.assertEqual(self.export()["error"], "UNSAFE_FILE")
        run.assert_not_called()

    @patch("bcu.real_probe._run_job")
    def test_no_overwrite(self, run):
        self.output.write_bytes(b"existing")
        self.assertEqual(self.export()["error"], "OUTPUT_ALREADY_EXISTS")
        self.assertEqual(self.export(destination="SOURCE.BLEND")["error"], "OUTPUT_ALREADY_EXISTS")
        self.assertEqual(self.output.read_bytes(), b"existing")
        run.assert_not_called()

    def test_race_at_publication_preserves_competing_file(self):
        def racing_worker(*args):
            self.output.write_bytes(b"concurrent")
            return self.worker(*args)

        with patch.object(probe, "_run_job", side_effect=racing_worker):
            self.assertEqual(self.export()["error"], "OUTPUT_ALREADY_EXISTS")
        self.assertEqual(self.output.read_bytes(), b"concurrent")

    def test_changed_input_during_export(self):
        def racing_worker(*args):
            self.source.write_bytes(b"work in progress")
            return self.worker(*args)

        with patch.object(probe, "_run_job", side_effect=racing_worker):
            self.assertEqual(self.export()["error"], "FILE_CHANGED")
        self.assertFalse(self.output.exists())

    def test_mismatched_readback_prevents_export(self):
        with patch.object(probe, "_run_job", return_value={"ok": True, "verified_location": [0] * 3}):
            self.assertEqual(self.export()["error"], "LOCATION_READBACK_FAILED")
        self.assertFalse(self.output.exists())

    def test_preview_and_export(self):
        with patch.object(probe, "_run_job", side_effect=self.worker):
            preview = probe.blender_location(**self.args)
            self.assertTrue(preview["preview"])
            self.assertEqual(preview["sha256"], self.digest)
            self.assertFalse(self.output.exists())
            export = self.export(expected_sha256=preview["sha256"])
            self.assertFalse(export["preview"])
            self.assertEqual(export["verified_location"], [1.0, 2.0, 3.0])
            self.assertEqual(self.output.read_bytes(), b"checked")
            self.assertEqual(self.source.read_bytes(), b"fixture")
            self.assertFalse(list(self.root.glob(".bcu-*")))

    def test_no_command_interpolation_and_bounded_wait(self):
        with patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("mock", 60)) as run:
            self.assertEqual(self.export(object_name="never-in-argv")["error"], "BLENDER_TIMEOUT")
            args = run.call_args.args[0]
            self.assertNotIn("never-in-argv", args)
            self.assertIn("--background", args)
            self.assertIn("--factory-startup", args)
            self.assertIn("--offline-mode", args)
            self.assertIn("--disable-autoexec", args)
            self.assertEqual(run.call_args.kwargs["timeout"], 60)
            self.assertNotIn("BCU_BLENDER_ROOT", run.call_args.kwargs["env"])
        self.assertFalse(self.output.exists())


@unittest.skipUnless(
    sys.platform == "win32" and os.getenv("BCU_LIVE_BLENDER") == "1",
    "Set BCU_LIVE_BLENDER=1 and BCU_BLENDER_EXE to run the independent Blender test.",
)
class RealBlenderTests(unittest.TestCase):
    def test_fresh_project_roundtrip(self):
        result = probe.self_test()
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["foreground_changes_seen"], 0)
        self.assertEqual(result["samples_away"], 0)
        self.assertEqual(result["reopened_location"], [1.25, -2.5, 3.75])
        self.assertTrue(result["source_unchanged"])


if __name__ == "__main__":
    unittest.main()
