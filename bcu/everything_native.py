"""One Query2W exchange with a private message-only reply window. No visible UI."""
from __future__ import annotations

import ctypes as ct
from ctypes import wintypes as wt
import secrets
import time

from .everything import _packet, _parse_reply, _MAX_REPLY, _QUERY2W, _Refused
from .everything_identity import _owner, _bind, _I, _P, _U, _W, verified_server

_COPYDATA = 0x004A


class _CopyData(ct.Structure):
    _fields_ = [("tag", ct.c_size_t), ("size", _U), ("data", _P)]


def _accept(target, token, sender, header, limit):
    # Reply IDs correlate requests. SDK responders may omit the sender HWND.
    # If one is supplied, it must resolve to the already verified process.
    if header.tag != token or (sender and _owner(target.user, sender)[1] != target.pid):
        raise _Refused("EVERYTHING_REPLY_MISMATCH")
    if (not header.data or not 20 <= header.size <= _MAX_REPLY
            or header.size > 23 + 527 * limit):
        raise _Refused("INVALID_EVERYTHING_REPLY")
    # Windows owns this read-only WM_COPYDATA buffer until the callback returns.
    return ct.string_at(header.data, header.size)


def _exchange(target, query, limit):
    user = target.user
    instance = _bind(ct.WinDLL("kernel32"), "GetModuleHandleW", _P, _W)(None)
    token = secrets.randbelow(0x7ffffffe) + 1
    result = {}
    callback = ct.WINFUNCTYPE(wt.LPARAM, _P, _U, wt.WPARAM, wt.LPARAM)
    default = _bind(user, "DefWindowProcW", wt.LPARAM, _P, _U, wt.WPARAM, wt.LPARAM)
    in_send = _bind(user, "InSendMessageEx", _U, _P)
    armed = False

    @callback
    def receive(hwnd, msg, wp, lp):
        if msg != _COPYDATA:
            return default(hwnd, msg, wp, lp)
        try:
            if not armed or not lp or result or not in_send(None) & 1:
                raise _Refused("EVERYTHING_REPLY_MISMATCH")
            result["data"] = _accept(target, token, wp, _CopyData.from_address(lp), limit)
            return 1
        except Exception as exc:
            result["error"] = str(exc) if isinstance(exc, _Refused) else "INVALID_EVERYTHING_REPLY"
            return 0

    class WindowClass(ct.Structure):
        _fields_ = [("style", _U), ("procedure", callback), ("cls_extra", _I),
                    ("win_extra", _I), ("instance", _P), ("icon", _P), ("cursor", _P),
                    ("brush", _P), ("menu", _W), ("name", _W)]

    name = "BCU.LocalQuery." + secrets.token_hex(16)
    cls = WindowClass(0, receive, 0, 0, instance, None, None, None, None, name)
    if not _bind(user, "RegisterClassW", wt.WORD, _P)(ct.byref(cls)):
        raise _Refused("EVERYTHING_IPC_UNAVAILABLE")
    receiver = None
    try:
        create = _bind(user, "CreateWindowExW", _P, _U, _W, _W, _U, _I, _I, _I, _I, _P, _P, _P, _P)
        # HWND_MESSAGE is never displayed, painted or placed in the z-order.
        receiver = create(0x08000000, name, "", 0, 0, 0, 0, 0, _P(-3), None, instance, None)
        if not receiver:
            raise _Refused("EVERYTHING_IPC_UNAVAILABLE")
        data = _packet(query, limit, receiver, token)
        buf = ct.create_string_buffer(data, len(data))
        packet = _CopyData(_QUERY2W, len(data), ct.addressof(buf))
        accepted = ct.c_size_t()
        send = _bind(user, "SendMessageTimeoutW", wt.LPARAM, _P, _U, wt.WPARAM,
                     wt.LPARAM, _U, _U, _P)
        peek = _bind(user, "PeekMessageW", _I, _P, _P, _U, _U, _U)
        dispatch = _bind(user, "DispatchMessageW", wt.LPARAM, _P)
        target.check()
        armed = True
        try:
            # SMTO_ABORTIFHUNG | SMTO_ERRORONEXIT. One query; never resend or
            # fall back to opening the GUI, using a command line, or changing filters.
            if (not send(target.hwnd, _COPYDATA, receiver, ct.addressof(packet), 0x22, 1500,
                         ct.byref(accepted)) or accepted.value != 1):
                raise _Refused("EVERYTHING_QUERY_UNAVAILABLE")
        finally:
            ct.memset(ct.addressof(buf), 0, len(data))
        message = wt.MSG()
        deadline = time.monotonic() + 3
        while not result and time.monotonic() < deadline:
            if peek(ct.byref(message), receiver, 0, 0, 1):
                dispatch(ct.byref(message))
            elif not result:
                time.sleep(.005)
        armed = False
        target.check()
        if "error" in result:
            raise _Refused(result["error"])
        if "data" not in result:
            raise _Refused("EVERYTHING_TIMEOUT")
        return _parse_reply(result["data"], query, limit)
    finally:
        armed = False
        if receiver:
            _bind(user, "DestroyWindow", _I, _P)(receiver)
        _bind(user, "UnregisterClassW", _I, _W, _P)(name, instance)


def search(query, limit):
    with verified_server() as target:
        return _exchange(target, query, limit)
