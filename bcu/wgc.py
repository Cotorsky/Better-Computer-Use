"""One Windows.Graphics.Capture frame from an exact top-level HWND.

Only CreateForWindow is used. The native worker runs in isolation, reads no
files, and returns bounded B8G8R8A8 bytes through a private anonymous pipe.
"""
from __future__ import annotations

from contextlib import ExitStack
import ctypes as ct
from ctypes import wintypes as wt
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import time
import uuid

P = ct.c_void_p
PP = ct.POINTER(P)
U = ct.c_uint32
I = ct.c_int32
_BGRA8 = 87  # DXGI_FORMAT_B8G8R8A8_UNORM
_MAX_PIXELS = 16_777_216
_EXCLUDED = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "#32769"}


class WgcError(RuntimeError):
    def __init__(self, code: str, message: str = ""):
        self.code = code
        self.message = message or code
        super().__init__(self.message)


class _Size(ct.Structure):
    _fields_ = [("width", I), ("height", I)]


class _TextureDesc(ct.Structure):
    _fields_ = [(n, U) for n in (
        "width", "height", "mips", "array", "format", "samples", "quality",
        "usage", "bind", "cpu_access", "misc",
    )]


class _Mapped(ct.Structure):
    _fields_ = [("data", P), ("row_pitch", U), ("depth_pitch", U)]


def _guid(value):
    return (ct.c_ubyte * 16).from_buffer_copy(uuid.UUID(value).bytes_le)


def _check(status, operation):
    if status < 0:
        hr = status & 0xffffffff
        code = {0x80070005: "WGC_ACCESS_DENIED", 0x80040154: "WGC_UNAVAILABLE",
                0x80004002: "WGC_INTERFACE_UNAVAILABLE", 0x80000013: "TARGET_CLOSED",
                0x887a0005: "WGC_DEVICE_REMOVED"}.get(hr, "WGC_API_FAILED")
        raise WgcError(code, f"{operation} returned 0x{hr:08x}")


def _bind(lib, name, result, *types):
    fn = getattr(lib, name)
    fn.argtypes = types
    fn.restype = result
    return fn


def _method(obj, slot, result, *types):
    if not obj.value:
        raise WgcError("WGC_NULL_INTERFACE")
    address = ct.cast(obj, ct.POINTER(ct.POINTER(P)))[0][slot]
    method = ct.WINFUNCTYPE(result, P, *types)(address)
    return lambda *args: method(obj, *args)


def _validate(hwnd, pid, timeout):
    if (type(hwnd) is not int or not 0 < hwnd <= sys.maxsize
            or type(pid) is not int or not 0 < pid <= 0xffffffff
            or type(timeout) not in (int, float) or not 0.05 <= timeout <= 15):
        raise WgcError("INVALID_ARGUMENT")
    if sys.platform != "win32":
        raise WgcError("WINDOWS_REQUIRED")


def _size(width, height):
    if (min(width, height) <= 0 or max(width, height) > 16384
            or width * height > _MAX_PIXELS):
        raise WgcError("WINDOW_SIZE_UNSUPPORTED")
    return width, height


def _guard(user, hwnd, pid):
    """Disallow shell and desktop HWNDs, child windows and stale PID pairs."""
    if (hwnd in (_bind(user, "GetDesktopWindow", P)(), _bind(user, "GetShellWindow", P)())
            or _bind(user, "GetAncestor", P, P, U)(hwnd, 2) != hwnd
            or not _bind(user, "IsWindowVisible", I, P)(hwnd)):
        raise WgcError("TARGET_MISMATCH")
    name = ct.create_unicode_buffer(256)
    owner = U()
    tid = _bind(user, "GetWindowThreadProcessId", U, P, P)(hwnd, ct.byref(owner))
    if (not tid or owner.value != pid or pid == os.getpid()
            or not _bind(user, "GetClassNameW", I, P, wt.LPWSTR, I)(hwnd, name, len(name))
            or name.value in _EXCLUDED):
        raise WgcError("TARGET_MISMATCH")
    if _bind(user, "IsIconic", I, P)(hwnd):
        raise WgcError("WINDOW_MINIMIZED")
    affinity = U()
    if not _bind(user, "GetWindowDisplayAffinity", I, P, P)(hwnd, ct.byref(affinity)):
        raise WgcError("CAPTURE_PROTECTION_UNKNOWN")
    if affinity.value:
        raise WgcError("CAPTURE_PROTECTED")
    rect = wt.RECT()
    if not _bind(user, "GetWindowRect", I, P, P)(hwnd, ct.byref(rect)):
        raise WgcError("TARGET_CHANGED")
    _size(rect.right - rect.left, rect.bottom - rect.top)
    return tid, name.value, rect.left, rect.top, rect.right, rect.bottom


def _release(obj):
    if obj.value:
        _method(obj, 2, U)()


