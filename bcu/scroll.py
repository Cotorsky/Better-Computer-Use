"""Bounded background scrolling for standard Win32 child controls.

The host resolves a live binding and keeps the preview guard server-side. The
worker never accepts arbitrary message IDs and never fetches control contents.
"""
from __future__ import annotations

from contextlib import contextmanager
import ctypes as ct
from ctypes import wintypes as wt
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time


_RICH_EDIT = {"RichEdit20W", "RICHEDIT50W"}
_EDIT_CLASSES = {"Edit", *_RICH_EDIT}
_USER_CLASSES = {"ListBox", *_EDIT_CLASSES}
_FORMS_CLASS = re.compile(r"WindowsForms10\.(EDIT|LISTBOX)\.app\.0\.[0-9a-f]{1,16}_r[0-9]{1,4}_ad[0-9]{1,4}")
_SHELL = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "#32769"}
_LOCK = threading.Lock()

# Documented Win32 control messages. The payloads here are scalars only.
_LB_COUNT, _LB_TOP, _LB_SET_TOP = 0x18B, 0x18E, 0x197
_EM_COUNT, _EM_TOP, _EM_SCROLL, _EM_PASSWORD = 0xBA, 0xCE, 0xB6, 0xD2
_FLAGS = 0x01 | 0x02 | 0x20  # SMTO_BLOCK | SMTO_ABORTIFHUNG | SMTO_ERRORONEXIT
_FOREGROUND, _FOCUS = 3, 0x8005
_P, _U, _I = ct.c_void_p, ct.c_uint32, ct.c_int32


class _Stop(Exception):
    pass


class _GuiInfo(ct.Structure):
    _fields_ = [("size", _U), ("flags", _U)] + [(k, _P) for k in
                ("active", "focus", "capture", "menu", "move_size", "caret")] + [
                    ("caret_rect", wt.RECT)]


class _ScrollInfo(ct.Structure):
    _fields_ = [
        ("size", _U), ("mask", _U), ("minimum", _I), ("maximum", _I),
        ("page", _U), ("position", _I), ("tracking", _I),
    ]


def _validate(hwnd, pid, child_hwnd, action, lines, apply, expected):
    for value, limit in ((hwnd, 0xffffffff), (pid, 0xffffffff), (child_hwnd, 0xffffffff)):
        if type(value) is not int or not 0 < value <= limit:
            raise _Stop("INVALID_ARGUMENT")
    if hwnd == child_hwnd or {hwnd, child_hwnd} & {0xffff, 0xffffffff}:
        raise _Stop("INVALID_ARGUMENT")
    if type(action) is not str or action not in ("up", "down"):
        raise _Stop("INVALID_ARGUMENT")
    if type(lines) is not int or not 1 <= lines <= 10 or type(apply) is not bool:
        raise _Stop("INVALID_ARGUMENT")
    if (apply and (type(expected) is not dict or not expected)) or (not apply and expected is not None):
        raise _Stop("SCROLL_PREVIEW_REQUIRED")


def _class_hint(name):
    """Classify only known framework wrappers. This is not the write-time check."""
    wrapped = _FORMS_CLASS.fullmatch(name)
    if not wrapped:
        return name
    return "Edit" if wrapped[1] == "EDIT" else "ListBox"


def _canonical_class(name, real):
    hint = _class_hint(name)
    if hint != name and real != hint:
        raise _Stop("UNVERIFIED_FORMS_CLASS")
    return hint


def _validate_class(name, real, style, *, multiline=True):
    if name not in _USER_CLASSES or real != name:
        raise _Stop("UNSUPPORTED_CONTROL")
    if not style & 0x40000000:  # WS_CHILD
        raise _Stop("CONTROL_MISMATCH")
    if name in _EDIT_CLASSES and ((multiline and not style & 0x4) or style & 0x20):
        raise _Stop("UNSUPPORTED_EDIT")
    # LBS_OWNERDRAWFIXED, LBS_OWNERDRAWVARIABLE, LBS_MULTICOLUMN, LBS_NODATA
    if name == "ListBox" and style & (0x10 | 0x20 | 0x200 | 0x2000):
        raise _Stop("UNSUPPORTED_LISTBOX")


def _bind(lib, name, result, *types):
    fn = getattr(lib, name)
    fn.restype = result
    fn.argtypes = types
    return fn


