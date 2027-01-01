"""Use Explorer's existing Shell view only. Never launch a window or issue input."""

from __future__ import annotations

import ctypes as ct
from ctypes import wintypes as wt
from dataclasses import dataclass
import hashlib
import json
import ntpath
import os
from pathlib import Path, PureWindowsPath
import secrets
import subprocess
import sys
import sysconfig
import threading
import time

if sys.platform == "win32":
    if __name__ == "__main__" and len(sys.argv) == 3 and sys.argv[1] == "--worker":
        import site
        site.addsitedir(sys.argv[2])  # The host's configured Python environment.
    import pythoncom
    import win32api
    import win32con
    import win32gui as gui
    import win32process
    from win32com.client.dynamic import Dispatch
    from win32com.shell import shell, shellcon


class _Refused(Exception):
    pass


def _deny(reason, **details):
    return {"ok": False, "error": reason, **details}


def _leaf(value):
    return (isinstance(value, str) and 0 < len(value) <= 255
            and not value.endswith((" ", "."))
            and not value.startswith("::")
            and not any(ch in '<>:"/\\|?*' or ord(ch) < 32 for ch in value)
            and not (ntpath.isreserved(value) if hasattr(ntpath, "isreserved")
                     else PureWindowsPath(value).is_reserved()))


_plans = {}
_lock = threading.Lock()
_key = secrets.token_hex(32)


def explorer_action(hwnd: int, pid: int, action: str = "status", *, item: str = "",
                    apply: bool = False, expected_state: str = "") -> dict:
    """Inspect, preview or consume a one-use refresh/select plan for a background folder."""
    if (type(hwnd) is not int or not 0 < hwnd <= sys.maxsize or type(pid) is not int
            or not 0 < pid <= 0xFFFFFFFF or type(apply) is not bool
            or action not in ("status", "refresh", "select")
            or not isinstance(expected_state, str) or (not apply and expected_state)
            or (action == "status" and apply)):
        return _deny("INVALID_ARGUMENT")
    if (action == "select" and not _leaf(item)) or (action != "select" and item != ""):
        return _deny("EXACT_LEAF_NAME_REQUIRED")
    if sys.platform != "win32":
        return _deny("WINDOWS_REQUIRED")
    if not _lock.acquire(blocking=False):
        return _deny("EXPLORER_BUSY")
    try:
        now = time.monotonic()
        for token, (_, _, deadline) in list(_plans.items()):
            if now >= deadline:
                del _plans[token]
        intent = (hwnd, pid, action, item)
        digest = ""
        if apply:
            plan = _plans.pop(expected_state, None)
            if not plan or plan[0] != intent:
                return _deny("INVALID_OR_EXPIRED_STATE")
            digest = plan[1]
        elif action != "status" and len(_plans) >= 32:
            return _deny("TOO_MANY_PENDING_PLANS")
        args = dict(hwnd=hwnd, pid=pid, action=action, item=item,
                    apply=apply, digest=digest, key=_key)
        result = _worker(args)
        fingerprint = result.pop("_digest", "")
        if result["ok"] and not apply and action != "status":
            if not fingerprint:
                return _deny("MISSING_STATE")
            token = secrets.token_urlsafe(24)
            _plans[token] = (intent, fingerprint, time.monotonic() + 60)
            result.update(state_token=token, expires_in=60)
        return result
    finally:
        _lock.release()