def _close(obj):
    # IClosable.Close is available on the frame, session and frame pool.
    closable = P()
    status = _method(obj, 0, I, P, PP)(_guid("30d5a829-7fa4-4026-83bb-d75bae4ea99e"),
                                       ct.byref(closable))
    if status >= 0 and closable.value:
        try:
            _method(closable, 6, I)()
        finally:
            _release(closable)


class _Capture:
    """WinRT/D3D11 ABI calls. All acquired references are released in LIFO order."""

    def __init__(self, stack):
        self.stack = stack
        self.rt = ct.WinDLL("combase")
        self.d3d = ct.WinDLL("d3d11")
        _check(_bind(self.rt, "RoInitialize", I, U)(1), "RoInitialize")
        stack.callback(_bind(self.rt, "RoUninitialize", None))

    def ptr(self):
        obj = P()
        self.stack.callback(_release, obj)
        return obj

    def query(self, obj, iid, optional=False):
        result = self.ptr()
        status = _method(obj, 0, I, P, PP)(_guid(iid), ct.byref(result))
        if optional and (status & 0xffffffff) == 0x80004002:
            return None
        _check(status, "QueryInterface")
        return result

    def factory(self, name, interface):
        title = "Windows.Graphics.Capture." + name
        runtime_class = P()
        _check(_bind(self.rt, "WindowsCreateString", I, wt.LPCWSTR, U, PP)(
            title, len(title), ct.byref(runtime_class)), "WindowsCreateString")
        try:
            result = self.ptr()
            _check(_bind(self.rt, "RoGetActivationFactory", I, P, P, PP)(
                runtime_class, _guid(interface), ct.byref(result)), name)
            return result
        finally:
            _bind(self.rt, "WindowsDeleteString", I, P)(runtime_class)

    def create_device(self):
        device, context = self.ptr(), self.ptr()
        create = _bind(self.d3d, "D3D11CreateDevice", I, P, U, P, U, P, U, U, PP, P, PP)
        # Hardware, BGRA support, default feature level list, SDK version 7.
        status = create(None, 1, None, 0x20, None, 0, 7, ct.byref(device), None, ct.byref(context))
        if status < 0:
            # WARP allows the same single-window capture on software-only machines.
            device, context = self.ptr(), self.ptr()
            status = create(None, 5, None, 0x20, None, 0, 7, ct.byref(device), None, ct.byref(context))
        _check(status, "D3D11CreateDevice")
        dxgi = self.query(device, "54ec77fa-1377-44e6-8c32-88fd5f44c84c")
        wrapped = self.ptr()
        _check(_bind(self.d3d, "CreateDirect3D11DeviceFromDXGIDevice", I, P, PP)(
            dxgi, ct.byref(wrapped)), "CreateDirect3D11DeviceFromDXGIDevice")
        self.device, self.context = device, context
        self.projected = self.query(wrapped, "a37624ab-8d5f-4650-9d3e-9eae3d9bc670")

    def start(self, hwnd):
        factory = self.factory("GraphicsCaptureItem", "3628e81b-3cac-4c60-b7f4-23ce0e0c3356")
        item, size = self.ptr(), _Size()
        _check(_method(factory, 3, I, P, P, PP)(
            hwnd, _guid("79c3f95b-31f7-4ec2-a464-632ef5d30760"), ct.byref(item)), "CreateForWindow")
        _check(_method(item, 7, I, P)(ct.byref(size)), "GraphicsCaptureItem.Size")
        self.dimensions = _size(size.width, size.height)
        factory = self.factory("Direct3D11CaptureFramePool", "589b103f-6bbc-5df5-a991-02e28b3b66d5")
        self.pool = self.ptr()
        _check(_method(factory, 6, I, P, I, I, _Size, PP)(
            self.projected, _BGRA8, 1, size, ct.byref(self.pool)), "CreateFreeThreaded")
        self.stack.callback(_close, self.pool)
        session = self.ptr()
        _check(_method(self.pool, 10, I, P, PP)(item, ct.byref(session)), "CreateCaptureSession")
        self.stack.callback(_close, session)
        cursor = self.query(session, "2c39ae40-7d2e-5044-804e-8b6799d4cf9e", optional=True)
        if cursor:
            _check(_method(cursor, 7, I, ct.c_ubyte)(0), "DisableCursorCapture")
        _check(_method(session, 6, I)(), "StartCapture")

    def next_frame(self, deadline):
        frame, size = self.ptr(), _Size()
        poll = _method(self.pool, 7, I, PP)
        while time.monotonic() < deadline:
            _check(poll(ct.byref(frame)), "TryGetNextFrame")
            if frame.value:
                break
            time.sleep(0.01)
        else:
            raise WgcError("WGC_TIMEOUT")
        self.stack.callback(_close, frame)
        _check(_method(frame, 8, I, P)(ct.byref(size)), "ContentSize")
        if (size.width, size.height) != self.dimensions:
            raise WgcError("WINDOW_MOVED_OR_RESIZED")
        surface = self.ptr()
        _check(_method(frame, 6, I, PP)(ct.byref(surface)), "Surface")
        dxgi = self.query(surface, "a9b3d012-3df2-4ee3-b8d1-8695f457d3c1")
        texture = self.ptr()
        _check(_method(dxgi, 3, I, P, PP)(
            _guid("6f15aaf2-d208-4e89-9ab4-489535d34f9c"), ct.byref(texture)), "GetInterface")
        return self.download(texture)

    def download(self, texture):
        desc = _TextureDesc()
        _method(texture, 10, None, P)(ct.byref(desc))
        if ((desc.width, desc.height) != self.dimensions or desc.format != _BGRA8
                or desc.mips != 1 or desc.array != 1 or desc.samples != 1):
            raise WgcError("WGC_TEXTURE_UNSUPPORTED")
        # D3D11_USAGE_STAGING and D3D11_CPU_ACCESS_READ.
        desc.usage, desc.bind, desc.cpu_access, desc.misc = 3, 0, 0x20000, 0
        staging = self.ptr()
        _check(_method(self.device, 5, I, P, P, PP)(
            ct.byref(desc), None, ct.byref(staging)), "CreateTexture2D")
        _method(self.context, 47, None, P, P)(staging, texture)  # CopyResource
        mapped = _Mapped()
        _check(_method(self.context, 14, I, P, U, U, U, P)(
            staging, 0, 1, 0, ct.byref(mapped)), "Map")
        try:
            stride = desc.width * 4
            if not mapped.data or not stride <= mapped.row_pitch <= 131072:
                raise WgcError("WGC_INVALID_STRIDE")
            if mapped.row_pitch == stride:
                return ct.string_at(mapped.data, stride * desc.height)
            # Strip GPU row padding; only the authorized window bytes leave the worker.
            return b"".join(ct.string_at(mapped.data + y * mapped.row_pitch, stride)
                            for y in range(desc.height))
        finally:
            _method(self.context, 15, None, P, U)(staging, 0)  # Unmap


