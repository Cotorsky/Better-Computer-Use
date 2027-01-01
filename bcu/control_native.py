"""Narrow native operations. No caller-provided message IDs or command payloads."""

import ctypes as ct
from ctypes import wintypes as wt
import re

from . import control_rules as rules
from .scroll import _Desktop, _Stop, _P, _U, _I, _FLAGS, _bind, _SHELL, _process_birth

_BLOCKED = _SHELL | {"#32768", "Credential Dialog Xaml Host", "Windows.UI.Core.CoreWindow"}
_WM_GETTEXT, _WM_COMMAND = 0xD, 0x111
_BM_GETCHECK, _BM_SETCHECK = 0xF0, 0xF1
_CB_GETCOUNT, _CB_GETCURSEL, _CB_SETCURSEL = 0x146, 0x147, 0x14E
_CB_GETDROPPEDSTATE, _CB_FINDSTRINGEXACT = 0x157, 0x158


def _classify(kind, style):
    if not style & 0x40000000:  # WS_CHILD
        return None
    if kind == "Button" and not style & (0x40 | 0x80):  # no icon / bitmap
        button_type = style & 0xF
        if button_type in (2, 3):  # two-state checkbox only
            return "control.check"
        if button_type == 0:  # BS_PUSHBUTTON, never a default or owner-drawn button
            return "control.invoke"
    if kind == "ComboBox" and style & 3 == 3 and not style & 0x30:
        return "control.select"  # non-editable, string-backed CBS_DROPDOWNLIST
    if kind == "Static" and style & 0x1F in (0, 1, 2, 11, 12):
        return "result"
    return None


def _image(pid):
    kernel = ct.WinDLL("kernel32", use_last_error=True)
    handle = _bind(kernel, "OpenProcess", _P, _U, _I, _U)(0x1000, 0, pid)
    if not handle:
        raise _Stop("TARGET_UNAVAILABLE")
    try:
        size = _U(32768)
        buf = ct.create_unicode_buffer(size.value)
        query = _bind(kernel, "QueryFullProcessImageNameW", _I, _P, _U, wt.LPWSTR, _P)
        if not query(handle, 0, buf, ct.byref(size)):
            raise _Stop("TARGET_UNAVAILABLE")
        return buf.value
    finally:
        _bind(kernel, "CloseHandle", _I, _P)(handle)


