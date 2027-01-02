"""Window-scoped, read-only Win32 access. Only the private fixture is writable."""

from __future__ import annotations

import base64
import ctypes as ct
from ctypes import wintypes as wt
from dataclasses import asdict, dataclass
import io
import json
import os
from pathlib import Path
import secrets
import struct
import subprocess
import sys
import sysconfig
import threading
import time

if sys.platform == "win32":
    if __name__ == "__main__" and len(sys.argv)==4 and sys.argv[1]=="--isolated":
        import site
        site.addsitedir(sys.argv[2])
    import pywintypes
    import win32api as api
    import win32con as con
    import win32gui as gui
    import win32process as proc

    _user = ct.WinDLL("user32", use_last_error=True)
    _kernel = ct.WinDLL("kernel32", use_last_error=True)
    _user.GetWindowDisplayAffinity.argtypes = [wt.HWND, ct.POINTER(wt.DWORD)]
    _kernel.QueryFullProcessImageNameW.argtypes = [
        wt.HANDLE, wt.DWORD, wt.LPWSTR, ct.POINTER(wt.DWORD)
    ]
    _win_errors = (pywintypes.error, OSError)
else:
    _win_errors = (OSError,)

_TTL = 300
_MAX_BINDINGS = 64
_LOCK = threading.Lock()
_CAPTURES = threading.BoundedSemaphore(2)
_EXCLUDED = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "#32769"}


@dataclass(frozen=True)
class _Window:
    hwnd: int
    pid: int
    tid: int
    created: str
    class_name: str
    executable: str


_bindings: dict[str, tuple[_Window, float]] = {}


def _error(code: str) -> dict:
    return {"ok": False, "error": code}


def _integer(value, low, high):
    return type(value) is int and low <= value <= high