def _native(hwnd, pid, timeout):
    _validate(hwnd, pid, timeout)
    deadline = time.monotonic() + timeout
    user = ct.WinDLL("user32")
    foreground = _bind(user, "GetForegroundWindow", P)
    initial = foreground()
    with ExitStack() as stack:
        if hasattr(user, "SetThreadDpiAwarenessContext"):
            dpi = _bind(user, "SetThreadDpiAwarenessContext", P, P)
            previous = dpi(P(-4))
            if previous:
                stack.callback(dpi, previous)
        identity = _guard(user, hwnd, pid)
        capturer = _Capture(stack)
        capturer.create_device()
        if _guard(user, hwnd, pid) != identity:
            raise WgcError("TARGET_CHANGED")
        capturer.start(hwnd)
        pixels = capturer.next_frame(deadline)
        if _guard(user, hwnd, pid) != identity:
            raise WgcError("TARGET_CHANGED")
        if initial != hwnd and foreground() == hwnd:
            raise WgcError("TARGET_BECAME_FOREGROUND")
        return *capturer.dimensions, pixels


def _image(width, height, pixels):
    from PIL import Image

    _size(width, height)
    if len(pixels) != width * height * 4:
        raise WgcError("WGC_INVALID_FRAME")
    image = Image.frombytes("RGB", (width, height), pixels, "raw", "BGRX")
    if all(lo == hi for lo, hi in image.getextrema()):
        raise WgcError("BLANK_FRAME")
    return image


def capture_in_worker(hwnd: int, pid: int, timeout: float = 2.0):
    """Call only in an already isolated worker with an external hard timeout."""
    return _image(*_native(hwnd, pid, timeout))


def capture_window(hwnd: int, pid: int, timeout: float = 5.0):
    """Capture one PIL RGB image. The child process is reaped even on timeout."""
    _validate(hwnd, pid, timeout)
    # Avoid a Windows venv launcher that could keep a grandchild alive on timeout.
    exe = getattr(sys, "_base_executable", sys.executable)
    try:
        result = subprocess.run(
            [exe, "-I", "-S", str(Path(__file__).resolve())],
            input=json.dumps([hwnd, pid, timeout]).encode("ascii"), capture_output=True,
            timeout=timeout, creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except subprocess.TimeoutExpired as exc:
        raise WgcError("WGC_TIMEOUT") from exc
    except OSError as exc:
        raise WgcError("WGC_WORKER_FAILED") from exc
    if result.returncode == 2:
        try:
            error = json.loads(result.stdout)
            raise WgcError(error["code"], error["message"])
        except (KeyError, TypeError, ValueError):
            pass
    if result.returncode or len(result.stdout) < 8:
        raise WgcError("WGC_WORKER_FAILED")
    width, height = struct.unpack_from("<II", result.stdout)
    return _image(width, height, result.stdout[8:])


if __name__ == "__main__":
    try:
        width, height, pixels = _native(*json.load(sys.stdin.buffer))
        sys.stdout.buffer.write(struct.pack("<II", width, height))
        sys.stdout.buffer.write(pixels)
    except WgcError as failure:
        print(json.dumps({"code": failure.code, "message": failure.message}))
        sys.exit(2)