def _worker(args):
    # Avoid the venv redirector. Kill only the COM worker, never Explorer.
    unknown = {"outcome": "unknown"} if args["apply"] else {}
    try:
        child = subprocess.Popen(
            [sys._base_executable, "-I", "-S", str(Path(__file__).resolve()), "--worker",
             sysconfig.get_path("purelib")],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        packet = json.dumps({**args, "worker_pid": child.pid}).encode("ascii")
        try:
            output, _ = child.communicate(packet, timeout=8)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait(timeout=2)
            return _deny("EXPLORER_TIMEOUT", **unknown)
        if not child.returncode:
            data = json.loads(output)
            if isinstance(data, dict) and type(data.get("ok")) is bool:
                return data
    except subprocess.TimeoutExpired:
        return _deny("EXPLORER_TIMEOUT", **unknown)
    except (OSError, ValueError):
        pass
    return _deny("EXPLORER_HELPER_FAILED", **unknown)


class _Guard:
    """Observe the foreground and fail on changes. Never try to restore focus."""

    def __init__(self, hwnd):
        self.initial = gui.GetForegroundWindow()
        self.changes = 0
        self.hwnd = hwnd
        self.minimize_event = False
        if not self.initial or self.initial == hwnd:
            raise _Refused("BACKGROUND_WINDOW_REQUIRED")
        self.user = ct.WinDLL("user32")
        callback_type = ct.WINFUNCTYPE(None, wt.HANDLE, wt.DWORD, wt.HWND, wt.LONG,
                                     wt.LONG, wt.DWORD, wt.DWORD)
        self.callback = callback_type(self._event)
        self.user.SetWinEventHook.argtypes = [
            wt.DWORD, wt.DWORD, wt.HMODULE, callback_type, wt.DWORD, wt.DWORD, wt.DWORD
        ]
        self.user.SetWinEventHook.restype = wt.HANDLE
        self.user.UnhookWinEvent.argtypes = [wt.HANDLE]
        self.hook = self.user.SetWinEventHook(3, 3, None, self.callback, 0, 0, 0)
        if not self.hook:
            raise _Refused("FOREGROUND_MONITOR_UNAVAILABLE")
        self.min_hook = self.user.SetWinEventHook(0x16, 0x17, None, self.callback, 0, 0, 0)
        if not self.min_hook:
            self.user.UnhookWinEvent(self.hook)
            raise _Refused("MINIMIZE_MONITOR_UNAVAILABLE")

    def _event(self, _hook, _event, hwnd, *_args):
        if _event == 3 and hwnd != self.initial:
            self.changes += 1
        if _event in (0x16, 0x17) and hwnd == self.hwnd:
            self.minimize_event = True

    def check(self):
        gui.PumpWaitingMessages()
        if self.changes or gui.GetForegroundWindow() != self.initial:
            raise _Refused("FOREGROUND_CHANGED")
        if self.minimize_event:
            raise _Refused("MINIMIZED_STATE_CHANGED")

    def close(self):
        self.user.UnhookWinEvent(self.min_hook)
        self.user.UnhookWinEvent(self.hook)


def _native(hwnd, pid):
    if (gui.GetClassName(hwnd) != "CabinetWClass" or not gui.IsWindowVisible(hwnd)
            or gui.GetAncestor(hwnd, win32con.GA_ROOT) != hwnd or not gui.IsWindowEnabled(hwnd)
            or win32process.GetWindowThreadProcessId(hwnd)[1] != pid):
        raise _Refused("EXPLORER_TARGET_MISMATCH")
    process = win32api.OpenProcess(win32con.PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    try:
        kernel = ct.WinDLL("kernel32")
        buf = ct.create_unicode_buffer(32768)
        size = wt.DWORD(len(buf))
        kernel.QueryFullProcessImageNameW.argtypes = [
            wt.HANDLE, wt.DWORD, wt.LPWSTR, ct.POINTER(wt.DWORD)
        ]
        system_exe = Path(win32api.GetWindowsDirectory()) / "explorer.exe"
        if (not kernel.QueryFullProcessImageNameW(int(process), 0, buf, ct.byref(size))
                or Path(buf.value) != system_exe):
            raise _Refused("NOT_SYSTEM_EXPLORER")
        start = win32process.GetProcessTimes(process)["CreationTime"].isoformat()
    finally:
        process.Close()
    tabs, views = [], []

    def visit(child, _):
        name = gui.GetClassName(child)
        if name == "ShellTabWindowClass":
            tabs.append(child)
        elif name == "SHELLDLL_DefView":
            views.append(child)
        return True

    gui.EnumChildWindows(hwnd, visit, None)
    if (len(tabs) != 1 or len(views) != 1 or not gui.IsChild(tabs[0], views[0])
            or any(win32process.GetWindowThreadProcessId(w)[1] != pid for w in tabs + views)):
        raise _Refused("AMBIGUOUS_OR_UNSUPPORTED_TABS")
    return (hwnd, pid, start, tabs[0], views[0], bool(gui.IsIconic(hwnd)))


def _single_browser(app, hwnd):
    windows = app.Windows()
    count = windows.Count
    if not 0 < count <= 256:
        raise _Refused("SHELL_WINDOW_COUNT_UNSUPPORTED")
    matches = []
    for index in range(count):
        entry = windows.Item(index)
        if entry is not None and (int(entry.HWND) & 0xFFFFFFFF) == hwnd:
            matches.append(entry)
    if len(matches) != 1 or windows.Count != count:
        raise _Refused("AMBIGUOUS_OR_UNAVAILABLE_VIEW")
    return matches[0]


@dataclass
class _State:
    identity: tuple
    count: int
    selected: int
    view: object
    candidate: object = None
    same_item: bool = False

    def digest(self, key):
        value = [self.identity, self.count, self.selected, self.same_item]
        if self.candidate:
            value.append(shell.PIDLAsString(self.candidate).hex())
        return hashlib.blake2s(json.dumps(value).encode(), key=bytes.fromhex(key)).hexdigest()

    def public(self):
        return dict(hwnd=self.identity[0], pid=self.identity[1], minimized=self.identity[5],
                    item_count=self.count, selected_count=self.selected)


def _read(app, hwnd, pid, item):
    native = _native(hwnd, pid)
    browser = _single_browser(app, hwnd)
    provider = browser._oleobj_.QueryInterface(pythoncom.IID_IServiceProvider)
    shell_browser = provider.QueryService(shell.SID_STopLevelBrowser, shell.IID_IShellBrowser)
    view = shell_browser.QueryActiveShellView()
    if shell_browser.GetWindow() != native[3] or view.GetWindow() != native[4]:
        raise _Refused("VIEW_HANDLE_MISMATCH")
    state = _view_state(native, view, browser.Document, item)
    if _native(hwnd, pid) != native:
        raise _Refused("VIEW_CHANGED")
    return state


def _view_state(native, view, document, item):
    listing = view.QueryInterface(shell.IID_IFolderView)
    folder = document.Folder
    current = folder.Self
    if not current.IsFileSystem or not current.IsFolder:
        raise _Refused("LOCAL_FOLDER_REQUIRED")
    directory = shell.SHGetIDListFromObject(current._oleobj_)
    path = PureWindowsPath(shell.SHGetPathFromIDListW(directory))
    if (not path.is_absolute() or len(path.drive) != 2
            or ct.WinDLL("kernel32").GetDriveTypeW(path.anchor) != 3):
        raise _Refused("LOCAL_FIXED_DRIVE_REQUIRED")
    state = _State(
        (*native, shell.PIDLAsString(directory).hex()),
        listing.ItemCount(shellcon.SVGIO_ALLVIEW),
        listing.ItemCount(shellcon.SVGIO_SELECTION), view,
    )
    if item:
        if state.selected > 1:
            raise _Refused("EXISTING_SELECTION")
        candidate = folder.ParseName(item)
        if candidate is None or not candidate.IsFileSystem or candidate.IsLink:
            raise _Refused("EXACT_ITEM_NOT_AVAILABLE")
        absolute = shell.SHGetIDListFromObject(candidate._oleobj_)
        if (absolute[:-1] != directory or
                shell.SHGetPathFromIDListW(absolute) != str(path / item)):
            raise _Refused("EXACT_ITEM_NOT_AVAILABLE")
        state.candidate = absolute[-1:]
        if state.selected:
            selected = document.SelectedItems()
            if selected.Count != 1:
                raise _Refused("SELECTION_CHANGED")
            state.same_item = shell.SHGetIDListFromObject(selected.Item(0)._oleobj_) == absolute
    return state


def _check_action(state, action):
    if action == "refresh" and state.selected:
        raise _Refused("REFRESH_BLOCKED_BY_EXISTING_SELECTION")
    if action == "select":
        if not state.candidate:
            raise _Refused("EXACT_ITEM_NOT_AVAILABLE")
        if state.selected and not state.same_item:
            raise _Refused("EXISTING_SELECTION")


def _execute(args, observe, guard):
    action = args["action"]
    attempted = False
    try:
        state = observe()
        guard.check()
        info = state.public()
        if action == "status":
            return {"ok": True, "action": action, **info}
        _check_action(state, action)
        fingerprint = state.digest(args["key"])
        if not args["apply"]:
            return {"ok": True, "action": action, "preview": True, **info,
                    "_digest": fingerprint, "no_change": state.same_item}
        if not secrets.compare_digest(fingerprint, args["digest"]):
            raise _Refused("STALE_EXPLORER_STATE")
        current = observe()
        _check_action(current, action)
        if current.digest(args["key"]) != fingerprint:
            raise _Refused("STALE_EXPLORER_STATE")
        guard.check()
        if current.same_item:
            return {"ok": True, "action": action, "outcome": "already_selected", **info}
        attempted = True
        if action == "refresh":
            current.view.Refresh()
        elif action == "select":
            flags = shellcon.SVSI_SELECT | shellcon.SVSI_NOTAKEFOCUS
            current.view.SelectItem(current.candidate, flags)
        else:
            raise _Refused("INVALID_ARGUMENT")
        # The shell can return before repainting. Check twice without retrying.
        for delay in (0.2, 0.4):
            time.sleep(delay)
            guard.check()
            after = observe()
            guard.check()
            if after.identity != current.identity:
                raise _Refused("VIEW_CHANGED_AFTER_ACTION")
            if ((action == "refresh" and after.selected != 0)
                    or (action == "select" and (after.selected != 1 or not after.same_item))):
                raise _Refused("UNEXPECTED_SELECTION")
        return {"ok": True, "action": action, "outcome": "shell_call_and_readback_ok",
                "same_window_and_folder": True, **after.public()}
    except Exception as exc:
        reason = str(exc) if isinstance(exc, _Refused) else "EXPLORER_COM_UNAVAILABLE"
        return _deny(reason, outcome="unknown" if attempted else "not_applied")


def _main(args):
    if args.get("worker_pid") != os.getpid():
        return _deny("WORKER_PID_MISMATCH", outcome="not_applied")
    guard = None
    try:
        hwnd, pid = args["hwnd"], args["pid"]
        guard = _Guard(hwnd)
        _native(hwnd, pid)
        # CLSID_Shell in-process only. Never request a new Explorer window.
        app = Dispatch(pythoncom.CoCreateInstance(
            "{13709620-C279-11CE-A49E-444553540000}", None,
            pythoncom.CLSCTX_INPROC_SERVER, pythoncom.IID_IDispatch,
        ))
        result = _execute(args, lambda: _read(app, hwnd, pid, args["item"]), guard)
        return {**result, "foreground_changes_seen": guard.changes}
    except _Refused as exc:
        if guard is not None:
            gui.PumpWaitingMessages()
            return _deny(str(exc), outcome="not_applied", foreground_changes_seen=guard.changes)
        return _deny(str(exc), outcome="not_applied")
    except Exception:
        return _deny("EXPLORER_UNAVAILABLE", outcome="unknown" if args.get("apply") else "not_applied")
    finally:
        if guard:
            guard.close()


if __name__ == "__main__" and len(sys.argv) == 3 and sys.argv[1] == "--worker":
    print(json.dumps(_main(json.load(sys.stdin.buffer))))
