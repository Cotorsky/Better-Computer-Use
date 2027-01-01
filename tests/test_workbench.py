"""Use controllable adapters for concurrency tests. Opt in to the real pair separately."""

import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from bcu import workbench as wb


def _library():
    return {"ok": True, "file": "private.blend", "library": {
        key: {"names": ["private object"], "count": 1} for key in wb._BLEND_GROUPS
    }}


def _diagnostics():
    return {"ok": True, "counts": {"error": 1, "warning": 0, "information": 0, "hint": 0},
            "issues": [{"severity": "error", "line": 2, "column": 4, "code": 516,
                        "message": "private string"}], "source": "private"}


def _wait(board, job, timeout=3):
    with board._changed:
        if not board._changed.wait_for(
                lambda: board._jobs[job].finished is not None, timeout=timeout):
            raise AssertionError("Task did not complete")
        return board.status(job)


class WorkbenchTests(unittest.TestCase):
    def setUp(self):
        for stub in (patch.dict(os.environ, BCU_VSCODE_EXE="configured",
                                BCU_BLENDER_EXE="configured", BCU_BLENDER_ROOT="configured"),
                     patch.object(wb, "inspect_library", return_value=_library()),
                     patch.object(wb, "vscode_diagnostics", return_value=_diagnostics())):
            stub.start()
            self.addCleanup(stub.stop)
        self.now = 10
        self.board = wb._Workbench(clock=lambda: self.now)
        self.addCleanup(self.board.close)
        self.barrier = threading.Event()
        self.addCleanup(self.barrier.set)
        self.vs = {"language": "json", "source": '{"private": }'}
        self.blend = {"file": "private.blend"}

    def blocked(self):
        started = threading.Event()

        def wait(*args):
            started.set()
            self.barrier.wait(3)
            return _diagnostics()

        wb.vscode_diagnostics.side_effect = wait
        job = self.board.submit("vscode.diagnostics", self.vs)["job_id"]
        self.assertTrue(started.wait(2))
        return job

    def test_only_two_closed_schemas(self):
        for kind, params in (
            ("shell", {"cmd": "run"}), ("blender.inspect", {"file": "safe.blend", "script": ""}),
            ("vscode.diagnostics", {**self.vs, "folder": "."}),
            ("vscode.diagnostics", {"language": "json", "source": '{"$schema":"bad"}'}),
            ("vscode.diagnostics", {"language": "python", "source": "pass"}),
            ("vscode.diagnostics", {"language": "json", "source": "x" * 65537}),
            ("blender.inspect", []), ("blender.inspect", {"file": r"..\other.blend"}),
            ("blender.inspect", {"file": "c:test.blend"}), ("blender.inspect", {"file": "*.blend"}),
            ("blender.inspect", {"file": "sample.py"}), (None, self.vs),
        ):
            self.assertFalse(self.board.submit(kind, params)["ok"])
        wb.vscode_diagnostics.assert_not_called()
        wb.inspect_library.assert_not_called()

    def test_configuration_is_mandatory(self):
        with patch.dict(os.environ, BCU_VSCODE_EXE="", BCU_BLENDER_ROOT=""):
            self.assertEqual(self.board.submit("vscode.diagnostics", self.vs)["error"],
                             "VSCODE_NOT_CONFIGURED")
            self.assertEqual(self.board.submit("blender.inspect", self.blend)["error"],
                             "BLENDER_NOT_CONFIGURED")
        self.assertFalse(self.board.status()["jobs"])

    def test_one_lane_does_not_block_the_other(self):
        running = self.blocked()
        waiting = self.board.submit("vscode.diagnostics", self.vs)["job_id"]
        other = self.board.submit("blender.inspect", self.blend)["job_id"]
        self.assertEqual(_wait(self.board, other)["state"], "succeeded")
        self.assertEqual(self.board.status(running)["state"], "running")
        self.assertEqual(self.board.status(waiting)["state"], "queued")
        self.assertEqual(self.board.cancel(running)["error"], "JOB_NOT_QUEUED")
        self.assertEqual(self.board.cancel(waiting)["state"], "cancelled")
        self.assertIsNone(self.board._jobs[waiting].params)
        self.barrier.set()
        self.assertEqual(_wait(self.board, running)["state"], "succeeded")
        wb.vscode_diagnostics.assert_called_once()

    def test_fifo_and_arguments_snapshot(self):
        self.blocked()
        sample = dict(self.vs, source="original")
        self.board.submit("vscode.diagnostics", sample)
        sample["source"] = "changed"
        last = self.board.submit("vscode.diagnostics", sample)["job_id"]
        self.barrier.set()
        _wait(self.board, last)
        values = [call.args[1] for call in wb.vscode_diagnostics.call_args_list]
        self.assertEqual(values, [self.vs["source"], "original", "changed"])

    def test_queue_overflow_timeout_and_result_retention(self):
        running = self.blocked()
        for _ in range(wb._WAIT_LIMIT):
            queued = self.board.submit("vscode.diagnostics", self.vs)["job_id"]
        self.assertEqual(self.board.submit("vscode.diagnostics", self.vs)["error"], "QUEUE_FULL")
        self.now += wb._QUEUE_SECONDS
        self.assertEqual(self.board.status(queued)["result"]["error"], "QUEUE_TIMEOUT")
        self.assertIsNone(self.board._jobs[queued].params)
        self.barrier.set()
        _wait(self.board, running)
        self.now += wb._KEEP_SECONDS
        self.assertEqual(self.board.status(queued)["error"], "UNKNOWN_JOB")
        self.assertEqual(self.board.status()["jobs"], [])
        wb.vscode_diagnostics.assert_called_once()

    def test_no_raw_names_source_messages_or_error_strings(self):
        for kind, data in (("vscode.diagnostics", self.vs), ("blender.inspect", self.blend)):
            job = self.board.submit(kind, data)["job_id"]
            report = _wait(self.board, job)
            self.assertNotIn("private", str(report))
            self.assertIn("counts", report["result"])
            report["result"]["counts"].clear()
            self.assertTrue(self.board.status(job)["result"]["counts"])
        self.assertNotIn("private", str(self.board.status()))
        self.assertNotIn("result", self.board.status()["jobs"][0])
        wb.inspect_library.side_effect = [RuntimeError("private"), {"ok": False, "error": "private"}]
        for _ in range(2):
            job = self.board.submit("blender.inspect", self.blend)["job_id"]
            self.assertEqual(_wait(self.board, job)["result"]["error"], "ADAPTER_FAILED")

    def test_timeout_terminates_job_and_lane_remains_reusable(self):
        wb.inspect_library.side_effect = [{"ok": False, "error": "BLENDER_TIMEOUT"}, _library()]
        first = self.board.submit("blender.inspect", self.blend)["job_id"]
        self.assertEqual(_wait(self.board, first)["state"], "timed_out")
        second = self.board.submit("blender.inspect", self.blend)["job_id"]
        self.assertEqual(_wait(self.board, second)["state"], "succeeded")

    def test_shutdown_drops_queued_tasks_and_joins_running_adapter(self):
        self.blocked()
        pending = self.board.submit("vscode.diagnostics", self.vs)["job_id"]
        closing = threading.Thread(target=self.board.close)
        closing.start()
        with self.board._changed:
            self.assertTrue(self.board._changed.wait_for(lambda: self.board._closed, timeout=2))
            self.assertEqual(self.board._jobs[pending].state, "cancelled")
        self.barrier.set()
        closing.join(2)
        self.assertFalse(closing.is_alive())
        self.assertFalse(self.board._threads or self.board._jobs)
        self.assertEqual(self.board.submit("vscode.diagnostics", self.vs)["error"], "WORKBENCH_CLOSED")
        wb.vscode_diagnostics.assert_called_once()

    def test_public_api_and_unknown_jobs(self):
        with patch.object(wb, "_board", self.board):
            self.assertFalse(wb.workbench_status("missing")["ok"])
            self.assertFalse(wb.workbench_cancel("missing")["ok"])
            task = wb.workbench_submit("blender.inspect", self.blend)
            _wait(self.board, task["job_id"])
            self.assertEqual(wb.workbench_status(task["job_id"])["state"], "succeeded")


