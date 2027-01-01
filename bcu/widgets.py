"""Contact an opt-in local provider in an application we have explicitly bound."""
from __future__ import annotations
import ctypes as ct
import json
import os
from pathlib import Path
import re
import time

from . import scroll
from ._appfiles import configured_path, read_json_bytes
from .policy import denied

ACTIONS = {"widget.append", "widget.check", "widget.invoke", "widget.select", "widget.scroll"}


def valid(action, params):
    if action not in ACTIONS or type(params) is not dict:
        return False
    key = {"widget.append":"text", "widget.check":"checked", "widget.select":"index",
           "widget.scroll":"lines"}.get(action)
    if set(params) != ({"widget", key} if key else {"widget"}):
        return False
    if type(params["widget"]) is not str or not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]{0,47}", params["widget"]):
        return False
    if key == "text":
        t = params[key]
        return (type(t) is str and 0 < len(t) <= 512
                and not any(ord(c)<32 or 0xd800 <= ord(c) <= 0xdfff for c in t))
    if key == "checked":
        return type(params[key]) is bool
    if key == "index":
        return type(params[key]) is int and 0 <= params[key] < 1000
    if key == "lines":
        return type(params[key]) is int and 1 <= abs(params[key]) <= 10
    return True


def _approve(window, action, widget):
    import win32api, win32con
    try:
        data = json.loads(read_json_bytes(configured_path("BCU_WIDGET_RULES"), 32768))
        handle = win32api.OpenProcess(win32con.PROCESS_QUERY_LIMITED_INFORMATION, False, window.pid)
        try:
            size = ct.c_ulong(32768)
            buf = ct.create_unicode_buffer(size.value)
            query = ct.WinDLL("kernel32").QueryFullProcessImageNameW
            if not query(ct.c_void_p(int(handle)), 0, buf, ct.byref(size)):
                return None
        finally:
            handle.Close()
        good = [r for r in data["apps"] if Path(r["exe"]) == Path(buf.value)
                and r["class"] == window.class_name and action in r["widgets"][widget]
                and type(r["widgets"][widget]) is list and re.fullmatch("[0-9a-f]{64}", r["token"])]
        return good[0]["token"] if len(good) == 1 else None
    except (OSError, KeyError, ValueError, TypeError, win32api.error):
        return None


def _exchange(window, request, check):
    import win32file, win32pipe, win32con
    pipe = rf"\\.\pipe\bcu-widget-{window.pid}-{window.hwnd}"
    raw = json.dumps(request, ensure_ascii=False, separators=(",",":")).encode("utf8") + b"\n"
    if len(raw) > 3600:
        raise ValueError
    file = win32file.CreateFile(pipe, win32con.GENERIC_READ | win32con.GENERIC_WRITE, 0, None,
                                win32con.OPEN_EXISTING, 0x00100000, None)
    try:
        actual = ct.c_uint32()
        if (not ct.WinDLL("kernel32").GetNamedPipeServerProcessId(ct.c_void_p(int(file)), ct.byref(actual))
                or actual.value != window.pid):
            raise ValueError
        check()
        if win32file.WriteFile(file, raw)[1] != len(raw):
            raise ValueError
        data = bytearray()
        deadline = time.monotonic()+2
        while time.monotonic() < deadline:
            check()
            ready = win32pipe.PeekNamedPipe(file, 0)[1]
            if ready > 0:
                if len(data)+ready > 2048:
                    raise ValueError
                data.extend(win32file.ReadFile(file, ready)[1])
                if data.endswith(b"\n"):
                    return json.loads(data)
            time.sleep(.01)
        raise TimeoutError
    finally:
        file.Close()


def widget_action(window, action, params, guard=None):
    import win32gui, win32api
    if not valid(action,params) or win32gui.IsIconic(window.hwnd):
        return denied("INVALID_OR_MINIMIZED")
    token = _approve(window, action, params["widget"])
    if not token:
        return denied("WIDGET_RULE_REQUIRED")
    d = scroll._Desktop()
    try:
        with d.watch(window.pid,window.hwnd) as check:
            request = dict(action=action, params=params, token=token, plan=guard or "",
                           foreground=d.background_only(window.pid))
            response = _exchange(window,request,check)
            time.sleep(.05)
            check()
            if type(response) is not dict or response.get("ok") is not True:
                return dict(ok=False, error="PROVIDER_REFUSED", outcome_unknown=guard is not None)
            result = dict(**scroll._event_report(d),ok=True,action=action,focus_changes_seen=d.focus_changes,
                          foreground_changes_seen=d.foreground_changes)
            if guard is None:
                code = response.get("plan")
                if not isinstance(code, str) or not re.fullmatch(r"[a-f0-9]{32}",code):
                    raise ValueError
                result["guard"] = code
            elif response.get("verified") is True:
                result["verified"] = True
            else:
                raise ValueError
            return result
    except (OSError,ValueError,win32api.error,scroll._Stop) as exc:
        return dict(ok=False,error=str(exc) if isinstance(exc,scroll._Stop) else "WIDGET_UNAVAILABLE",
                    foreground_changes_seen=d.foreground_changes, focus_changes_seen=d.focus_changes,
                    outcome_unknown=guard is not None)
