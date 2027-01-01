"""Append at an already collapsed endpoint, or select a single ListBox index.

No general message RPC, synthetic input, focus requests or clipboard access.
Only the opt-in synthetic fixture test can request transient sample images.
"""
from __future__ import annotations

import ctypes as ct
from ctypes import wintypes as wt
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

if __package__:
    from . import scroll
else:
    # Isolated worker uses only the standard library and this installed sibling.
    import importlib.util
    _spec = importlib.util.spec_from_file_location("_scroll", Path(__file__).with_name("scroll.py"))
    scroll = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(scroll)

_Stop = scroll._Stop
_MAX_APPEND, _MAX_BUFFER = 1024, 16384  # UTF-16 code units
_GETTEXT, _GETLENGTH = 0xD, 0xE
_SELECTION, _INSERT, _LIMIT = 0xB0, 0xC2, 0xD5
_TEXTMODE = 0x0400 + 90  # EM_GETTEXTMODE, both parameters are zero
_LIST_GET, _LIST_SET = 0x188, 0x186
_SENSITIVE = {
    "credentialuibroker.exe", "consent.exe", "logonui.exe", "winlogon.exe",
    "credentialuxbroker.exe", "securityhealthhost.exe", "keepass.exe", "keepassxc.exe",
    "1password.exe", "bitwarden.exe", "authui.exe", "mstsc.exe", "lsass.exe",
}
_RESTRICTED_CLASSES = {
    "#32770", "credential dialog xaml host", "credentialdialogxamlhost", "credentialui",
    "combolbox", "combobox", "comboboxex32", "credentialedit", "passwordbox",
}


def _units(value):
    return len(value.encode("utf-16-le")) // 2


def _normalize(value):
    return value.replace("\r\n", "\n").replace("\r", "\n")


def _arguments(hwnd, pid, action, child, text, index, apply, expected):
    if type(action) is not str or action not in ("append", "select") or type(text) is not str:
        raise _Stop("INVALID_ARGUMENT")
    if type(apply) is not bool:
        raise _Stop("INVALID_ARGUMENT")
    if (apply and (type(expected) is not dict or not expected)) or (not apply and expected is not None):
        raise _Stop("TEXT_PREVIEW_REQUIRED")
    scroll._validate(hwnd, pid, child, "down", 1, apply, expected)
    if action == "select":
        if text or type(index) is not int or not 0 <= index <= 65534:
            raise _Stop("INVALID_INDEX")
    elif (index is not None or not text or len(text) > _MAX_APPEND
          or any((ord(ch) < 32 and ch not in "\r\n\t") or 0xD800 <= ord(ch) <= 0xDFFF
                 or ch in "\x7f\ufffc" for ch in text)
          or _units(_normalize(text).replace("\n", "\r\n")) > _MAX_APPEND):
        raise _Stop("INVALID_APPEND_TEXT")


def _safe_target(name, identity):
    if (name.casefold() in _SENSITIVE
            or any(row[2].casefold() in _RESTRICTED_CLASSES for row in identity["chain"])):
        raise _Stop("SENSITIVE_TARGET")


def _process_name(pid):
    bind = scroll._bind
    kernel = ct.WinDLL("kernel32", use_last_error=True)
    handle = bind(kernel, "OpenProcess", wt.HANDLE, wt.DWORD, wt.BOOL, wt.DWORD)(0x1000, False, pid)
    if not handle:
        raise _Stop("TARGET_UNAVAILABLE")
    try:
        size = wt.DWORD(32768)
        path = ct.create_unicode_buffer(size.value)
        query = bind(kernel, "QueryFullProcessImageNameW", wt.BOOL,
                     wt.HANDLE, wt.DWORD, wt.LPWSTR, ct.POINTER(wt.DWORD))
        if not query(handle, 0, path, ct.byref(size)) or not path.value:
            raise _Stop("TARGET_UNAVAILABLE")
        return Path(path.value).name
    finally:
        bind(kernel, "CloseHandle", wt.BOOL, wt.HANDLE)(handle)


