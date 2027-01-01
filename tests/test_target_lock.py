"""Local mutex and subprocess tests only. No GUI, application or device access."""
from contextlib import contextmanager
import os
from pathlib import Path
import subprocess
import sys
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from bcu import target_lock as locks


class TargetLockTests(unittest.TestCase):
    def backend(self, status=0):
        return Mock(create=Mock(return_value=716), wait=Mock(return_value=status),
                    release=Mock(return_value=True), close=Mock(return_value=True))

    def test_invalid_ids_do_not_create_native_objects(self):
        with patch.object(locks, "_shared_pool") as pool:
            for pid in (None, True, 0, -1, 2**32, 1.0, "1", [], {}):
                with self.subTest(pid=pid), self.assertRaisesRegex(
                        locks.TargetLockError, "INVALID_TARGET_PID"):
                    with locks.target_lock(pid):
                        self.fail("Invalid PID reached dispatch")
            pool.assert_not_called()

    def test_same_thread_cannot_reenter_windows_recursive_mutex(self):
        backend = self.backend()
        pool = locks._Pool(backend)
        with pool.take(1234):
            with self.assertRaisesRegex(locks.TargetLockError, "TARGET_BUSY"):
                with pool.take(1234):
                    self.fail("Recursive dispatch")
        self.assertEqual(backend.wait.call_count, 1)
        backend.release.assert_called_once_with(716)

    def test_local_compatibility_path_allows_another_target_while_first_is_busy(self):
        pool = locks._Pool(None)
        states = []

        def attempt():
            for pid in (100, 200):
                try:
                    with pool.take(pid):
                        states.append("acquired")
                except locks.TargetLockError as exc:
                    states.append(exc.code)

        with pool.take(100):
            thread = threading.Thread(target=attempt)
            thread.start()
            thread.join(timeout=2)
            self.assertFalse(thread.is_alive())
        self.assertEqual(states, ["TARGET_BUSY", "acquired"])
        self.assertFalse(pool.active or pool.idle)

    def test_zero_wait_and_unprivileged_session_namespace(self):
        backend = object.__new__(locks._WindowsMutex)
        backend.key = "isolated"
        backend._wait = Mock(return_value=locks._WAIT_TIMEOUT)
        backend._create = Mock(return_value=7)
        self.assertEqual(backend.wait(backend.create(101)), locks._WAIT_TIMEOUT)
        backend._create.assert_called_once_with(None, r"Local\BetterComputerUse.target.v1.isolated.101",
                                                0, 0x00100001)
        backend._wait.assert_called_once_with(7, 0)

    def test_busy_does_not_dispatch_release_or_retry(self):
        backend = self.backend(locks._WAIT_TIMEOUT)
        pool = locks._Pool(backend)
        with self.assertRaisesRegex(locks.TargetLockError, "TARGET_BUSY"):
            with pool.take(111):
                self.fail("Should not dispatch")
        backend.wait.assert_called_once_with(716)
        backend.release.assert_not_called()
        self.assertFalse(pool.active)
        pool.close_idle()
        backend.close.assert_called_once_with(716)

    def test_real_wait_abandoned_value_releases_ownership_without_dispatch(self):
        backend = self.backend(locks._WAIT_ABANDONED)
        pool = locks._Pool(backend)
        with self.assertRaisesRegex(locks.TargetLockError, "TARGET_ABANDONED"):
            with pool.take(1):
                self.fail("Abandoned state requires a new preview")
        backend.release.assert_called_once_with(716)
        backend.wait.return_value = locks._WAIT_OBJECT_0
        with pool.take(1):
            pass
        self.assertEqual(backend.release.call_count, 2)

    def test_os_denial_never_falls_back_to_an_unlocked_dispatch(self):
        with (patch.object(locks, "_pool", None), patch.object(locks.os, "name", "nt"),
              patch.object(locks, "_WindowsMutex", side_effect=PermissionError)):
            with self.assertRaisesRegex(locks.TargetLockError, "TARGET_LOCK_UNAVAILABLE"):
                with locks.target_lock(55):
                    self.fail("No fallback")

    def test_creation_and_wait_failures_are_rejected_and_cleaned_up(self):
        for handle, status in ((None, 0), (716, 0xffffffff), (716, 42)):
            backend = self.backend(status)
            backend.create.return_value = handle
            pool = locks._Pool(backend)
            with self.assertRaisesRegex(locks.TargetLockError, "TARGET_LOCK_UNAVAILABLE"):
                with pool.take(123):
                    self.fail("Native failure must not authorize an action")
            self.assertFalse(pool.idle or pool.active)
            self.assertEqual(backend.close.call_count, int(bool(handle)))
            backend.release.assert_not_called()

    def test_failed_unlock_closes_the_handle_and_marks_outcome(self):
        backend = self.backend()
        backend.release.return_value = False
        pool = locks._Pool(backend)
        with self.assertRaisesRegex(locks.TargetLockError, "TARGET_LOCK_RELEASE_FAILED"):
            with pool.take(123):
                pass
        backend.close.assert_called_once_with(716)
        self.assertFalse(pool.idle or pool.active)

    def test_action_exception_releases_and_preserves_original_error(self):
        backend = self.backend()
        pool = locks._Pool(backend)
        with self.assertRaisesRegex(ValueError, "body"):
            with pool.take(123):
                raise ValueError("body")
        backend.release.assert_called_once_with(716)
        with pool.take(123):
            pass
        backend.create.assert_called_once_with(123)

    def test_idle_handles_bounded_and_expire_lazily(self):
        now = 0.0
        backend = self.backend()
        backend.create.side_effect = lambda pid: pid + 100
        pool = locks._Pool(backend, clock=lambda: now)
        for pid in range(1, locks._MAX_IDLE + 2):
            with pool.take(pid):
                pass
        self.assertEqual(len(pool.idle), locks._MAX_IDLE)
        backend.close.assert_called_once_with(101)
        now = locks._TTL
        with pool.take(1):
            self.assertFalse(pool.idle)
        self.assertEqual(backend.close.call_count, locks._MAX_IDLE + 1)
        pool.close_idle()
        self.assertFalse(pool.idle)