class NativeControls(_Desktop):
    def __init__(self):
        super().__init__()
        self._window = _bind(self.user, "GetWindow", _P, _P, _U)

    def root(self, hwnd, pid):
        tid, actual = self.owner(hwnd)
        cls = ct.create_unicode_buffer(256)
        if (actual != pid or self._ancestor(hwnd, 2) != hwnd
                or not self._class(hwnd, cls, len(cls)) or cls.value in _BLOCKED
                or not self._visible(hwnd) or not self._enabled(hwnd) or self._minimized(hwnd)):
            raise _Stop("CONTROL_WINDOW_UNAVAILABLE")
        return {"hwnd": hwnd, "pid": pid, "thread": tid, "window_class": cls.value,
                "birth": _process_birth(pid), "image": _image(pid)}

    def _unique(self, hwnd, cid):
        if not rules.is_id(cid):
            raise _Stop("INVALID_CONTROL_ID")
        child = self._window(hwnd, 5)  # GW_CHILD
        found = None
        for _ in range(1024):
            if not child:
                if not found:
                    raise _Stop("MISSING_CONTROL")
                return found
            if self._id(child) == cid:
                if found:
                    raise _Stop("AMBIGUOUS_CONTROL_ID")
                found = child
            child = self._window(child, 2)  # GW_HWNDNEXT
        raise _Stop("CONTROL_TREE_TOO_LARGE")

    def describe(self, root, child):
        hwnd = root["hwnd"]
        cls, real = ct.create_unicode_buffer(256), ct.create_unicode_buffer(256)
        cid = self._id(child)
        if (self.owner(child) != (root["thread"], root["pid"])
                or self._parent(child) != hwnd or self._ancestor(child, 2) != hwnd
                or not self._child(hwnd, child) or self._unique(hwnd, cid) != child
                or not self._visible(child) or not self._enabled(child)
                or not self._class(child, cls, len(cls)) or not self._real(child, real, len(real))
                or cls.value != real.value):
            raise _Stop("CONTROL_MISMATCH")
        style = self._style(child, -16)
        role = _classify(cls.value, style)
        rect = wt.RECT()
        if (not role or not self._rect(child, ct.byref(rect))
                or rect.right <= rect.left or rect.bottom <= rect.top):
            raise _Stop("CONTROL_UNSUPPORTED")
        return {"child_hwnd": child, "control_id": cid, "class_name": cls.value,
                "style": style, "action": role,
                "rect": [rect.left, rect.top, rect.right, rect.bottom]}

    def result_control(self, root, rule):
        child = self._unique(root["hwnd"], rule["result_id"])
        info = self.describe(root, child)
        if info["action"] != "result":
            raise _Stop("UNSUPPORTED_RESULT_CONTROL")
        return info

    def _read(self, child, message):
        if message not in (_BM_GETCHECK, _CB_GETCOUNT, _CB_GETCURSEL, _CB_GETDROPPEDSTATE):
            raise _Stop("INVALID_CONTROL_MESSAGE")
        value = ct.c_size_t()
        if not self._send(child, message, 0, 0, _FLAGS, 250, ct.byref(value)):
            raise _Stop("CONTROL_TIMEOUT_OR_DENIED")
        return _I(value.value).value

    def caption(self, child):
        # Only called for pre-checked Button and Static controls. Never an edit field.
        buf, size = ct.create_unicode_buffer(260), ct.c_size_t()
        if (not self._send(child, _WM_GETTEXT, len(buf), ct.addressof(buf), _FLAGS, 250, ct.byref(size))
                or not 0 < size.value < len(buf) - 1):
            raise _Stop("UNREADABLE_CONTROL_LABEL")
        return buf.value

    def _unique_item(self, child, index, text):
        buf = ct.create_unicode_buffer(text)
        # Both the first occurrence and the first match after wrap must be our index.
        for start in (-1, index):
            result = ct.c_size_t()
            if (not self._send(child, _CB_FINDSTRINGEXACT, start, ct.addressof(buf),
                               _FLAGS, 250, ct.byref(result)) or _I(result.value).value != index):
                raise _Stop("ITEM_MISSING_OR_AMBIGUOUS")

    def state(self, info, rule, result_control, checked, index, *, after=False):
        child = info["child_hwnd"]
        if info["action"] == "control.select":
            if self._read(child, _CB_GETDROPPEDSTATE):
                raise _Stop("COMBOBOX_OPEN")
            count = self._read(child, _CB_GETCOUNT)
            selected = self._read(child, _CB_GETCURSEL)
            if not 0 <= index < count or not -1 <= selected < count:
                raise _Stop("INVALID_SELECTION")
            text = rule["items"].get(str(index))
            if not text:
                raise _Stop("ITEM_NOT_ALLOWED")
            self._unique_item(child, index, text)
            return selected, index, count
        if self.caption(child) != rule["caption"]:
            raise _Stop("CONTROL_LABEL_MISMATCH")
        if info["action"] == "control.check":
            current = self._read(child, _BM_GETCHECK)
            if current not in (0, 1):
                raise _Stop("CHECKBOX_NOT_BINARY")
            return bool(current), checked, None
        value = self.caption(result_control["child_hwnd"])
        result = rule["result"]
        if result["kind"] == "counter_increment":
            if not re.fullmatch(r"0|[1-9][0-9]{0,8}", value):
                raise _Stop("UNEXPECTED_RESULT_FORMAT")
            if not after and int(value) == 999999999:
                raise _Stop("RESULT_COUNTER_LIMIT")
            return int(value), int(value) + 1, None
        if not after and value != result["before"]:
            raise _Stop("RESULT_PRECONDITION_FAILED")
        if after and value not in (result["before"], result["after"]):
            raise _Stop("UNEXPECTED_RESULT_FORMAT")
        return ("expected" if value == result["after"] else "initial"), "expected", None

    def apply_one(self, root, info, request):
        child, action = info["child_hwnd"], info["action"]
        result = ct.c_size_t()
        if action == "control.check" and type(request) is bool:
            target = (child, _BM_SETCHECK, int(request), 0)
        elif action == "control.select" and type(request) is int and 0 <= request <= 999:
            target = (child, _CB_SETCURSEL, request, 0)
        elif action == "control.invoke" and self.caption(child) in rules._REFRESH:
            # Only the actual non-default Refresh button's ID, BN_CLICKED (0)
            # and HWND can reach its verified direct parent. No menu commands.
            if self.describe(root, child) != info:
                raise _Stop("TARGET_CHANGED")
            target = (root["hwnd"], _WM_COMMAND, info["control_id"], child)
        else:
            raise _Stop("CONTROL_ACTION_DENIED")
        self.background_only(root["pid"])
        self.write_attempted = True
        if not self._send(*target, _FLAGS, 400, ct.byref(result)):
            raise _Stop("CONTROL_TIMEOUT_OR_DENIED")
        if action == "control.select" and _I(result.value).value != request:
            raise _Stop("SELECTION_REJECTED")