class _Desktop:
    """One disposable worker thread. No GUI thread attachment or activation."""

    validate_control = staticmethod(_validate_class)
    hook_ranges = ((_FOREGROUND, _FOREGROUND), (_FOCUS, _FOCUS))

    def __init__(self):
        self.user = u = ct.WinDLL("user32", use_last_error=True)
        self.foreground = _bind(u, "GetForegroundWindow", _P)
        self._owner = _bind(u, "GetWindowThreadProcessId", _U, _P, _P)
        self._class = _bind(u, "GetClassNameW", _I, _P, wt.LPWSTR, _I)
        self._real = _bind(u, "RealGetWindowClassW", _U, _P, wt.LPWSTR, _U)
        self._parent = _bind(u, "GetParent", _P, _P)
        self._child = _bind(u, "IsChild", _I, _P, _P)
        self._ancestor = _bind(u, "GetAncestor", _P, _P, _U)
        self._enabled = _bind(u, "IsWindowEnabled", _I, _P)
        self._visible = _bind(u, "IsWindowVisible", _I, _P)
        self._minimized = _bind(u, "IsIconic", _I, _P)
        self._style = _bind(u, "GetWindowLongW", _U, _P, _I)
        self._rect = _bind(u, "GetWindowRect", _I, _P, _P)
        self._id = _bind(u, "GetDlgCtrlID", _I, _P)
        self._gui = _bind(u, "GetGUIThreadInfo", _I, _U, _P)
        self._scroll = _bind(u, "GetScrollInfo", _I, _P, _I, _P)
        self._send = _bind(u, "SendMessageTimeoutW", wt.LPARAM, _P, _U, wt.WPARAM,
                           wt.LPARAM, _U, _U, _P)
        self._peek = _bind(u, "PeekMessageW", _I, _P, _P, _U, _U, _U)
        self.foreground_changes = self.focus_changes = 0
        self.list_item_focus_events = 0
        self.source_accessibility_events = 0
        self.foreground_events = {"same":0,"other":0,"target":0,"unavailable":0}
        self.expected_list_item = None
        self.write_attempted = False
        self.strict_after_invoke = False
        self.concurrency = None

    def owner(self, hwnd):
        pid = _U()
        tid = self._owner(hwnd, ct.byref(pid))
        if not tid or not pid.value:
            raise _Stop("TARGET_CHANGED")
        return tid, pid.value

    def fingerprint(self, hwnd, pid, child):
        if (self._ancestor(hwnd, 2) != hwnd or not self._child(hwnd, child)
                or self._ancestor(child, 2) != hwnd or self._minimized(hwnd)):
            raise _Stop("CONTROL_MISMATCH")
        chain = []
        node = child
        for _ in range(16):
            if not node or not self._visible(node) or not self._enabled(node):
                raise _Stop("CONTROL_UNAVAILABLE")
            tid, actual = self.owner(node)
            if actual != pid:
                raise _Stop("TARGET_MISMATCH")
            name = ct.create_unicode_buffer(256)
            if not self._class(node, name, len(name)) or name.value in _SHELL:
                raise _Stop("TARGET_MISMATCH")
            if node == hwnd:
                chain.append([node, tid, name.value])
                break
            style = self._style(node, -16)
            if node == child:
                real = ct.create_unicode_buffer(256)
                if not self._real(node, real, len(real)):
                    raise _Stop("CONTROL_MISMATCH")
                self.validate_control(_canonical_class(name.value, real.value), real.value, style)
            chain.append([node, tid, name.value, self._id(node), style])
            node = self._parent(node)
        else:
            raise _Stop("CONTROL_MISMATCH")
        rect = wt.RECT()
        if not self._rect(child, ct.byref(rect)) or rect.right <= rect.left or rect.bottom <= rect.top:
            raise _Stop("CONTROL_UNAVAILABLE")
        canonical = _class_hint(chain[0][2])
        if canonical != chain[0][2]:
            suffix = chain[0][2].split(".app.", 1)[1]
            if (not chain[-1][2].startswith("WindowsForms10.Window.")
                    or not chain[-1][2].endswith(".app."+suffix)
                    or any(row[2].startswith("WindowsForms10.COMBOBOX.") for row in chain[1:])):
                raise _Stop("UNVERIFIED_FORMS_OWNER")
        return {"pid": pid, "chain": chain, "class_name": canonical,
                "rect": [rect.left, rect.top, rect.right, rect.bottom]}

    def _focus_state(self, tid):
        info = _GuiInfo(ct.sizeof(_GuiInfo))
        if not self._gui(tid, ct.byref(info)):
            raise _Stop("FOCUS_MONITOR_UNAVAILABLE")
        return info.active, info.focus

    def _event(self, event, hwnd, object_id, child_id):
        if event == _FOREGROUND:
            self.foreground_changes += 1
        if event == _FOCUS:
            # A regular ListBox emits an accessibility event for its one-based
            # item even when neither thread's actual Win32 focus window changes.
            # Classify only the expected OBJID_CLIENT notification separately.
            # The keyboard focus snapshots are always checked independently.
            if object_id == -4 and child_id > 0 and self.expected_list_item == (hwnd, child_id):
                self.list_item_focus_events += 1
            else:
                self.focus_changes += 1

    def _source_event(self, hwnd, object_id, child_id, start, original):
        # Virtual descendants of the user's *own* foreground control may send
        # accessibility events without changing keyboard focus. Require both the
        # original foreground window and the same Win32 focus at delivery.
        if (object_id == -4 and child_id != 0 and hwnd in (start, original[1])
                and self.foreground() == start and self._focus_state(0) == original):
            self.source_accessibility_events += 1
        else:
            self.focus_changes += 1

    @contextmanager
    def watch(self, pid, child):
        monitor = _FocusMonitor(self, pid, child)
        self.concurrency = monitor.stats
        with monitor.running():
            yield monitor.check

    @contextmanager
    def hooks(self, notify):
        """Both hooks and their message queue live on a dedicated worker thread."""
        callback = ct.WINFUNCTYPE(None, _P, _U, _P, _I, _I, _U, _U)
        watch = _bind(self.user, "SetWinEventHook", _P, _U, _U, _P, callback, _U, _U, _U)
        unwatch = _bind(self.user, "UnhookWinEvent", _I, _P)

        @callback
        def changed(hook, event, hwnd, object_id, child_id, thread, timestamp):
            notify(event, hwnd, object_id, child_id, thread)

        hooks = []
        try:
            # Watch all processes so focus notifications after an external app
            # switch remain attributable. No thread injection or input hooks.
            for first, last in self.hook_ranges:
                hook = watch(first, last, None, changed, 0, 0, 0)
                if not hook:
                    raise _Stop("FOCUS_MONITOR_UNAVAILABLE")
                hooks.append(hook)

            def pump():
                message = wt.MSG()
                self._peek(ct.byref(message), None, 0x8000, 0xffff, 0)

            yield pump
        finally:
            for hook in hooks:
                unwatch(hook)

    def background_only(self, pid):
        current = self.foreground()
        if not current:
            raise _Stop("NO_ACTIVE_DESKTOP")
        if self.owner(current)[1] == pid:
            raise _Stop("TARGET_IN_FOREGROUND")
        return current

    def _number(self, child, message, wparam=0, lparam=0):
        if message in (_LB_COUNT, _LB_TOP, _EM_COUNT, _EM_TOP, _EM_PASSWORD):
            valid = wparam == lparam == 0
        elif message == _LB_SET_TOP:
            valid = self.write_attempted and 0 <= wparam <= 0x7fffffff and lparam == 0
        elif message == _EM_SCROLL:
            valid = self.write_attempted and wparam == 0 and 1 <= abs(lparam) <= 10
        else:
            valid = False
        if not valid:
            raise _Stop("INVALID_CONTROL_MESSAGE")
        result = ct.c_size_t()
        if not self._send(child, message, wparam, lparam, _FLAGS, 200, ct.byref(result)):
            raise _Stop("CONTROL_TIMEOUT_OR_DENIED")
        return ct.c_ssize_t(result.value).value

    def position(self, child, name):
        if name in _EDIT_CLASSES:
            if self._number(child, _EM_PASSWORD):
                raise _Stop("UNSUPPORTED_EDIT")
            count, top = self._number(child, _EM_COUNT), self._number(child, _EM_TOP)
        elif name == "ListBox":
            count, top = self._number(child, _LB_COUNT), self._number(child, _LB_TOP)
        else:
            raise _Stop("UNSUPPORTED_CONTROL")
        if not 0 <= top < count <= 0x7fffffff:
            raise _Stop("NO_SCROLLABLE_CONTENT")
        # Plain controls expose item indices. Rich Edit reports pixel positions
        # even when two lines have different heights, so never divide by a font size.
        info = _ScrollInfo(ct.sizeof(_ScrollInfo), 7)  # SIF_RANGE | SIF_PAGE | SIF_POS
        if (not self._scroll(child, 1, ct.byref(info)) or info.minimum != 0 or not info.page
                or not 0 <= info.position <= max(0, info.maximum + 1 - info.page)):
            raise _Stop("SCROLL_RANGE_UNAVAILABLE")
        if name in _RICH_EDIT:
            self.pixel_range = [info.maximum, info.page, info.position]
            self.at_bottom = info.position == max(0, info.maximum + 1 - info.page)
            return top, count, count - 1
        if info.maximum + 1 != count or info.position != top:
            raise _Stop("SCROLL_RANGE_UNAVAILABLE")
        maximum = max(0, count - info.page)
        if top > maximum:
            raise _Stop("SCROLL_RANGE_UNAVAILABLE")
        return top, count, maximum

    def move(self, child, name, before, target):
        if not 1 <= abs(target - before) <= 10 or name not in _USER_CLASSES:
            raise _Stop("INVALID_ARGUMENT")
        self.write_attempted = True
        if name == "ListBox":
            result = self._number(child, _LB_SET_TOP, target, 0)
            if result != 0:
                raise _Stop("SCROLL_REJECTED")
        elif not self._number(child, _EM_SCROLL, 0, target - before):
            raise _Stop("SCROLL_REJECTED")