# The child loads only the module under test. Its only IPC consists of UTF-8
# status markers and a one-byte finish/abandon choice on anonymous pipes.
_CHILD = r"""
import os, runpy, sys, threading
timer = threading.Timer(10, lambda: os._exit(91))
timer.daemon = True
timer.start()
module = runpy.run_path(sys.argv[1])
out = sys.stdout.buffer
try:
    with module["target_lock"](int(sys.argv[2])):
        out.write("持有锁\n".encode("utf-8"))
        out.flush()
        if sys.stdin.buffer.read(1) == b"!":
            os._exit(37)  # Model a crashed owner; only this test process exits.
except module["TargetLockError"] as error:
    out.write((error.code + "\n").encode("utf-8"))
"""


@contextmanager
def _child(pid):
    command = [getattr(sys, "_base_executable", sys.executable), "-I", "-S", "-c",
               _CHILD, str(Path(locks.__file__).resolve()), str(pid)]
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW) as process:
        try:
            line = process.stdout.readline().decode("utf-8").strip()
            if not line:
                raise AssertionError("No response from mutex test child")
            yield process, line
        finally:
            process.stdin.close()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=3)
                raise


@unittest.skipUnless(os.name == "nt", "Real Windows named mutex tests")
class WindowsProcessTests(unittest.TestCase):
    def setUp(self):
        # Use only this test process's PID as a key. No other app is queried.
        self.pid = os.getpid()

    def test_another_process_and_unicode_marker(self):
        with _child(self.pid) as (child, status):
            self.assertEqual(status, "持有锁")
            with self.assertRaisesRegex(locks.TargetLockError, "TARGET_BUSY"):
                with locks.target_lock(self.pid):
                    self.fail("Existing owner was not protected")
            with locks.target_lock(child.pid):
                self.assertIsNone(child.poll())
        self.assertEqual(child.returncode, 0)
        with locks.target_lock(self.pid):
            pass

    def test_child_cannot_acquire_parents_lease(self):
        with locks.target_lock(self.pid):
            with _child(self.pid) as (child, status):
                self.assertEqual(status, "TARGET_BUSY")
        self.assertEqual(child.returncode, 0)

    def test_conflicting_dispatch_does_not_reach_adapter_or_replay_plan(self):
        from bcu import live
        window = SimpleNamespace(pid=self.pid)
        with (patch.object(live.desktop, "_with_binding", side_effect=lambda _, fn: fn(window)),
              patch.object(live, "enabled", return_value=["scroll.down"]),
              patch.object(live, "_dispatch_locked", return_value={"ok": True, "guard": {"v": 1}}) as adapter):
            plans = live.WindowPlans()
            first = plans.preview("mock", "scroll.down", {"child_hwnd": 11})
            self.assertIn("plan", first)
            with _child(self.pid) as (_, status):
                self.assertEqual(status, "持有锁")
                rejected = plans.apply(first["plan"])
                self.assertEqual(rejected["error"], "TARGET_BUSY")
                self.assertFalse(rejected["outcome_unknown"])
                concurrent = plans.preview("mock", "scroll.down", {"child_hwnd": 11})
                self.assertEqual(concurrent["error"], "TARGET_BUSY")
            self.assertEqual(plans.apply(first["plan"])["error"], "INVALID_OR_EXPIRED_PLAN")
            adapter.assert_called_once()

    def test_abandoned_owner_with_surviving_preview_handle(self):
        with locks.target_lock(self.pid):
            pass
        with _child(self.pid) as (child, status):
            self.assertEqual(status, "持有锁")
            child.stdin.write(b"!")
            child.stdin.flush()
            self.assertEqual(child.wait(timeout=5), 37)
        with self.assertRaisesRegex(locks.TargetLockError, "TARGET_ABANDONED"):
            with locks.target_lock(self.pid):
                self.fail("Should require a new preview")
        with locks.target_lock(self.pid):
            pass


if __name__ == "__main__":
    unittest.main()
