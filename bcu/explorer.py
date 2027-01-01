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

if __package__:
    from . import scroll as _scroll
else:
    # The isolated COM worker has no project directory on sys.path.
    import importlib.util
    _spec = importlib.util.spec_from_file_location("_bcu_scroll", Path(__file__).with_name("scroll.py"))
    _scroll = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_scroll)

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


def _valid_window(hwnd, pid):
    return (type(hwnd) is int and 0 < hwnd <= sys.maxsize
            and type(pid) is int and 0 < pid <= 0xFFFFFFFF)


def _folder_filter(value):
    """Purely lexical comparison. Never stat, enumerate or navigate to this path."""
    if not isinstance(value, str) or len(value) > 32767:
        return False
    if not value:
        return True
    path = PureWindowsPath(value)
    return (path.is_absolute() and len(path.drive) == 2
            and path.drive[0] in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
            and all(_leaf(part) for part in path.parts[1:]))


def explorer_tabs(hwnd: int, pid: int, *, folder: str = "") -> dict:
    """List anonymous, cross-checked tab identifiers. Optionally match a known local path."""
    if not _valid_window(hwnd, pid):
        return _deny("INVALID_ARGUMENT")
    if not _folder_filter(folder):
        return _deny("EXPECTED_LOCAL_ABSOLUTE_FOLDER")
    if sys.platform != "win32":
        return _deny("WINDOWS_REQUIRED")
    if not _lock.acquire(blocking=False):
        return _deny("EXPLORER_BUSY")
    try:
        return _worker(dict(hwnd=hwnd, pid=pid, action="tabs", folder=folder, apply=False))
    finally:
        _lock.release()


