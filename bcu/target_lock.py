"""A non-blocking lease shared by cooperating BCU clients for one Windows PID.

Use the same target_lock(pid) around both a preview and each separate apply.
Do not hold the lock while waiting for a human, and always revalidate on apply.
"""
from __future__ import annotations

import atexit
from collections import OrderedDict
from contextlib import contextmanager
import ctypes as ct
import hashlib
import os
import threading
import time


_WAIT_OBJECT_0 = 0
_WAIT_ABANDONED = 0x80
_WAIT_TIMEOUT = 0x102
_MAX_IDLE = 64
_TTL = 60.0
_P = ct.c_void_p
_U = ct.c_uint32


class TargetLockError(RuntimeError):
    """Only stable codes leave this module; never expose the SID or object name."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _bind(lib, name, result, *args):
    fn = getattr(lib, name)
    fn.restype = result
    fn.argtypes = args
    return fn


class _WindowsMutex:
    def __init__(self):
        kernel = ct.WinDLL("kernel32", use_last_error=True)
        self._create = _bind(kernel, "CreateMutexExW", _P, _P, ct.c_wchar_p, _U, _U)
        self._wait = _bind(kernel, "WaitForSingleObject", _U, _P, _U)
        self.release = _bind(kernel, "ReleaseMutex", ct.c_int, _P)
        self.close = _bind(kernel, "CloseHandle", ct.c_int, _P)
        self.key = self._user_key(kernel)

    def _user_key(self, kernel):
        # The same user can run clients with different languages, usernames,
        # profiles or working directories. Hash the OS token's binary user SID.
        adv = ct.WinDLL("advapi32", use_last_error=True)
        get_process = _bind(kernel, "GetCurrentProcess", _P)
        open_token = _bind(adv, "OpenProcessToken", ct.c_int, _P, _U, _P)
        info = _bind(adv, "GetTokenInformation", ct.c_int, _P, _U, _P, _U, _P)
        size_of_sid = _bind(adv, "GetLengthSid", _U, _P)
        token, size = _P(), _U()
        if not open_token(get_process(), 0x8, ct.byref(token)):  # TOKEN_QUERY
            raise TargetLockError("TARGET_LOCK_UNAVAILABLE")
        try:
            info(token, 1, None, 0, ct.byref(size))  # TokenUser
            if not ct.sizeof(_P) <= size.value <= 65536:
                raise TargetLockError("TARGET_LOCK_UNAVAILABLE")
            data = ct.create_string_buffer(size.value)
            if not info(token, 1, data, len(data), ct.byref(size)):
                raise TargetLockError("TARGET_LOCK_UNAVAILABLE")
            sid = _P.from_buffer(data).value  # TOKEN_USER begins with SID_AND_ATTRIBUTES.Sid
            base = ct.addressof(data)
            if not sid or not base <= sid <= base + len(data) - 8:
                raise TargetLockError("TARGET_LOCK_UNAVAILABLE")
            length = size_of_sid(sid)
            if not 8 <= length <= 68 or sid + length > base + len(data):
                raise TargetLockError("TARGET_LOCK_UNAVAILABLE")
            return hashlib.blake2s(ct.string_at(sid, length), digest_size=16).hexdigest()
        finally:
            self.close(token)

    def create(self, pid):
        name = f"Local\\BetterComputerUse.target.v1.{self.key}.{pid}"
        # Non-inheritable, default DACL, SYNCHRONIZE | MUTEX_MODIFY_STATE.
        # Do not request initial ownership: a single zero-time wait handles both
        # newly created objects and objects another process already holds.
        return self._create(None, name, 0, 0x00100001)

    def wait(self, handle):
        return self._wait(handle, 0)


class _Pool:
    def __init__(self, native, clock=time.monotonic):
        self.native = native
        self.clock = clock
        self.lock = threading.Lock()
        self.active = set()
        self.idle = OrderedDict()

    def _trim(self):
        now = self.clock()
        while self.idle:
            expires, handle = next(iter(self.idle.values()))
            if len(self.idle) <= _MAX_IDLE and expires > now:
                break
            self.idle.popitem(last=False)
            self.native.close(handle)

    def close_idle(self):
        with self.lock:
            while self.idle:
                _, (_, handle) = self.idle.popitem(last=False)
                self.native.close(handle)

    @contextmanager
    def take(self, pid):
        # Windows mutexes are recursive on the owning thread. For BCU, re-entry
        # is a conflict too. The bookkeeping lock is never held over a dispatch.
        with self.lock:
            if pid in self.active:
                raise TargetLockError("TARGET_BUSY")
            self._trim()
            _, handle = self.idle.pop(pid, (None, None))
            self.active.add(pid)
        keep = False
        try:
            if self.native is None:
                yield  # Portable unit tests only. Windows never falls back here.
                return
            handle = handle or self.native.create(pid)
            if not handle:
                raise TargetLockError("TARGET_LOCK_UNAVAILABLE")
            status = self.native.wait(handle)
            if status == _WAIT_TIMEOUT:
                keep = True
                raise TargetLockError("TARGET_BUSY")
            if status not in (_WAIT_OBJECT_0, _WAIT_ABANDONED):
                raise TargetLockError("TARGET_LOCK_UNAVAILABLE")
            try:
                # WAIT_ABANDONED grants ownership. Release it, but do not dispatch
                # an action against state possibly left half-changed by its predecessor.
                if status == _WAIT_ABANDONED:
                    raise TargetLockError("TARGET_ABANDONED")
                yield
            finally:
                if not self.native.release(handle):
                    raise TargetLockError("TARGET_LOCK_RELEASE_FAILED")
                keep = True
        finally:
            with self.lock:
                self.active.discard(pid)
                if keep:
                    # An overlapping client may still have a plan to check. Keep
                    # the kernel object alive briefly, without retaining ownership.
                    self.idle[pid] = (self.clock() + _TTL, handle)
                    self._trim()
                elif handle:
                    self.native.close(handle)


_pool = None
_init = threading.Lock()


def _shared_pool():
    global _pool
    with _init:
        if _pool is None:
            try:
                backend = _WindowsMutex() if os.name == "nt" else None
            except (OSError, AttributeError) as exc:
                raise TargetLockError("TARGET_LOCK_UNAVAILABLE") from exc
            _pool = _Pool(backend)
            atexit.register(_pool.close_idle)
        return _pool


@contextmanager
def target_lock(pid: int):
    """Serialize one BCU dispatch per target PID. Never retry a busy target."""
    if type(pid) is not int or not 0 < pid <= 0xffffffff:
        raise TargetLockError("INVALID_TARGET_PID")
    with _shared_pool().take(pid):
        yield