def _event_report(desktop):
    """Public aggregate only. Do not expose other apps' IDs, titles or event traces."""
    stats = getattr(desktop, "concurrency", None)
    return {"concurrency": dict(stats)} if isinstance(stats, dict) else {}


def _event_thread_pid(tid):
    # Accessibility providers can notify from a thread other than the HWND owner.
    # Only resolve its process. A missing or inaccessible thread is not evidence
    # that an event was independent of the target.
    kernel = ct.WinDLL("kernel32", use_last_error=True)
    handle = _bind(kernel, "OpenThread", _P, _U, _I, _U)(0x0800, 0, tid)
    if not handle:
        raise _Stop("EVENT_OWNER_UNAVAILABLE")
    try:
        pid = _bind(kernel, "GetProcessIdOfThread", _U, _P)(handle)
        if not pid:
            raise _Stop("EVENT_OWNER_UNAVAILABLE")
        return pid
    finally:
        _bind(kernel, "CloseHandle", _I, _P)(handle)


class _FocusMonitor:
    """Classify foreground/focus changes by owner, with an irreversible stop latch.

    A consumer may be blocked in a UIA or Win32 call. Its own PeekMessage calls
    would be too late to resolve a short-lived window, so a separate thread owns
    both out-of-context WinEvent hooks and polls the relevant GUI thread state.
    """

    def __init__(self, desktop, pid, child):
        self.d, self.pid, self.child = desktop, pid, child
        self.stats = {
            "external_foreground_events": 0, "external_focus_events": 0,
            "target_foreground_events": 0, "target_focus_events": 0,
            "unknown_events": 0, "list_item_events": 0,
            "external_foreground_switches": 0, "external_focus_changes": 0,
            "target_thread_changes": 0, "events_seen": 0, "samples": 0, "blocked_by": None,
        }
        self._cv = threading.Condition()
        self._wakeup = threading.Event()
        self._requested = self._checked = 0
        self._stopping = self._closed = False

    def _block(self, reason):
        with self._cv:
            if not self.stats["blocked_by"]:
                self.stats["blocked_by"] = reason
            self._cv.notify_all()

    def _begin(self):
        d = self.d
        self.start = self._last_fg = self._event_fg = d.background_only(self.pid)
        self.root = d._ancestor(self.child, 2)
        if not self.root:
            raise _Stop("TARGET_MISMATCH")
        self.windows = {hwnd: d.owner(hwnd) for hwnd in {self.child, self.root}}
        if any(pid != self.pid for _, pid in self.windows.values()):
            raise _Stop("TARGET_MISMATCH")
        self.threads = {tid: d._focus_state(tid) for tid, _ in self.windows.values()}
        self.user_focus = d._focus_state(0)
        self._check_external(self.user_focus)

    def _belongs_to_target(self, hwnd, pid):
        # A helper process can host an owned dialog for the target. Verify the
        # ultimate owner as well as the process that created this specific HWND.
        if pid == self.pid:
            return True
        root_owner = self.d._ancestor(hwnd, 3)  # GA_ROOTOWNER
        if not root_owner:
            raise _Stop("EVENT_OWNER_UNAVAILABLE")
        return root_owner != hwnd and self.d.owner(root_owner)[1] == self.pid

    def _check_external(self, handles):
        # A null hwndFocus is legitimate, e.g. while the user is using a menu.
        # Any non-null active/focused window must have a known external owner.
        for hwnd in set(handles) - {None, 0}:
            if self._belongs_to_target(hwnd, self.d.owner(hwnd)[1]):
                raise _Stop("TARGET_FOCUS_CHANGED")

    def _ambiguous_after_invoke(self):
        # A verified refresh button still runs an application callback. A
        # different app opening in response is indistinguishable from Alt+Tab.
        if self.d.strict_after_invoke and self.d.write_attempted:
            self._block("INVOKE_ACTIVATION_UNCERTAIN")

    def notify(self, event, hwnd, object_id, child_id, thread):
        """Never propagate an exception through a ctypes callback."""
        d = self.d
        self.stats["events_seen"] += 1
        try:
            if not hwnd or not thread:
                raise _Stop("EVENT_OWNER_UNAVAILABLE")
            tid, owner = d.owner(hwnd)
            if thread != tid and _event_thread_pid(thread) != owner:
                raise _Stop("EVENT_OWNER_UNAVAILABLE")
            target = self._belongs_to_target(hwnd, owner)
            if event == _FOREGROUND:
                kind = "target" if target else "same" if hwnd == self.start else "other"
                d.foreground_events[kind] += 1
                if hwnd != self._event_fg:
                    d._event(event, hwnd, object_id, child_id)
                    self._event_fg = hwnd
                if target:
                    self.stats["target_foreground_events"] += 1
                    self._block("TARGET_IN_FOREGROUND")
                else:
                    self.stats["external_foreground_events"] += 1
                    if hwnd != self._last_fg:
                        self._ambiguous_after_invoke()
            elif event == _FOCUS and target:
                previous = d.list_item_focus_events
                d._event(event, hwnd, object_id, child_id)
                if previous != d.list_item_focus_events:
                    self.stats["list_item_events"] += 1
                else:
                    self.stats["target_focus_events"] += 1
                    self._block("TARGET_FOCUS_CHANGED")
            elif event == _FOCUS:
                d._source_event(hwnd, object_id, child_id, self._last_fg, self.user_focus)
                self.stats["external_focus_events"] += 1
            else:
                raise _Stop("EVENT_OWNER_UNAVAILABLE")
        except Exception:
            self.stats["unknown_events"] += 1
            if event == _FOREGROUND:
                d.foreground_events["unavailable"] += 1
                d.foreground_changes += 1
            else:
                d.focus_changes += 1
            self._block("EVENT_OWNER_UNAVAILABLE")

    def sample(self):
        d = self.d
        current = d.background_only(self.pid)
        if self._belongs_to_target(current, d.owner(current)[1]):
            raise _Stop("TARGET_IN_FOREGROUND")
        active = d._focus_state(0)
        self._check_external(active)
        if current != self._last_fg:
            self.stats["external_foreground_switches"] += 1
            self._ambiguous_after_invoke()
        if active != self.user_focus:
            self.stats["external_focus_changes"] += 1
        self._last_fg, self.user_focus = current, active
        if d._ancestor(self.child, 2) != self.root or any(
                d.owner(h) != identity for h, identity in self.windows.items()):
            raise _Stop("TARGET_CHANGED")
        for tid, initial in self.threads.items():
            if d._focus_state(tid) != initial:
                self.stats["target_thread_changes"] += 1
                raise _Stop("TARGET_FOCUS_CHANGED")
        self.stats["samples"] += 1

    def _run(self):
        try:
            with self.d.hooks(self.notify) as pump:
                self._begin()
                while True:
                    with self._cv:
                        requested, stopping = self._requested, self._stopping
                        self._wakeup.clear()
                    pump()
                    self.sample()
                    pump()
                    with self._cv:
                        self._checked = requested
                        self._cv.notify_all()
                    if stopping:
                        break
                    self._wakeup.wait(.01)
        except _Stop as exc:
            self._block(str(exc))
        except Exception:
            self._block("FOCUS_MONITOR_UNAVAILABLE")
        finally:
            with self._cv:
                self._closed = True
                self._cv.notify_all()

    def check(self):
        """Require a fresh event drain and fresh snapshots before proceeding."""
        with self._cv:
            self._requested += 1
            generation = self._requested
            self._wakeup.set()
            completed = self._cv.wait_for(
                lambda: self.stats["blocked_by"] or self._closed or self._checked >= generation, .75)
            if self.stats["blocked_by"]:
                raise _Stop(self.stats["blocked_by"])
            if not completed or self._closed:
                self._block("FOCUS_MONITOR_UNAVAILABLE")
                raise _Stop("FOCUS_MONITOR_UNAVAILABLE")

    @contextmanager
    def running(self):
        monitor = threading.Thread(target=self._run, name="BCU-focus-watch", daemon=True)
        try:
            monitor.start()
        except RuntimeError:
            raise _Stop("FOCUS_MONITOR_UNAVAILABLE") from None
        try:
            self.check()
            yield
            self.check()
        finally:
            with self._cv:
                self._stopping = True
                self._wakeup.set()
            monitor.join(timeout=.75)
            if monitor.is_alive():
                self._block("FOCUS_MONITOR_UNAVAILABLE")
        if self.stats["blocked_by"]:
            raise _Stop(self.stats["blocked_by"])