class _Control(scroll._Desktop):
    @staticmethod
    def validate_control(name, real, style):
        scroll._validate_class(name, real, style, multiline=False)
        if name in scroll._EDIT_CLASSES:
            if style & 0x800:  # ES_READONLY
                raise _Stop("READ_ONLY_EDIT")
            # Automatic case/numeric/OEM transformations would break exact readback.
            if style & (0x8 | 0x10 | 0x400 | 0x2000):
                raise _Stop("TRANSFORMING_EDIT")
        elif style & (0x8 | 0x800 | 0x4000):  # Multiple, extended, no selection.
            raise _Stop("UNSUPPORTED_LISTBOX")

    def fingerprint(self, hwnd, pid, child):
        identity = super().fingerprint(hwnd, pid, child)
        _safe_target(_process_name(pid), identity)
        if not scroll._bind(self.user, "IsWindowUnicode", wt.BOOL, wt.HWND)(child):
            raise _Stop("UNICODE_REQUIRED")
        affinity = wt.DWORD()
        if (not scroll._bind(self.user, "GetWindowDisplayAffinity", wt.BOOL, wt.HWND,
                             ct.POINTER(wt.DWORD))(hwnd, ct.byref(affinity)) or affinity.value):
            raise _Stop("PROTECTED_OR_UNKNOWN_WINDOW")
        return identity

    def _control_message(self, child, message, *, buf=None, item=None):
        """All parameters are constructed here. There is no caller-supplied address."""
        wparam, lparam = 0, 0
        if message == _GETTEXT:
            wparam, lparam = len(buf), ct.addressof(buf)
        elif message == _INSERT and self.write_attempted:
            wparam, lparam = 1, ct.addressof(buf)  # Retain native undo where supported.
        elif message == _LIST_SET and self.write_attempted and type(item) is int and 0 <= item <= 65534:
            wparam = item
        elif message not in (_SELECTION, _LIMIT, _GETLENGTH, _LIST_GET, _TEXTMODE):
            raise _Stop("INVALID_CONTROL_MESSAGE")
        result = ct.c_size_t()
        if not self._send(child, message, wparam, lparam, scroll._FLAGS, 250, ct.byref(result)):
            raise _Stop("CONTROL_TIMEOUT_OR_DENIED")
        return ct.c_ssize_t(result.value).value

    def caret(self, child):
        packed = self._control_message(child, _SELECTION) & 0xffffffff
        if packed == 0xffffffff or (packed & 0xffff) != (packed >> 16):
            raise _Stop("ACTIVE_OR_UNKNOWN_SELECTION")
        return packed & 0xffff

    def edit_state(self, child, name):
        if self._number(child, scroll._EM_PASSWORD):
            raise _Stop("MASKED_CONTROL")
        if name in scroll._RICH_EDIT and self._control_message(child,_TEXTMODE) & 3 != 1:
            # RichEdit defaults to rich text. A missing mode or TM_RICHTEXT
            # requires the separately authorized TOM path, even for ASCII.
            raise _Stop("RICH_RULE_REQUIRED")
        caret = self.caret(child)
        length = self._control_message(child, _GETLENGTH)
        limit = self._control_message(child, _LIMIT)
        if not 0 <= length <= _MAX_BUFFER or limit <= 0:
            raise _Stop("TEXT_RANGE_UNAVAILABLE")
        if name == "Edit" and length != caret:
            raise _Stop("CARET_NOT_AT_END")
        # WM_GETTEXT is a system-marshalled message. Keep the original exclusively
        # in this worker, and reject partial reads or embedded rich objects.
        buffer = ct.create_unicode_buffer(length + 1)
        try:
            received = self._control_message(child, _GETTEXT, buf=buffer)
            value = buffer.value
        finally:
            ct.memset(ct.addressof(buffer), 0, ct.sizeof(buffer))
        if (received != length or _units(value) != length or "\ufffc" in value
                or self._control_message(child, _GETLENGTH) != length):
            raise _Stop("TEXT_SNAPSHOT_UNAVAILABLE")
        # Rich Edit internally counts a CRLF as a single caret position.
        actual_end = _units(_normalize(value)) if name in scroll._RICH_EDIT else length
        if self.caret(child) != caret or caret != actual_end:
            raise _Stop("CARET_NOT_AT_END")
        return value, caret, limit

    def list_state(self, child, index):
        count = self._number(child, scroll._LB_COUNT)
        selected = self._control_message(child, _LIST_GET)
        if not 0 <= index < count or not -1 <= selected < count:
            raise _Stop("INVALID_INDEX")
        return count, selected

    def append(self, child, caret, value):
        buffer = ct.create_unicode_buffer(value)
        try:
            if self._number(child, scroll._EM_PASSWORD) or self.caret(child) != caret:
                raise _Stop("SELECTION_CHANGED")
            self.write_attempted = True
            self._control_message(child, _INSERT, buf=buffer)
        finally:
            ct.memset(ct.addressof(buffer), 0, ct.sizeof(buffer))

    def select(self, child, index):
        self.expected_list_item = (child, index + 1)
        self.write_attempted = True
        if self._control_message(child, _LIST_SET, item=index) != index:
            raise _Stop("SELECTION_REJECTED")