def explorer_action(hwnd: int, pid: int, action: str = "status", *, item: str = "",
                    tab_id: int = 0, apply: bool = False, expected_state: str = "") -> dict:
    """Inspect, preview or consume a one-use refresh/select plan for a background folder."""
    if (not _valid_window(hwnd, pid) or type(apply) is not bool
            or type(tab_id) is not int or not 0 <= tab_id <= sys.maxsize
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
        intent = (hwnd, pid, tab_id, action, item)
        digest = ""
        if apply:
            plan = _plans.pop(expected_state, None)
            if not plan or plan[0] != intent:
                return _deny("INVALID_OR_EXPIRED_STATE")
            digest = plan[1]
        elif action != "status" and len(_plans) >= 32:
            return _deny("TOO_MANY_PENDING_PLANS")
        args = dict(hwnd=hwnd, pid=pid, action=action, item=item, tab_id=tab_id,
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


class _FixtureObserver:
    """Legacy strict observer for independent test desktops with no bound window."""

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


_MIN_START, _MIN_END, _SHOW = 0x16, 0x17, 0x8002
_EXPLORER_CLASSES = _scroll._SHELL | {"CabinetWClass", "ExploreWClass", "ShellTabWindowClass"}


class _ShellDesktop(_scroll._Desktop):
    hook_ranges = _scroll._Desktop.hook_ranges + ((_MIN_START, _MIN_END), (_SHOW, _SHOW))

    def top_level(self, hwnd):
        if not self._visible(hwnd) or self._ancestor(hwnd, 2) != hwnd:
            return None
        return self._root_identity(hwnd)

    def hidden_active_root(self, hwnd):
        # Some hosts keep an invisible foreground HWND between windows.
        # Recognize that one exact, independently owned baseline for status
        # reads only. Never add a hidden window to the normal switch set.
        if (self._visible(hwnd) or self._ancestor(hwnd, 2) != hwnd or
                self.foreground() != hwnd or self._focus_state(0)[0] != hwnd):
            return None
        return self._root_identity(hwnd)

    def _root_identity(self, hwnd):
        buf = ct.create_unicode_buffer(256)
        if not self._class(hwnd, buf, len(buf)):
            raise _scroll._Stop("EVENT_OWNER_UNAVAILABLE")
        owner = self._ancestor(hwnd, 3)  # GA_ROOTOWNER
        if not owner:
            raise _scroll._Stop("EVENT_OWNER_UNAVAILABLE")
        return self.owner(hwnd), self.owner(owner), buf.value

    def initial_windows(self):
        # The transient inventory contains no titles, paths, text or file names.
        known = {}

        def visit(hwnd, _):
            try:
                state = self.top_level(hwnd)
                if state is not None:
                    known[hwnd] = state
            except _scroll._Stop:
                pass  # Never consider an inaccessible or vanished window pre-existing.
            return True

        gui.EnumWindows(visit, None)
        return known

    def is_app(self, hwnd):
        # Ignore non-activating tooltips and child redraws. If such a window
        # actually becomes foreground, the foreground hook still classifies it.
        return (self._visible(hwnd) and self._ancestor(hwnd, 2) == hwnd
                and not self._style(hwnd, -20) & (0x08000000 | 0x80))


class _ShellMonitor(_scroll._FocusMonitor):
    """Only allow switches between already-visible, unrelated non-Shell windows."""

    def _begin(self):
        self.stats.update(minimize_events=0, shown_window_events=0, hidden_foreground=False)
        self.minimized = bool(self.d._minimized(self.child))
        self.known = self.d.initial_windows()
        super()._begin()
        self.hidden = None
        if self.start not in self.known and hasattr(self.d, "hidden_active_root"):
            self.hidden = self.d.hidden_active_root(self.start)
            self.stats["hidden_foreground"] = self.hidden is not None
        self._independent(self.start)

    def _independent(self, hwnd):
        if self.hidden is not None:
            if hwnd != self.start or self.d.hidden_active_root(hwnd) != self.hidden:
                raise _scroll._Stop("FOREGROUND_CHANGED")
            state = self.hidden
        else:
            state = self.d.top_level(hwnd)
        if not state:
            raise _scroll._Stop("EVENT_OWNER_UNAVAILABLE")
        (_, pid), (_, owner), kind = state
        if self.pid in (pid, owner) or kind in _EXPLORER_CLASSES:
            raise _scroll._Stop("SHELL_WINDOW_ACTIVATED")
        if self.hidden is None and self.known.get(hwnd) != state:
            raise _scroll._Stop("NEW_OR_REPLACED_WINDOW")

    def notify(self, event, hwnd, object_id, child_id, thread):
        try:
            if event in (_MIN_START, _MIN_END):
                if hwnd == self.child:
                    self.stats["minimize_events"] += 1
                    self._block("MINIMIZED_STATE_CHANGED")
                elif not hwnd:
                    self._block("EVENT_OWNER_UNAVAILABLE")
                return
            if event == _SHOW:
                if self.d.write_attempted and object_id == 0 and child_id == 0:
                    if not hwnd:
                        raise _scroll._Stop("EVENT_OWNER_UNAVAILABLE")
                    if self.d.is_app(hwnd):
                        self.stats["shown_window_events"] += 1
                        if hwnd != self.child:
                            self._independent(hwnd)
                return
            super().notify(event, hwnd, object_id, child_id, thread)
            if event == _scroll._FOREGROUND and hwnd:
                self._independent(hwnd)
        except _scroll._Stop as exc:
            self._block(str(exc))
        except Exception:
            self._block("EVENT_OWNER_UNAVAILABLE")

    def sample(self):
        super().sample()
        self._independent(self._last_fg)
        if bool(self.d._minimized(self.child)) != self.minimized:
            raise _scroll._Stop("MINIMIZED_STATE_CHANGED")


class _Guard(_FixtureObserver):
    """Monitor a real bound target, or a passive observer for a private test desktop."""

    def __init__(self, hwnd, pid=None):
        self.hwnd = hwnd
        self.attempted = False
        if not hwnd:
            super().__init__(hwnd)
            return
        self.d = _ShellDesktop()
        try:
            actual = self.d.owner(hwnd)[1]
            if actual != pid:
                raise _Refused("EXPLORER_TARGET_MISMATCH")
            self.monitor = _ShellMonitor(self.d, pid, hwnd)
            self.d.concurrency = self.monitor.stats
            self.context = self.monitor.running()
            self.context.__enter__()
        except _scroll._Stop as exc:
            raise _Refused(str(exc)) from None

    def check(self):
        if not self.hwnd:
            return super().check()
        gui.PumpWaitingMessages()
        try:
            self.monitor.check()
        except _scroll._Stop as exc:
            raise _Refused(str(exc)) from None

    def require_visible_foreground(self):
        if self.hwnd and self.monitor.stats["hidden_foreground"]:
            raise _Refused("HIDDEN_FOREGROUND_READ_ONLY")

    def before_write(self):
        self.check()
        self.require_visible_foreground()
        self.attempted = self.d.write_attempted = True

    def report(self):
        return {"foreground_changes_seen": self.d.foreground_changes,
                "focus_changes_seen": self.d.focus_changes, **_scroll._event_report(self.d)}

    def close(self):
        if not self.hwnd:
            return super().close()
        try:
            self.context.__exit__(None, None, None)
        except _scroll._Stop as exc:
            raise _Refused(str(exc)) from None


@dataclass(frozen=True)
class _Host:
    hwnd: int
    pid: int
    started: str
    minimized: bool
    pairs: tuple[tuple[int, int], ...]

    def target(self, tab_id):
        if not tab_id:
            if len(self.pairs) != 1:
                raise _Refused("AMBIGUOUS_OR_UNSUPPORTED_TABS")
            tab_id = self.pairs[0][0]
        view = dict(self.pairs).get(tab_id)
        if not view:
            raise _Refused("TAB_NOT_FOUND")
        # Bind the whole topology as well as this tab. Opening or replacing any
        # view invalidates a pending plan, while reordering tabs does not.
        return (self.hwnd, self.pid, self.started, tab_id, view, self.minimized, self.pairs)


def _pair_children(hwnd, tabs, views, is_child):
    # Some classic Shell windows expose a single direct view without a tab host.
    if not tabs and len(views) == 1:
        tabs = [hwnd]
    if not (0 < len(tabs) == len(views) <= 64):
        raise _Refused("AMBIGUOUS_OR_UNSUPPORTED_TABS")
    pairs = []
    for tab in tabs:
        owned = [view for view in views if is_child(tab, view)]
        if len(owned) != 1:
            raise _Refused("AMBIGUOUS_OR_UNSUPPORTED_TABS")
        pairs.append((tab, owned[0]))
    if len(dict(pairs)) != len(tabs) or len({view for _, view in pairs}) != len(views):
        raise _Refused("AMBIGUOUS_OR_UNSUPPORTED_TABS")
    return tuple(sorted(pairs))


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
    if any(win32process.GetWindowThreadProcessId(w)[1] != pid for w in tabs + views):
        raise _Refused("AMBIGUOUS_OR_UNSUPPORTED_TABS")
    return _Host(hwnd, pid, start, bool(gui.IsIconic(hwnd)),
                 _pair_children(hwnd, tabs, views, gui.IsChild))


def _browser_view(entry):
    provider = entry._oleobj_.QueryInterface(pythoncom.IID_IServiceProvider)
    browser = provider.QueryService(shell.SID_STopLevelBrowser, shell.IID_IShellBrowser)
    view = browser.QueryActiveShellView()
    return browser.GetWindow(), view.GetWindow(), view


def _views(app, host):
    """Cross-check COM tab/view pairs with native ancestry, never window visibility."""
    windows = app.Windows()
    count = windows.Count
    if not 0 < count <= 256:
        raise _Refused("SHELL_WINDOW_COUNT_UNSUPPORTED")
    expected = dict(host.pairs)
    matches = {}
    for index in range(count):
        entry = windows.Item(index)
        if entry is None:
            continue
        parent = int(entry.HWND) & 0xFFFFFFFF
        if parent != host.hwnd and parent not in expected:
            continue
        tab_id, view_id, view = _browser_view(entry)
        if (parent not in (host.hwnd, tab_id) or expected.get(tab_id) != view_id
                or tab_id in matches):
            raise _Refused("VIEW_HANDLE_MISMATCH")
        matches[tab_id] = view
    if matches.keys() != expected.keys() or windows.Count != count:
        raise _Refused("AMBIGUOUS_OR_UNAVAILABLE_VIEW")
    return matches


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
                    tab_id=self.identity[3], item_count=self.count, selected_count=self.selected)


def _from_view(native, view, item="", folder=""):
    # Get the automation document from this exact view. A browser-level
    # Document property may describe a different tab after navigation.
    if view.GetWindow() != native[4]:
        raise _Refused("VIEW_HANDLE_MISMATCH")
    document = Dispatch(view.GetItemObject(shellcon.SVGIO_BACKGROUND, pythoncom.IID_IDispatch))
    state = _view_state(native, view, document, item, folder)
    if view.GetWindow() != native[4]:
        raise _Refused("VIEW_CHANGED")
    return state


def _read(app, hwnd, pid, item, tab_id=0):
    host = _native(hwnd, pid)
    native = host.target(tab_id)
    view = _views(app, host)[native[3]]
    state = _from_view(native, view, item)
    if _native(hwnd, pid) != host:
        raise _Refused("VIEW_CHANGED")
    return state


def _catalog(app, host, folder):
    views = _views(app, host)
    tabs = []
    for tab_id, _ in host.pairs:
        try:
            state = _from_view(host.target(tab_id), views[tab_id], folder=folder)
        except _Refused as exc:
            if str(exc) not in ("LOCAL_FOLDER_REQUIRED", "LOCAL_FIXED_DRIVE_REQUIRED"):
                raise
            if not folder:
                tabs.append({"tab_id": tab_id, "supported": False, "error": str(exc)})
            continue
        if state is not None:
            tabs.append({"tab_id": tab_id, "supported": True, "item_count": state.count,
                         "selected_count": state.selected})
    if _native(host.hwnd, host.pid) != host:
        raise _Refused("VIEW_CHANGED")
    return {"ok": True, "hwnd": host.hwnd, "pid": host.pid, "minimized": host.minimized,
            "tab_count": len(host.pairs), "matched_count": len(tabs), "tabs": tabs}


def _view_state(native, view, document, item, folder_filter=""):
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
    if folder_filter and path != PureWindowsPath(folder_filter):
        return None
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
        if isinstance(guard, _Guard):
            guard.require_visible_foreground()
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
        # Private test hosts supply only check(). Real guards also start watching
        # for newly shown application windows before the one permitted COM call.
        getattr(guard, "before_write", guard.check)()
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
        guard = _Guard(hwnd, pid)
        try:
            host = _native(hwnd, pid)
            if args["action"] != "tabs":
                host.target(args["tab_id"])
            # CLSID_Shell in-process only. Never request a new Explorer window.
            app = Dispatch(pythoncom.CoCreateInstance(
                "{13709620-C279-11CE-A49E-444553540000}", None,
                pythoncom.CLSCTX_INPROC_SERVER, pythoncom.IID_IDispatch,
            ))
            if args["action"] == "tabs":
                result = _catalog(app, host, args["folder"])
            else:
                result = _execute(args, lambda: _read(
                    app, hwnd, pid, args["item"], args["tab_id"]
                ), guard)
            guard.check()
        finally:
            guard.close()
        return {**result, **guard.report()}
    except _Refused as exc:
        if guard is not None:
            return _deny(str(exc), outcome="unknown" if guard.attempted else "not_applied",
                         **guard.report())
        return _deny(str(exc), outcome="not_applied")
    except Exception:
        return _deny("EXPLORER_UNAVAILABLE", outcome="unknown" if args.get("apply") else "not_applied")


if __name__ == "__main__" and len(sys.argv) == 3 and sys.argv[1] == "--worker":
    print(json.dumps(_main(json.load(sys.stdin.buffer))))