def _process_birth(pid):
    kernel = ct.WinDLL("kernel32", use_last_error=True)
    handle = _bind(kernel, "OpenProcess", _P, _U, _I, _U)(0x1000, 0, pid)
    if not handle:
        raise _Stop("TARGET_UNAVAILABLE")
    try:
        times = [ct.c_uint64() for _ in range(4)]
        if not _bind(kernel, "GetProcessTimes", _I, _P, _P, _P, _P, _P)(
                handle, *(ct.byref(value) for value in times)):
            raise _Stop("TARGET_UNAVAILABLE")
        return str(times[0].value)
    finally:
        _bind(kernel, "CloseHandle", _I, _P)(handle)


def _execute(desktop, hwnd, pid, child, action, lines, apply, expected):
    identity = desktop.fingerprint(hwnd, pid, child)
    name = identity["class_name"]
    birth = _process_birth(pid)

    def ensure_target():
        if desktop.fingerprint(hwnd, pid, child) != identity or _process_birth(pid) != birth:
            raise _Stop("TARGET_CHANGED")

    with desktop.watch(pid, child) as check:
        ensure_target()
        top, count, maximum = desktop.position(child, name)
        delta = lines if action == "down" else -lines
        target = max(0, min(maximum, top + delta))
        guard = {"target": identity, "birth": birth, "before": top, "count": count,
                 "maximum": maximum, "action": action, "lines": lines}
        if name in _RICH_EDIT:
            guard["pixel_range"] = desktop.pixel_range
            if action == "down" and desktop.at_bottom:
                target = top
        response = {"ok": True, "class_name": name, "action": action, "lines": lines,
                    "before": top, "requested": target, "at_boundary": top == target}
        ensure_target()
        check()
        if not apply:
            return {**response, "mode": "preview", "guard": guard}
        if guard != expected:
            raise _Stop("SCROLL_PREVIEW_STALE")
        if target != top:
            if desktop.position(child, name) != (top, count, maximum):
                raise _Stop("SCROLL_PREVIEW_STALE")
            if name in _RICH_EDIT and desktop.pixel_range != guard["pixel_range"]:
                raise _Stop("SCROLL_PREVIEW_STALE")
            ensure_target()
            check()
            desktop.background_only(pid)
            desktop.move(child, name, top, target)
            # Drain potentially delayed foreground/focus notifications after sending.
            for _ in range(6):
                time.sleep(0.01)
                check()
        ensure_target()
        after, current_count, current_max = desktop.position(child, name)
        check()
        ensure_target()
        clipped = (name in _RICH_EDIT and desktop.at_bottom and top < after < target)
        if ((after != target and not clipped) or (current_count, current_max) != (count, maximum)
                or (name in _RICH_EDIT and desktop.pixel_range[:2] != guard["pixel_range"][:2])):
            raise _Stop("SCROLL_READBACK_FAILED")
        return {**response, "mode": "apply", "after": after, "changed": after != top,
                "verified": True, "clipped_at_bottom": clipped}