def _execute(d, hwnd, pid, action, child, text, index, apply, expected):
    identity = d.fingerprint(hwnd, pid, child)
    birth = scroll._process_birth(pid)
    name = identity["class_name"]
    is_edit = action == "append"
    if (is_edit and name not in scroll._EDIT_CLASSES) or (not is_edit and name != "ListBox"):
        raise _Stop("CONTROL_ACTION_MISMATCH")
    addition = _normalize(text).replace("\n", "\r\n")
    if "\r" in addition and not identity["chain"][0][4] & 4:
        raise _Stop("SINGLE_LINE_EDIT")

    def ensure(after_append=False):
        current=d.fingerprint(hwnd, pid, child)
        if after_append and name in scroll._RICH_EDIT and d.write_attempted:
            # RichEdit may add WS_VSCROLL while reflowing the appended text.
            # Never mask any change during the pre-write identity checks.
            previous_style=identity["chain"][0][4]
            if current["chain"][0][4]==(previous_style | 0x00200000):
                current["chain"][0][4]=previous_style
        if current != identity or scroll._process_birth(pid) != birth:
            raise _Stop("TARGET_CHANGED")
        d.background_only(pid)
        check()

    def read():
        return d.edit_state(child, name) if is_edit else d.list_state(child, index)

    with d.watch(pid, child) as check:
        ensure()
        prior = read()
        result = {"ok": True, "action": action, "class_name": name,
                  "mode": "apply" if apply else "preview"}
        if is_edit:
            old, caret, limit = prior
            if _units(old) + _units(addition) > min(limit, _MAX_BUFFER):
                raise _Stop("INSUFFICIENT_TEXT_CAPACITY")
            result.update(before_units=_units(old), append_units=_units(addition))
        else:
            result.update(count=prior[0], previous_index=prior[1], index=index)
        guard = {"state": hashlib.sha256(json.dumps(
            [identity, birth, action, text, index, prior], ensure_ascii=True,
            sort_keys=True).encode("ascii")).hexdigest()}
        ensure()
        if not apply:
            return {**result, "guard": guard}
        if guard != expected or read() != prior:
            raise _Stop("TEXT_PREVIEW_STALE")
        ensure()
        if is_edit:
            d.append(child, caret, addition)
        elif index != prior[1]:
            d.select(child, index)
        for _ in range(6):
            time.sleep(.01)
            check()
        ensure(after_append=is_edit)
        after = read()
        ensure(after_append=is_edit)
        if is_edit:
            value, _, _ = after
            if not value.startswith(old) or _normalize(value[len(old):]) != _normalize(addition):
                raise _Stop("APPEND_READBACK_FAILED")
            result.update(after_units=_units(value), prefix_preserved=True)
        elif after != (prior[0], index):
            raise _Stop("SELECTION_READBACK_FAILED")
        else:
            result["selected_index"] = after[1]
        return {**result, "verified": True, "changed": d.write_attempted}