def _identity(hwnd: int) -> _Window | None:
    """Reject inaccessible, hidden, child, shell and self windows."""
    try:
        if not gui.IsWindowVisible(hwnd) or gui.GetAncestor(hwnd, con.GA_ROOT) != hwnd:
            return None
        name = gui.GetClassName(hwnd)
        tid, pid = proc.GetWindowThreadProcessId(hwnd)
        if name in _EXCLUDED or not pid or pid == os.getpid():
            return None
        process = api.OpenProcess(con.PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        try:
            created = proc.GetProcessTimes(process)["CreationTime"].isoformat()
            buf = ct.create_unicode_buffer(32768)
            size = wt.DWORD(len(buf))
            if not _kernel.QueryFullProcessImageNameW(int(process), 0, buf, ct.byref(size)):
                return None
            return _Window(hwnd, pid, tid, created, name, os.path.basename(buf.value))
        finally:
            process.Close()
    except _win_errors:
        return None


def list_windows(limit: int = 50, include_titles: bool = False) -> dict:
    """List visible top-level windows. Titles are opt-in, untrusted content."""
    if not _integer(limit, 1, 200) or type(include_titles) is not bool:
        return _error("INVALID_ARGUMENT")
    if sys.platform != "win32":
        return _error("WINDOWS_REQUIRED")
    windows = []

    def visit(hwnd, _):
        if len(windows) < limit and (window := _identity(hwnd)):
            try:
                row = asdict(window)
                row["minimized"] = bool(gui.IsIconic(hwnd))
                if include_titles:
                    row["title"] = gui.GetWindowText(hwnd)[:200]
                windows.append(row)
            except _win_errors:
                pass  # Windows can close during enumeration.
        return True

    try:
        gui.EnumWindows(visit, None)
    except _win_errors:
        return _error("ENUMERATION_FAILED")
    return {"ok": True, "windows": windows}


def _prune():
    now = time.monotonic()
    for key, (_, deadline) in list(_bindings.items()):
        if now >= deadline:
            del _bindings[key]


def bind_window(hwnd: int, pid: int) -> dict:
    """Check the target and bind its identity. A binding alone never authorizes changes."""
    if not _integer(hwnd, 1, sys.maxsize) or not _integer(pid, 1, 0xFFFFFFFF):
        return _error("INVALID_ARGUMENT")
    if sys.platform != "win32":
        return _error("WINDOWS_REQUIRED")
    window = _identity(hwnd)
    if not window or window.pid != pid:
        return _error("TARGET_MISMATCH")
    with _LOCK:
        _prune()
        if len(_bindings) >= _MAX_BINDINGS:
            return _error("BINDING_LIMIT")
        token = secrets.token_urlsafe(24)
        _bindings[token] = window, time.monotonic() + _TTL
    return {"ok": True, "binding": token, "window": asdict(window), "ttl_seconds": _TTL}


def release_window(binding: str) -> dict:
    """Forget a binding without closing its window."""
    if not isinstance(binding, str):
        return _error("INVALID_ARGUMENT")
    with _LOCK:
        _prune()
        return {"ok": True, "released": _bindings.pop(binding, None) is not None}


def _remaining(binding):
    with _LOCK:
        item=_bindings.get(binding)
        return max(0.,item[1]-time.monotonic()) if item else 0.


def _run_worker(mode, payload, timeout):
    try:
        args = [sys.executable, "-I", str(Path(__file__).resolve()), mode]
        if mode == "capture":
            # A venv launcher can outlive its timeout as a grandchild. Pin the
            # real interpreter, then load only this installation's libraries.
            args = [sys._base_executable, "-I", "-S", str(Path(__file__).resolve()),
                    "--isolated",sysconfig.get_path("purelib"),mode]
        result = subprocess.run(
            args,
            input=json.dumps(payload).encode("ascii"),
            capture_output=True, timeout=timeout,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        if not result.returncode:
            data = json.loads(result.stdout)
            if isinstance(data, dict) and type(data.get("ok")) is bool:
                return data
    except subprocess.TimeoutExpired:
        return _error("WORKER_TIMEOUT")
    except (OSError, ValueError):
        pass
    return _error("WORKER_FAILED")


def _with_binding(binding, read):
    """Discard a read if its target changes or its binding expires in flight."""
    if not isinstance(binding, str):
        return _error("INVALID_ARGUMENT")
    if sys.platform != "win32":
        return _error("WINDOWS_REQUIRED")
    with _LOCK:
        _prune()
        if binding not in _bindings:
            return _error("BINDING_UNKNOWN_OR_EXPIRED")
        window, _ = _bindings[binding]
    if _identity(window.hwnd) != window:
        release_window(binding)
        return _error("TARGET_CHANGED")
    result = read(window)
    with _LOCK:
        _prune()
        if binding not in _bindings:
            return _error("BINDING_UNKNOWN_OR_EXPIRED")
    if _identity(window.hwnd) != window:
        release_window(binding)
        return _error("TARGET_CHANGED")
    return result


def inspect_controls(binding: str, limit: int = 80) -> dict:
    """Describe same-process child HWNDs. No captions, values or control messages."""
    if not _integer(limit, 1, 200):
        return _error("INVALID_ARGUMENT")
    return _with_binding(binding, lambda window: _children(window, limit))


def _children(window, limit):
    controls = []
    truncated = False
    checked = 0

    def visit(child, _):
        nonlocal truncated, checked
        checked += 1
        if len(controls) >= limit or checked > 2000:
            truncated = True
            return False
        try:
            if proc.GetWindowThreadProcessId(child)[1] != window.pid:
                return True
            parent = gui.GetParent(child)
            if not parent or proc.GetWindowThreadProcessId(parent)[1] != window.pid:
                return True
            left, top, right, bottom = gui.GetWindowRect(child)
            row = {
                "hwnd": child, "parent_hwnd": parent, "class_name": gui.GetClassName(child),
                "control_id": gui.GetDlgCtrlID(child),
                "visible": bool(gui.IsWindowVisible(child)),
                "enabled": bool(gui.IsWindowEnabled(child)),
                "x": left - origin[0], "y": top - origin[1],
                "width": right - left, "height": bottom - top,
            }
            if (gui.IsChild(window.hwnd, child) and gui.GetParent(child) == parent
                    and proc.GetWindowThreadProcessId(child)[1] == window.pid):
                controls.append(row)
        except _win_errors:
            pass  # Individual controls can disappear while the app repaints.
        return True

    try:
        if gui.IsIconic(window.hwnd):
            return _error("WINDOW_MINIMIZED")
        origin = gui.ClientToScreen(window.hwnd, (0, 0))
        try:
            gui.EnumChildWindows(window.hwnd, visit, None)
        except _win_errors:
            if not truncated:  # Early termination may be reported as a Win32 error.
                raise
        if gui.ClientToScreen(window.hwnd, (0, 0)) != origin or gui.IsIconic(window.hwnd):
            return _error("WINDOW_MOVED_OR_RESIZED")
    except _win_errors:
        return _error("INSPECTION_FAILED")
    return {
        "ok": True, "controls": controls, "truncated": truncated,
        "coordinates": "root_client", "method": "EnumChildWindows",
    }


def snapshot(binding: str, max_width: int = 1280, timeout_ms: int = 3000,
             backend: str = "printwindow") -> dict:
    """Ask only the bound window to paint. Never substitute a desktop crop."""
    if (not _integer(max_width, 64, 2048) or not _integer(timeout_ms, 250, 10000)
            or backend not in ("printwindow", "wgc")):
        return _error("INVALID_ARGUMENT")

    def capture(window):
        if window.class_name in _EXCLUDED:
            return _error("CAPTURE_PROTECTED")
        if __package__:
            from .text import _SENSITIVE
            if window.executable.casefold() in _SENSITIVE:
                return _error("CAPTURE_PROTECTED")
        if not _CAPTURES.acquire(blocking=False):
            return _error("CAPTURE_BUSY")
        try:
            if backend == "wgc":
                from .wgc import capture_window, WgcError
                try:
                    image = capture_window(window.hwnd, window.pid, timeout_ms / 1000)
                except WgcError as exc:
                    return _error(exc.code)
                return _encode_frame(image, max_width, "Windows.Graphics.Capture")
            return _run_worker("capture", [asdict(window), max_width], timeout_ms / 1000)
        finally:
            _CAPTURES.release()

    return _with_binding(binding, capture)


def _capture(window, max_width):
    # This worker owns its thread, DPI context and GDI resources. PrintWindow
    # can hang, so a thread timeout alone could leak an unbounded number of DCs.
    from PIL import Image

    if hasattr(_user, "SetThreadDpiAwarenessContext"):
        _user.SetThreadDpiAwarenessContext(ct.c_void_p(-4))
    hwnd = window.hwnd
    if _identity(hwnd) != window:
        return _error("TARGET_CHANGED")
    initial_foreground = gui.GetForegroundWindow()
    if gui.IsIconic(hwnd):
        return _error("WINDOW_MINIMIZED")
    affinity = wt.DWORD()
    if not _user.GetWindowDisplayAffinity(hwnd, ct.byref(affinity)):
        return _error("CAPTURE_PROTECTION_UNKNOWN")
    if affinity.value:
        return _error("CAPTURE_PROTECTED")
    left, top, right, bottom = gui.GetWindowRect(hwnd)
    width, height = right - left, bottom - top
    if min(width, height) <= 0 or max(width, height) > 16384 or width * height > 16777216:
        return _error("WINDOW_SIZE_UNSUPPORTED")
    _user.PrintWindow.argtypes = [wt.HWND, wt.HDC, wt.UINT]
    # Always use an empty memory DC, never the desktop DC. A top-down 32-bit
    # DIB also avoids depending on the user's screen pixel format.
    gdi = ct.WinDLL("gdi32")
    gdi.CreateDIBSection.argtypes = [
        wt.HDC, ct.c_void_p, wt.UINT, ct.POINTER(ct.c_void_p), wt.HANDLE, wt.DWORD
    ]
    gdi.CreateDIBSection.restype = wt.HANDLE
    header = ct.create_string_buffer(struct.pack(
        "<IiiHHIIiiII", 40, width, -height, 1, 32, 0, 0, 0, 0, 0, 0
    ))
    pixels = ct.c_void_p()
    mem = gui.CreateCompatibleDC(0)
    bitmap = previous = None
    try:
        bitmap = gdi.CreateDIBSection(mem, header, 0, ct.byref(pixels), None, 0)
        if not bitmap or not pixels:
            return _error("CAPTURE_UNAVAILABLE")
        previous = gui.SelectObject(mem, bitmap)
        ct.memset(pixels, 0, width * height * 4)
        if _identity(hwnd) != window or not _user.PrintWindow(hwnd, mem, 0):
            return _error("CAPTURE_UNAVAILABLE")
        if _identity(hwnd) != window or gui.IsIconic(hwnd):
            return _error("TARGET_CHANGED")
        if initial_foreground != hwnd and gui.GetForegroundWindow() == hwnd:
            return _error("TARGET_BECAME_FOREGROUND")
        if gui.GetWindowRect(hwnd) != (left, top, right, bottom):
            return _error("WINDOW_MOVED_OR_RESIZED")
        gdi.GdiFlush()
        image = Image.frombytes(
            "RGB", (width, height), ct.string_at(pixels, width * height * 4), "raw", "BGRX"
        )
    finally:
        if previous:
            gui.SelectObject(mem, previous)
        if bitmap:
            gui.DeleteObject(bitmap)
        gui.DeleteDC(mem)
    return _encode_frame(image, max_width, "PrintWindow")


def _encode_frame(image, max_width, method):
    from PIL import Image
    width, height = image.size
    if all(lo == hi for lo, hi in image.getextrema()):
        return _error("BLANK_FRAME")
    image.thumbnail((max_width, 2048), Image.Resampling.LANCZOS)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", compress_level=4)
    if buffer.tell() > 4 * 1024 * 1024:
        return _error("FRAME_TOO_LARGE_REDUCE_WIDTH")
    return {
        "ok": True, "method": method, "width": image.width, "height": image.height,
        "source_width": width, "source_height": height,
        "png_base64": base64.b64encode(buffer.getvalue()).decode("ascii"),
    }


def self_test(rounds: int = 10) -> dict:
    """Run the fixed, off-screen probe. No external target or text is accepted."""
    if not _integer(rounds, 1, 50):
        return _error("INVALID_ARGUMENT")
    if sys.platform != "win32":
        return _error("WINDOWS_REQUIRED")
    return _run_worker("probe", rounds, 20)


def _fixture():
    """Minimal Win32 test app. This process owns the only writable controls."""
    def wnd_proc(hwnd, msg, wparam, lparam):
        if msg == con.WM_COMMAND and wparam == 102 and lparam == gui.GetDlgItem(hwnd, 102):
            text = gui.GetWindowText(gui.GetDlgItem(hwnd, 101))
            gui.SetWindowText(hwnd, "done-" + text)
            return 0
        if msg == con.WM_MOUSEACTIVATE:
            return con.MA_NOACTIVATE
        if msg == con.WM_TIMER:
            gui.DestroyWindow(hwnd)
            return 0
        if msg == con.WM_DESTROY:
            gui.PostQuitMessage(0)
            return 0
        return gui.DefWindowProc(hwnd, msg, wparam, lparam)

    instance = api.GetModuleHandle(None)
    cls = gui.WNDCLASS()
    cls.hInstance = instance
    cls.lpszClassName = f"BCU.DesktopProbe.{os.getpid()}"
    cls.lpfnWndProc = wnd_proc
    cls.hbrBackground = con.COLOR_WINDOW + 1
    gui.RegisterClass(cls)
    x, y = api.GetSystemMetrics(con.SM_XVIRTUALSCREEN) - 1000, api.GetSystemMetrics(con.SM_YVIRTUALSCREEN)
    hwnd = gui.CreateWindowEx(
        con.WS_EX_NOACTIVATE | con.WS_EX_TOOLWINDOW, cls.lpszClassName, "BCU fixture",
        con.WS_CAPTION | con.WS_POPUP, x, y, 360, 180, 0, 0, instance, None,
    )
    for control_id, kind, label, top in [(101, "Edit", "", 10), (102, "Button", "Apply", 60)]:
        gui.CreateWindowEx(
            0, kind, label, con.WS_CHILD | con.WS_VISIBLE | con.WS_BORDER,
            12, top, 230, 36, hwnd, control_id, instance, None,
        )
    _user.SetTimer.argtypes = [wt.HWND, ct.c_size_t, wt.UINT, ct.c_void_p]
    if not _user.SetTimer(hwnd, 1, 22000, None):  # Exit even if the controller crashes.
        return
    gui.ShowWindow(hwnd, con.SW_SHOWNOACTIVATE)

    def exit_when_owner_closes_pipe():
        try:
            os.read(sys.stdin.fileno(), 1)
        finally:
            gui.PostMessage(hwnd, con.WM_CLOSE, 0, 0)

    threading.Thread(target=exit_when_owner_closes_pipe, daemon=True).start()
    # A Windows venv launcher need not have the PID of the actual Python child.
    sys.stdout.buffer.write(struct.pack("<IQ", os.getpid(), hwnd))
    sys.stdout.buffer.flush()
    gui.PumpMessages()


def _probe(rounds):
    """Exercise the real cross-process path, with no user-chosen HWND or message."""
    import msvcrt
    import win32pipe

    initial = gui.GetForegroundWindow()
    if not initial:
        return _error("NO_ACTIVE_DESKTOP")
    external_changes = 0
    stage = "open"
    fixture_activated = False
    callback_type = ct.WINFUNCTYPE(
        None, wt.HANDLE, wt.DWORD, wt.HWND, wt.LONG, wt.LONG, wt.DWORD, wt.DWORD
    )

    @callback_type
    def on_change(_hook, _event, hwnd, *_):
        nonlocal external_changes, fixture_activated
        if hwnd != initial:
            external_changes += 1
            if fixture_pid and hwnd:
                try:
                    fixture_activated |= proc.GetWindowThreadProcessId(hwnd)[1] == fixture_pid
                except _win_errors:
                    pass  # The event may outlive its window.

    _user.SetWinEventHook.argtypes = [
        wt.DWORD, wt.DWORD, wt.HMODULE, callback_type, wt.DWORD, wt.DWORD, wt.DWORD
    ]
    _user.SetWinEventHook.restype = wt.HANDLE
    _user.UnhookWinEvent.argtypes = [wt.HANDLE]
    hook = _user.SetWinEventHook(3, 3, None, on_change, 0, 0, 0)  # EVENT_SYSTEM_FOREGROUND
    if not hook:
        return _error("FOREGROUND_MONITOR_UNAVAILABLE")

    def unchanged():
        gui.PumpWaitingMessages()
        return not external_changes and gui.GetForegroundWindow() == initial

    def changed():
        return {**_error("FOREGROUND_CHANGED"), "stage": stage, "fixture_activated": fixture_activated}

    target = fixture_pid = None
    try:
        target = subprocess.Popen(
            [sys.executable, "-I", str(Path(__file__).resolve()), "fixture"],
            creationflags=subprocess.CREATE_NO_WINDOW, stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        )
        pipe = msvcrt.get_osfhandle(target.stdout.fileno())
        for _ in range(150):
            if not unchanged():
                return changed()
            if target.poll() is not None:
                return _error("FIXTURE_EXITED")
            try:
                if win32pipe.PeekNamedPipe(pipe, 0)[1] >= 12:
                    fixture_pid, hwnd = struct.unpack("<IQ", target.stdout.read(12))
                    break
            except _win_errors:
                return _error("FIXTURE_PIPE_CLOSED")
            time.sleep(0.02)
        else:
            return _error("FIXTURE_START_TIMEOUT")
        if gui.GetClassName(hwnd) != f"BCU.DesktopProbe.{fixture_pid}":
            return _error("FIXTURE_MISMATCH")
        binding = bind_window(hwnd, fixture_pid)
        if not binding["ok"]:
            return binding
        stage = "inspect_controls"
        inspection = inspect_controls(binding["binding"])
        if not inspection["ok"]:
            return inspection
        controls = {c["control_id"]: c["class_name"] for c in inspection["controls"]}
        partial = inspect_controls(binding["binding"], limit=1)
        if controls != {101: "Edit", 102: "Button"} or not partial.get("truncated"):
            return _error("FIXTURE_INSPECTION_FAILED")
        if not unchanged():
            return changed()
        stage = "initial_capture"
        first = snapshot(binding["binding"], max_width=320)
        if not first["ok"]:
            return first

        _user.SendMessageTimeoutW.argtypes = [
            wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM, wt.UINT, wt.UINT, ct.POINTER(ct.c_size_t)
        ]
        _user.SendMessageTimeoutW.restype = wt.LPARAM
        for step in range(1, rounds + 1):
            text = f"probe-{step}"
            data = ct.create_unicode_buffer(text)
            for control_id, kind in [(101, "Edit"), (102, "Button")]:
                if not unchanged():
                    return changed()
                stage = kind
                if target.poll() is not None or proc.GetWindowThreadProcessId(hwnd)[1] != fixture_pid:
                    return _error("FIXTURE_EXITED")
                child = gui.GetDlgItem(hwnd, control_id)
                if (proc.GetWindowThreadProcessId(child)[1] != fixture_pid
                        or gui.GetParent(child) != hwnd or gui.GetClassName(child) != kind):
                    return _error("FIXTURE_MISMATCH")
                if kind == "Edit":
                    command = (child, con.WM_SETTEXT, 0, ct.addressof(data))
                else:
                    # BM_CLICK on a standard Win32 button can activate its parent!
                    # Trigger the fixture's BN_CLICKED handler, never a mouse event.
                    command = (hwnd, con.WM_COMMAND, control_id | (con.BN_CLICKED << 16), child)
                result = ct.c_size_t()
                # SMTO_BLOCK | SMTO_ABORTIFHUNG | SMTO_ERRORONEXIT
                if not _user.SendMessageTimeoutW(
                    *command, 0x23, 500, ct.byref(result)
                ):
                    return _error("FIXTURE_MESSAGE_FAILED")
            if gui.GetWindowText(hwnd) != "done-" + text:
                return _error("FIXTURE_READBACK_FAILED")
        if not unchanged():
            return changed()
        stage = "final_capture"
        last = snapshot(binding["binding"], max_width=320)
        if not last["ok"]:
            return last
        if first["png_base64"] == last["png_base64"]:
            return _error("FIXTURE_IMAGE_UNCHANGED")
        target.stdin.close()
        target.wait(timeout=2)
        time.sleep(0.05)
        if not unchanged():
            return changed()
        return {
            "ok": True, "fixture": "Win32", "verified_rounds": rounds,
            "foreground_changes_seen": external_changes,
            "capture": first["method"], "image_changed": True, "button": "WM_COMMAND/BN_CLICKED",
            "control_classes": sorted(controls.values()),
            "capture_size": [first["width"], first["height"]],
        }
    finally:
        _user.UnhookWinEvent(hook)
        if target:
            target.stdin.close()
            target.stdout.close()
            try:
                target.wait(timeout=2)
            except subprocess.TimeoutExpired:
                target.kill()
                target.wait(timeout=2)


if __name__ == "__main__":
    mode = sys.argv[-1]
    if mode == "fixture":
        _fixture()
    else:
        payload = json.load(sys.stdin.buffer)
        if mode == "capture":
            result = _capture(_Window(**payload[0]), payload[1])
        elif mode == "probe" and _integer(payload, 1, 50):
            result = _probe(payload)
        else:
            result = _error("INVALID_ARGUMENT")
        print(json.dumps(result))