@unittest.skipUnless(os.name == "nt" and os.getenv("BCU_TEST_WORKBENCH") == "1",
                     "Opt in with trusted local Blender and Microsoft VS Code installations.")
class WorkbenchIntegration(unittest.TestCase):
    def test_simultaneous_synthetic_inputs(self):
        import win32gui
        import win32process
        from bcu.explorer import _Guard
        from bcu.real_probe import _executable, _run_job
        # The user may continue working. Attribute events to our own new app
        # processes only. Do not query any window title, executable path or input.
        launched, seen = set(), set()
        original_create = win32process.CreateProcess
        original_popen = subprocess.Popen

        def create(*args, **kwargs):
            info = original_create(*args, **kwargs)
            launched.add(info[2])
            return info

        def popen(*args, **kwargs):
            proc = original_popen(*args, **kwargs)
            launched.add(proc.pid)
            return proc

        class Observer(_Guard):
            def observe(self, hwnd):
                if hwnd:
                    try:
                        seen.add(win32process.GetWindowThreadProcessId(hwnd)[1])
                    except Exception:
                        pass  # A window may already have closed before delivery.

            def _event(self, _hook, event, hwnd, *_args):
                if event == 3:
                    self.observe(hwnd)

            def check(self):
                win32gui.PumpWaitingMessages()
                self.observe(win32gui.GetForegroundWindow())
                self.changes = len(launched.intersection(seen))

        guard = Observer(0)
        self.addCleanup(guard.close)
        with tempfile.TemporaryDirectory(prefix="bcu-workbench-") as tmp, patch.dict(
                os.environ, BCU_BLENDER_ROOT=tmp), patch.object(
                win32process, "CreateProcess", create), patch.object(subprocess, "Popen", popen):
            setup = _run_job(_executable(), Path(tmp), {"mode": "fixture"})
            self.assertTrue(setup["ok"], setup)
            board = wb._Workbench()
            try:
                source = {"language": "json", "source": '{"private_sample": }'}
                first = board.submit("vscode.diagnostics", source)["job_id"]
                second = board.submit("blender.inspect", {"file": "source.blend"})["job_id"]
                waiting = board.submit("vscode.diagnostics", source)["job_id"]
                self.assertEqual(board.cancel(waiting)["state"], "cancelled")
                deadline = time.monotonic() + 50
                while time.monotonic() < deadline:
                    guard.check()
                    if all(j["state"] not in ("running", "queued") for j in board.status()["jobs"]):
                        break
                    time.sleep(0.03)
                a, b = board.status(first), board.status(second)
                self.assertEqual(a["state"], "succeeded", a)
                self.assertEqual(b["state"], "succeeded", b)
                self.assertGreater(a["result"]["counts"]["error"], 0)
                self.assertEqual(b["result"]["counts"]["objects"], 1)
                self.assertNotIn("private_sample", str(a))
                self.assertNotIn("source.blend", str(b))
                self.assertNotIn("BCU Probe", str(b))
                jobs = [board._jobs[key] for key in (first, second)]
                self.assertLess(max(j.started for j in jobs), min(j.finished for j in jobs))
                guard.check()
                self.assertGreaterEqual(len(launched), 3)
                self.assertTrue(seen)
                self.assertEqual(guard.changes, 0)
            finally:
                board.close()
            self.assertFalse(board._threads or board._jobs)
