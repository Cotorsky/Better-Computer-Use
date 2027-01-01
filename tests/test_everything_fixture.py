"""A message-only test server with hard-coded synthetic rows and no file access.

There is no registered Everything class, file search, process discovery or
production fallback here. All requests must come from this test's parent PID.
"""
from contextlib import contextmanager
import ctypes as c
from ctypes import wintypes as w
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import threading
import time

_NAMES = ("项目 说明.txt", "项目 说明一览.pdf", "项目 说明书.docx")


def packed(names, total=None):
    """Synthetic NAME-only LIST2 with independent, explicit field packing."""
    table = bytearray(struct.pack("<5I", len(names) if total is None else total,
                                  len(names), 0, 1, 1))
    data = bytearray()
    first_data = 20 + 8 * len(names)
    for name in names:
        encoded = name.encode("utf-16-le")
        table += struct.pack("<II", 0, first_data + len(data))
        data += struct.pack("<I", len(encoded) // 2) + encoded + b"\0\0"
    return bytes(table + data)


def _server(test_pid):
    user = c.WinDLL("user32", use_last_error=True)
    kernel = c.WinDLL("kernel32", use_last_error=True)
    callback = c.WINFUNCTYPE(w.LPARAM, w.HWND, w.UINT, w.WPARAM, w.LPARAM)

    class WindowClass(c.Structure):
        _fields_ = [("style", w.UINT), ("proc", callback), ("extra", c.c_int), ("extra2", c.c_int),
                    ("instance", w.HANDLE), ("icon", w.HANDLE), ("cursor", w.HANDLE),
                    ("bg", w.HANDLE), ("menu", w.LPCWSTR), ("name", w.LPCWSTR)]

    class Data(c.Structure):
        _fields_ = [("command", c.c_size_t), ("bytes", w.DWORD), ("pointer", c.c_void_p)]

    def bind(lib, name, result, *params):
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = params, result
        return fn

    owner = bind(user, "GetWindowThreadProcessId", w.DWORD, w.HWND, c.POINTER(w.DWORD))
    get_class = bind(user, "GetClassNameW", c.c_int, w.HWND, w.LPWSTR, c.c_int)
    default = bind(user, "DefWindowProcW", w.LPARAM, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
    send = bind(user, "SendMessageTimeoutW", w.LPARAM, w.HWND, w.UINT, w.WPARAM,
                w.LPARAM, w.UINT, w.UINT, c.c_void_p)
    pending = []
    seen = []

    def own_client(hwnd):
        pid = w.DWORD()
        label = c.create_unicode_buffer(128)
        return (owner(hwnd, c.byref(pid)) and pid.value == test_pid
                and get_class(hwnd, label, len(label)) and label.value.startswith("BCU.LocalQuery."))

    @callback
    def handle(hwnd, msg, sender, ptr):
        if msg != 0x4A:
            return default(hwnd, msg, sender, ptr)
        if not ptr or not own_client(sender):
            return 0
        blob = Data.from_address(ptr)
        if blob.command != 18 or not blob.pointer or not 30 <= blob.bytes <= 320:
            return 0
        data = c.string_at(blob.pointer, blob.bytes)
        reply, token, flags, offset, limit, request, sort = struct.unpack_from("<7I", data)
        if (reply != sender or token == 0 or flags or offset or limit > 10
                or request != 1 or sort != 1 or data[28:] != 'file: "项目 说明"\0'.encode("utf-16-le")):
            return 0
        pending.append((reply, token, limit))
        return 1

    instance = bind(kernel, "GetModuleHandleW", w.HMODULE, w.LPCWSTR)(None)
    name = f"BCU.OnlySyntheticIndex.{os.getpid()}"
    cls = WindowClass(0, handle, 0, 0, instance, None, None, None, None, name)
    if not bind(user, "RegisterClassW", w.WORD, c.c_void_p)(c.byref(cls)):
        raise c.WinError(c.get_last_error())
    create = bind(user, "CreateWindowExW", w.HWND, w.DWORD, w.LPCWSTR, w.LPCWSTR,
                  w.DWORD, c.c_int, c.c_int, c.c_int, c.c_int, w.HWND, w.HMENU, w.HINSTANCE, c.c_void_p)
    hwnd = create(0x08000000, name, "", 0, 0, 0, 0, 0, c.c_void_p(-3), None, instance, None)
    if not hwnd:
        raise c.WinError(c.get_last_error())
    try:
        print(json.dumps({"pid": os.getpid(), "hwnd": hwnd}), flush=True)
        stop = threading.Event()

        def wait_parent():
            try:
                os.read(sys.stdin.fileno(), 1)
            finally:
                stop.set()
        threading.Thread(target=wait_parent, daemon=True).start()
        pump = bind(user, "PeekMessageW", w.BOOL, c.POINTER(w.MSG), w.HWND, w.UINT, w.UINT, w.UINT)
        dispatch = bind(user, "DispatchMessageW", w.LPARAM, c.POINTER(w.MSG))
        msg = w.MSG()
        until = time.monotonic() + 15
        while not stop.wait(.005) and time.monotonic() < until:
            while pump(c.byref(msg), hwnd, 0, 0, 1):
                dispatch(c.byref(msg))
            while pending:
                reply, token, amount = pending.pop(0)
                if not own_client(reply):
                    raise RuntimeError("Test recipient changed")
                payload = packed(_NAMES[:amount], total=len(_NAMES))
                buf = c.create_string_buffer(payload, len(payload))
                header = Data(token, len(payload), c.addressof(buf))
                result = c.c_size_t()
                if (not send(reply, 0x4A, hwnd if amount else 0, c.addressof(header), 0x22, 800,
                             c.byref(result)) or result.value != 1):
                    raise RuntimeError("Synthetic reply was rejected")
                seen.append(amount)
        print(json.dumps(seen), flush=True)
    finally:
        bind(user, "DestroyWindow", w.BOOL, w.HWND)(hwnd)
        bind(user, "UnregisterClassW", w.BOOL, w.LPCWSTR, w.HINSTANCE)(name, instance)


@contextmanager
def synthetic_server():
    command = [sys._base_executable, "-I", "-S", str(Path(__file__).resolve()),
               "--synthetic", str(os.getpid())]
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          creationflags=subprocess.CREATE_NO_WINDOW) as proc:
        target = None
        try:
            data = json.loads(proc.stdout.readline())
            if proc.pid != data["pid"]:
                raise RuntimeError("Unexpected test server")

            class Target:
                user = c.WinDLL("user32", use_last_error=True)
                hwnd, pid = data["hwnd"], data["pid"]
                calls = None

                def check(self):
                    from bcu.everything_identity import _owner
                    label = c.create_unicode_buffer(128)
                    read = self.user.GetClassNameW
                    read.argtypes, read.restype = [w.HWND, w.LPWSTR, c.c_int], c.c_int
                    if (proc.poll() is not None or _owner(self.user, self.hwnd)[1] != self.pid
                            or not read(self.hwnd, label, len(label))
                            or label.value != f"BCU.OnlySyntheticIndex.{self.pid}"):
                        raise RuntimeError("Test server identity changed")

            target = Target()
            target.check()
            yield target
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=2)
                raise
            if target is not None and proc.returncode == 0:
                target.calls = json.loads(proc.stdout.readline())


if __name__ == "__main__" and len(sys.argv) == 3 and sys.argv[1] == "--synthetic":
    _server(int(sys.argv[2]))