def _worker(hwnd, pid, child, action, lines, apply, expected):
    desktop = _Desktop()
    try:
        _validate(hwnd, pid, child, action, lines, apply, expected)
        result = _execute(desktop, hwnd, pid, child, action, lines, apply, expected)
    except _Stop as exc:
        result = {"ok": False, "error": str(exc), "outcome_unknown": desktop.write_attempted}
    return {**result, **_event_report(desktop), "foreground_changes_seen": desktop.foreground_changes,
            "focus_changes_seen": desktop.focus_changes, "write_attempted": desktop.write_attempted}


def _command(mode):
    # Windows venv launchers may otherwise leave a process behind on timeout.
    return [getattr(sys, "_base_executable", sys.executable), "-I", "-S",
            str(Path(__file__).resolve()), mode]


def scroll_window(hwnd: int, pid: int, child_hwnd: int, action: str, lines: int = 1, *,
                  apply: bool = False, expected: dict | None = None) -> dict:
    """Preview or apply one scoped change. Keep expected in the host's plan store."""
    args = (hwnd, pid, child_hwnd, action, lines, apply, expected)
    try:
        _validate(*args)
        payload = json.dumps(args, allow_nan=False).encode("ascii")
        if len(payload) > 32768:
            raise _Stop("INVALID_ARGUMENT")
    except _Stop as exc:
        return {"ok": False, "error": str(exc)}
    except (TypeError, ValueError, RecursionError):
        return {"ok": False, "error": "INVALID_ARGUMENT"}
    if sys.platform != "win32":
        return {"ok": False, "error": "WINDOWS_REQUIRED"}
    if not _LOCK.acquire(blocking=False):
        return {"ok": False, "error": "SCROLL_BUSY"}
    try:
        result = subprocess.run(_command("worker"), input=payload, capture_output=True,
                                timeout=4, check=True, creationflags=subprocess.CREATE_NO_WINDOW)
        value = json.loads(result.stdout)
        if type(value) is not dict or type(value.get("ok")) is not bool:
            raise ValueError
        return value
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "SCROLL_TIMEOUT", "outcome_unknown": apply}
    except (OSError, ValueError, subprocess.SubprocessError):
        return {"ok": False, "error": "SCROLL_WORKER_FAILED", "outcome_unknown": apply}
    finally:
        _LOCK.release()