def _worker(*args):
    d = _Control()
    try:
        _arguments(*args)
        result = _execute(d, *args)
    except _Stop as exc:
        result = {"ok": False, "error": str(exc), "outcome_unknown": d.write_attempted}
    return {**result, **scroll._event_report(d), "write_attempted": d.write_attempted,
            "list_item_focus_events": d.list_item_focus_events,
            "foreground_changes_seen": d.foreground_changes, "focus_changes_seen": d.focus_changes}


def text_action(hwnd: int, pid: int, action: str, child_hwnd: int, *,
                text: str = "", index: int | None = None, apply: bool = False,
                expected: dict | None = None) -> dict:
    """Preview an append/selection, or consume a guard held by the authorized host."""
    args = (hwnd, pid, action, child_hwnd, text, index, apply, expected)
    try:
        _arguments(*args)
        payload = json.dumps(args, allow_nan=False).encode("ascii")
        if len(payload) > 32768:
            raise _Stop("INVALID_ARGUMENT")
    except _Stop as exc:
        return {"ok": False, "error": str(exc)}
    except (TypeError, ValueError, RecursionError):
        return {"ok": False, "error": "INVALID_ARGUMENT"}
    if sys.platform != "win32":
        return {"ok": False, "error": "WINDOWS_REQUIRED"}
    if not scroll._LOCK.acquire(blocking=False):
        return {"ok": False, "error": "CONTROL_BUSY"}
    try:
        # Transport the request on stdin only. Never put document content into argv.
        command = [getattr(sys, "_base_executable", sys.executable), "-I", "-S",
                   str(Path(__file__).resolve()), "worker"]
        result = subprocess.run(command, input=payload, capture_output=True, timeout=5,
                                check=True, creationflags=subprocess.CREATE_NO_WINDOW)
        response = json.loads(result.stdout)
        if not isinstance(response, dict) or type(response.get("ok")) is not bool:
            raise ValueError
        return response
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "TEXT_TIMEOUT", "outcome_unknown": apply}
    except (OSError, ValueError, subprocess.SubprocessError):
        return {"ok": False, "error": "TEXT_WORKER_FAILED", "outcome_unknown": apply}
    finally:
        scroll._LOCK.release()