def _sample_window(mode="fixture"):
    """Self-contained off-screen process with no controller-specific handlers."""
    user = ct.WinDLL("user32", use_last_error=True)
    create = _bind(user, "CreateWindowExW", _P, _U, wt.LPCWSTR, wt.LPCWSTR, _U,
                   _I, _I, _I, _I, _P, _P, _P, _P)
    metrics = _bind(user, "GetSystemMetrics", _I, _I)
    # WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW, WS_POPUP | WS_CAPTION | WS_CLIPCHILDREN
    extended = mode in ("rich-fixture", "text-fixture")
    text = mode == "text-fixture"
    instance, parent_class = None, "Static"
    if text:
        # A Static label is sufficient for scroll tests but not a reliable
        # printing parent. Give visual tests a regular DefWindowProc window.
        class WindowClass(ct.Structure):
            _fields_ = [("style", _U), ("wndproc", _P), ("class_extra", _I),
                        ("win_extra", _I), ("instance", _P), ("icon", _P),
                        ("cursor", _P), ("background", _P), ("menu", wt.LPCWSTR),
                        ("classname", wt.LPCWSTR)]

        _bind(user, "SetThreadDpiAwarenessContext", _P, _P)(_P(-4))
        instance = _bind(ct.WinDLL("kernel32"), "GetModuleHandleW", _P, wt.LPCWSTR)(None)
        parent_class = f"BCU.TextProbe.{os.getpid()}"
        cls = WindowClass(0, ct.cast(user.DefWindowProcW, _P), 0, 0, instance,
                          None, None, 6, None, parent_class)
        if not _bind(user, "RegisterClassW", wt.WORD, _P)(ct.byref(cls)):
            raise ct.WinError(ct.get_last_error())
    root = create(0x08000080, parent_class, "BCU Win32 probe", 0x82C00000,
                  metrics(76) - 1800, metrics(77), 1120 if extended else 580, 310,
                  None, None, instance, None)
    if not root:
        raise ct.WinError(ct.get_last_error())
    try:
        # WS_CHILD | WS_VISIBLE | WS_VSCROLL | WS_BORDER
        styles = 0x50A00000
        initial = "保留原文。" if text else "\r\n".join(f"row {i}" for i in range(100))
        edit = create(0, "Edit", initial,
                      styles | 0x44, 5, 5, 250, 174, root, 101, None, None)
        listing = create(0, "ListBox", "", styles, 270, 5, 250, 174, root, 102, None, None)
        if not edit or not listing:
            raise ct.WinError(ct.get_last_error())
        if extended:
            # Load only system DLLs in this private sample. Do not inject into other apps.
            libraries = [ct.WinDLL(dll, winmode=0x800) for dll in ("riched20.dll", "msftedit.dll")]
            rich = [create(0, kind, "" if text else initial, styles | 0x44, x, 5, 250, 174, root, n, None, None)
                    for n, x, kind in [(103, 535, "RichEdit20W"), (104, 800, "RICHEDIT50W")]]
            if not all(rich) or not libraries:
                raise _Stop("RICH_SAMPLE_INIT_FAILED")
            if text:
                selected = create(0, "Edit", "selected", 0x50800000,
                                  5, 192, 180, 30, root, 105, None, None)
                protected = create(0, "Edit", "", 0x50800020,
                                   205, 192, 180, 30, root, 106, None, None)
                readonly = create(0, "Edit", "read-only", 0x50800800,
                                  405, 192, 180, 30, root, 107, None, None)
                if not all((selected, protected, readonly)):
                    raise _Stop("SAMPLE_INIT_FAILED")
                # The fixture seeds its own caret. No controller can reposition it.
                seed = _bind(user, "SendMessageW", wt.LPARAM, _P, _U, wt.WPARAM, wt.LPARAM)
                seed_text = _bind(user,"SetWindowTextW",_I,_P,wt.LPCWSTR)
                for h in rich:
                    # This fixture is for plain text only. Real formatted TOM
                    # fixtures live in rich_sample.py and never switch modes.
                    if seed(h,0x0400+89,1,0) or not seed_text(h,initial):
                        raise _Stop("SAMPLE_PLAIN_MODE_UNAVAILABLE")
                for h in (edit, *rich):
                    seed(h, 0xB1, len(initial), len(initial))  # EM_SETSEL
                seed(selected, 0xB1, 0, 4)
        add = _bind(user, "SendMessageW", wt.LPARAM, _P, _U, wt.WPARAM, wt.LPCWSTR)
        for i in range(100):
            if add(listing, 0x180, 0, f"entry {i}") != i:  # LB_ADDSTRING, own fixture only
                raise _Stop("SAMPLE_INIT_FAILED")
        _bind(user, "ShowWindow", _I, _P, _I)(root, 4)  # SW_SHOWNOACTIVATE
        print(json.dumps({"hwnd": root, "pid": os.getpid()}), flush=True)
        stop = threading.Event()

        def watch_owner():
            try:
                os.read(sys.stdin.fileno(), 1)
            finally:
                stop.set()

        threading.Thread(target=watch_owner, daemon=True).start()
        msg = wt.MSG()
        pump = _bind(user, "PeekMessageW", _I, _P, _P, _U, _U, _U)
        dispatch = _bind(user, "DispatchMessageW", wt.LPARAM, _P)
        redraw = _bind(user, "RedrawWindow", _I, _P, _P, _P, _U)
        next_redraw = 0
        # Closing the owner pipe ends the fixture immediately. The outer cap
        # also lets the synthetic multi-round workload finish on slower PCs.
        deadline = time.monotonic() + (150 if text else 25)
        while not stop.is_set() and time.monotonic() < deadline:
            while pump(ct.byref(msg), None, 0, 0, 1):
                dispatch(ct.byref(msg))
            if text and time.monotonic() >= next_redraw:
                # A fully off-screen window may not redraw without invalidation.
                # Only the fixture repaints its own children. No external targeting.
                redraw(root, None, None, 0x185)  # INVALIDATE | ERASE | ALLCHILDREN | UPDATENOW
                next_redraw = time.monotonic() + .05
            stop.wait(.005)
    finally:
        _bind(user, "DestroyWindow", _I, _P)(root)


@contextmanager
def _fixture(mode="fixture"):
    if mode not in ("fixture", "rich-fixture", "text-fixture"):
        raise _Stop("INVALID_FIXTURE")
    with subprocess.Popen(_command(mode), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          creationflags=subprocess.CREATE_NO_WINDOW) as sample:
        try:
            data = json.loads(sample.stdout.readline())
            if sample.pid != data.get("pid"):
                raise _Stop("SAMPLE_IDENTITY_MISMATCH")
            yield data
        finally:
            sample.stdin.close()
            try:
                sample.wait(timeout=2)
            except subprocess.TimeoutExpired:
                sample.kill()
                sample.wait(timeout=2)


def self_test():
    """Open an independent sample before binding and using the public scroll path."""
    from . import desktop
    if sys.platform != "win32":
        return {"ok": False, "error": "WINDOWS_REQUIRED"}
    desktop_state = _Desktop()
    initial = desktop_state.foreground()
    changes = 0
    focus_changes = 0
    results = {}
    try:
        with _fixture("rich-fixture") as sample, desktop_state.watch(
                sample["pid"], sample["hwnd"]) as observe:
            attached = desktop.bind_window(sample["hwnd"], sample["pid"])
            if not attached["ok"]:
                return attached
            token = attached["binding"]
            try:
                inspection = desktop.inspect_controls(token)
                if not inspection["ok"]:
                    return inspection
                for name in ("ListBox", "Edit", "RichEdit20W", "RICHEDIT50W"):
                    controls = [item["hwnd"] for item in inspection["controls"]
                                if item["class_name"] == name]
                    if len(controls) != 1:
                        raise _Stop("SAMPLE_CONTROL_MISMATCH")
                    positions = []
                    for direction in ("down", "up"):
                        observe()
                        def invoke(window, **options):
                            return scroll_window(window.hwnd, window.pid, controls[0],
                                                 direction, 5, **options)
                        preview = desktop._with_binding(token, invoke)
                        if not preview["ok"]:
                            return {**preview, "class_name": name, "stage": "preview"}
                        applied = desktop._with_binding(
                            token, lambda window: invoke(window, apply=True, expected=preview["guard"]))
                        if not applied["ok"]:
                            return {**applied, "class_name": name, "stage": "apply"}
                        if not positions:
                            positions.append(applied["before"])
                        positions.append(applied["after"])
                        for step in (preview, applied):
                            changes += step["foreground_changes_seen"]
                            focus_changes += step["focus_changes_seen"]
                    if positions != [0, 5, 0]:
                        raise _Stop("SAMPLE_UNEXPECTED_POSITION")
                    results[name] = positions
            finally:
                desktop.release_window(token)
        return {"ok": True, "positions": results, **_event_report(desktop_state),
                "foreground_changes_seen": desktop_state.foreground_changes,
                "focus_changes_seen": desktop_state.focus_changes, "separate_process": True,
                "worker_events": {"foreground": changes, "focus": focus_changes},
                "same_foreground_at_end": desktop_state.foreground() == initial}
    except _Stop as exc:
        return {"ok": False, "error": str(exc), **_event_report(desktop_state)}


if __name__ == "__main__":
    if sys.argv[1:] == ["worker"]:
        print(json.dumps(_worker(*json.load(sys.stdin.buffer))))
    elif len(sys.argv) == 2 and sys.argv[1] in ("fixture", "rich-fixture", "text-fixture"):
        _sample_window(sys.argv[1])
    elif sys.argv[1:] == ["--self-test"]:
        report = self_test()
        print(json.dumps(report))
        sys.exit(0 if report["ok"] else 1)
    else:
        sys.exit(2)