def self_test():
    """Only the fixed off-screen sample is eligible for this optional visual check."""
    if sys.platform != "win32":
        return {"ok": False, "error": "WINDOWS_REQUIRED"}
    from . import desktop
    d = _Control()
    initial = d.foreground()
    visual = os.getenv("BCU_LIVE_TEXT_CAPTURE") == "1"
    verified, blocked, pictures = {}, {}, {}
    stage = "open"
    sample_text = "中文追加测试，星海。"
    try:
        with scroll._fixture("text-fixture") as sample:
            pid, hwnd = sample["pid"], sample["hwnd"]
            d.background_only(pid)
            attached = desktop.bind_window(hwnd, pid)
            if not attached["ok"]:
                return attached
            token = attached["binding"]
            try:
                controls = desktop.inspect_controls(token)
                if not controls["ok"]:
                    return controls
                handles = {row["control_id"]: row["hwnd"] for row in controls["controls"]}
                if set(handles) != set(range(101, 108)):
                    raise _Stop("SAMPLE_CONTROLS_MISSING")

                def digests():
                    import base64
                    from io import BytesIO
                    from PIL import Image
                    import win32gui
                    if d.owner(hwnd)[1] != pid or win32gui.GetClassName(hwnd) != f"BCU.TextProbe.{pid}":
                        raise _Stop("SAMPLE_IDENTITY_MISMATCH")
                    frame = desktop.snapshot(token, max_width=2048, timeout_ms=5000, backend="printwindow")
                    if not frame["ok"]:
                        raise _Stop(frame["error"])
                    left, top, right, bottom = win32gui.GetWindowRect(hwnd)
                    result = {}
                    with Image.open(BytesIO(base64.b64decode(frame["png_base64"]))) as img:
                        sx, sy = img.width / (right - left), img.height / (bottom - top)
                        for ident, name in targets:
                            child = handles[ident]
                            if d.owner(child)[1] != pid or d._parent(child) != hwnd:
                                raise _Stop("SAMPLE_IDENTITY_MISMATCH")
                            x, y, x2, y2 = win32gui.GetWindowRect(child)
                            crop = img.crop((round((x - left) * sx), round((y - top) * sy),
                                             round((x2 - left) * sx), round((y2 - top) * sy)))
                            result[name] = hashlib.sha256(crop.tobytes()).digest()
                    return result

                with d.watch(pid, handles[101]) as check:
                    for ident, expected_error in ((105, "ACTIVE_OR_UNKNOWN_SELECTION"),
                                                  (106, "UNSUPPORTED_EDIT"), (107, "READ_ONLY_EDIT")):
                        stage = f"reject_{ident}"
                        result = text_action(hwnd, pid, "append", handles[ident], text=sample_text)
                        if result.get("error") != expected_error or result.get("write_attempted"):
                            raise _Stop(f"SAMPLE_NEGATIVE_CHECK_{ident}_{result.get('error')}")
                        blocked[str(ident)] = expected_error
                        check()
                    targets = ((101, "Edit"), (103, "RichEdit20W"),
                               (104, "RICHEDIT50W"), (102, "ListBox"))
                    stage = "before"
                    before = digests() if visual else None
                    check()
                    for ident, name in targets:
                        child = handles[ident]
                        action = "select" if ident == 102 else "append"
                        options = {"index": 3} if action == "select" else {"text": sample_text}

                        def invoke(window, **extra):
                            return text_action(window.hwnd, window.pid, action, child,
                                               **options, **extra)

                        stage = f"preview_{name}"
                        preview = desktop._with_binding(token, invoke)
                        if not preview["ok"]:
                            return {**preview, "class_name": name, "stage": "preview"}
                        check()
                        if action == "select":
                            d.expected_list_item = (child, options["index"] + 1)
                        stage = f"apply_{name}"
                        result = desktop._with_binding(token, lambda window: invoke(
                            window, apply=True, expected=preview["guard"]))
                        if not result.get("verified"):
                            return {**result, "class_name": name, "stage": "apply"}
                        check()
                        # Verify the fixture's exact expected value independently, in memory.
                        if d.fingerprint(hwnd, pid, child)["class_name"] != name:
                            raise _Stop("SAMPLE_IDENTITY_MISMATCH")
                        if action == "append":
                            actual = d.edit_state(child, name)[0]
                            if actual != "保留原文。" + sample_text:
                                raise _Stop("SAMPLE_TEXT_MISMATCH")
                            verified[name] = "prefix_and_chinese_suffix"
                        else:
                            if d.list_state(child, 3) != (100, 3):
                                raise _Stop("SAMPLE_LIST_MISMATCH")
                            verified[name] = "index_3"
                        check()
                    if visual:
                        stage = "after"
                        after = digests()
                        pictures = {name: before[name] != after[name] for _, name in targets}
                        if not all(pictures.values()):
                            raise _Stop("SAMPLE_IMAGE_UNCHANGED")
                        check()
            finally:
                desktop.release_window(token)
        return {"ok": True, "verified": verified, "rejected": blocked, **scroll._event_report(d),
                "same_foreground_at_end": initial == d.foreground(),
                "list_item_focus_events": d.list_item_focus_events,
                "changed_regions": pictures, "foreground_changes_seen": d.foreground_changes,
                "focus_changes_seen": d.focus_changes}
    except _Stop as exc:
        return {"ok": False, "error": str(exc), "stage": stage, "verified": verified,
                **scroll._event_report(d),
                "changed_regions": pictures, "foreground_changes_seen": d.foreground_changes,
                "focus_changes_seen": d.focus_changes}


if __name__ == "__main__":
    if sys.argv[1:] == ["worker"]:
        print(json.dumps(_worker(*json.load(sys.stdin.buffer))))
    elif sys.argv[1:] == ["--self-test"]:
        report = self_test()
        print(json.dumps(report))
        sys.exit(0 if report["ok"] else 1)
    else:
        sys.exit(2)
