"""Background Scintilla operations on a single, explicitly trusted Notepad++ pane."""
from __future__ import annotations

import ctypes as ct
import hashlib
import json
import os
from pathlib import Path
import secrets
import time

from . import scroll
from ._appfiles import configured_path
from .control_native import _image
from .policy import denied


ACTIONS = {"editor.scroll", "editor.select", "editor.append"}
_KEY = secrets.token_bytes(32)
_MAX_DOC = 4 * 1024 * 1024
_MAX_APPEND_DOC = 2048
_MAX_TEXT = 64
_Stop = scroll._Stop
# Fixed scalar-only message selection. No arbitrary message RPC or buffer parameter.
_NPP = 0x400 + 1000
_HOST = {"version": _NPP + 50, "buffer": _NPP + 60, "pane": _NPP + 88, "macro": _NPP + 106}
_READ = {
    "size": 2006, "caret": 2008, "anchor": 2009, "undo": 2019, "completion": 2102,
    "encoding": 2137, "readonly": 2140, "first": 2152, "lines": 2154, "modified": 2159,
    "overtype": 2187, "calltip": 2202, "all_visible": 2236, "wrap": 2269,
    "end_at_last": 2278, "page": 2370, "mode": 2423, "selections": 2570,
    "virtual_caret": 2581, "virtual_anchor": 2583, "undo_actions": 2790, "undo_index": 2798,
}
_QUERY = {"byte": 2007, "display": 2220, "wrap_count": 2235,
          "characters": 2633, "position": 2670}
_SET = {"select": 2160, "scroll": 2613, "unicode": 0x0109}


def _child_id(value):
    return type(value) is int and 0 < value < 0xFFFFFFFF and value != 0xFFFF


def _printable(text):
    return (type(text) is str and 0 < len(text) <= _MAX_TEXT and text.isprintable()
            and not any(ch in """()[]{}<>"'`""" for ch in text))


def valid(action, params):
    if (type(action) is not str or action not in ACTIONS or type(params) is not dict
            or not _child_id(params.get("child_hwnd"))):
        return False
    fields = set(params) - {"child_hwnd"}
    if action == "editor.append":
        return fields == {"text"} and _printable(params["text"])
    if action == "editor.scroll":
        return (fields == {"first_line"} and type(params["first_line"]) is int
                and 0 <= params["first_line"] <= _MAX_DOC)
    return (fields == {"start", "end"} and type(params["start"]) is int
            and type(params["end"]) is int and 0 <= params["start"] <= params["end"] <= _MAX_DOC)


def _stamp(*parts):
    value = json.dumps(parts, sort_keys=True).encode("ascii")
    return hashlib.blake2s(value, key=_KEY).hexdigest()


class _Editor(scroll._Desktop):
    @staticmethod
    def validate_control(name, real, style):
        if name != "Scintilla" or real != name or not style & 0x40000000:
            raise _Stop("EXPECTED_SCINTILLA")

    def __init__(self, window, child):
        super().__init__()
        self.window, self.child = window, child
        self.deadline = time.monotonic() + 8
        self.root = window.hwnd
        self.pid = window.pid
        self.check = None
        if not os.getenv("BCU_EDITOR_EXE"):
            raise _Stop("EDITOR_NOT_CONFIGURED")
        self.identity = self._identity()

    def _identity(self):
        import win32gui as gui
        expected = configured_path("BCU_EDITOR_EXE")
        if (expected.name.lower() != "notepad++.exe" or not expected.is_file()
                or Path(_image(self.pid)) != expected or self.window.class_name != "Notepad++"
                or self.window.executable.lower() != "notepad++.exe"):
            raise _Stop("UNTRUSTED_EDITOR")
        chain = self.fingerprint(self.root, self.pid, self.child)
        if (chain["chain"][-1][2] != "Notepad++" or self.owner(self.child) != self.owner(self.root)
                or self.owner(self.root)[0] != self.window.tid):
            raise _Stop("EDITOR_MISMATCH")
        visible = []

        def visit(node, _):
            if gui.IsWindowVisible(node) and gui.GetClassName(node) == "Scintilla":
                visible.append(node)
            return True

        gui.EnumChildWindows(self.root, visit, None)
        if visible != [self.child]:
            raise _Stop("ONE_VISIBLE_SCINTILLA_REQUIRED")
        return (chain, scroll._process_birth(self.pid), str(expected))

    def _message(self, hwnd, msg, first=0, second=0):
        if time.monotonic() >= self.deadline:
            raise _Stop("EDITOR_TIMEOUT")
        if self.owner(hwnd) != (self.window.tid, self.pid):
            raise _Stop("EDITOR_CHANGED")
        result = ct.c_size_t()
        if not self._send(hwnd, msg, first, second, scroll._FLAGS, 180, ct.byref(result)):
            raise _Stop("EDITOR_TIMEOUT_OR_DENIED")
        return ct.c_ssize_t(result.value).value

    def get(self, key, number=0):
        if key in _HOST:
            return self._message(self.root, _HOST[key], int(key == "version"))
        if key in _READ:
            return self._message(self.child, _READ[key])
        if key == "unicode_supported":
            return self._message(self.child, _SET["unicode"], 0xFFFF)
        if key not in _QUERY or type(number) is not int or not 0 <= number <= _MAX_DOC + 256:
            raise _Stop("INVALID_QUERY")
        if key in ("position", "characters"):
            return self._message(self.child, _QUERY[key], 0, number)
        return self._message(self.child, _QUERY[key], number)

    def ensure(self):
        self.check()
        if self._identity() != self.identity:
            raise _Stop("EDITOR_CHANGED")

    def change(self, op, first, second=0):
        self.ensure()
        if (op not in _SET or type(first) is not int or type(second) is not int
                or not 0 <= first <= _MAX_DOC or not 0 <= second <= _MAX_DOC
                or (op != "select" and second != 0)
                or (op == "unicode" and not (first <= 0x10FFFF and _printable(chr(first))))):
            raise _Stop("INVALID_CHANGE")
        self.write_attempted = True
        reply = self._message(self.child, _SET[op], first, second)
        self.check()
        if op == "unicode" and reply:
            raise _Stop("TEXT_REJECTED")


def _position(editor, char_index, size):
    pos = editor.get("position", char_index)
    if not 0 <= pos <= size or editor.get("characters", pos) != char_index:
        raise _Stop("POSITION_NOT_ROUNDTRIPPABLE")
    return pos


def _state(editor):
    editor.ensure()
    get = editor.get
    buffer = get("buffer")
    version = get("version")
    if (not buffer or get("pane") != 0 or (version >> 16, version & 0xFFFF) < (8, 900)
            or get("macro") not in (0, 2)):
        raise _Stop("UNSUPPORTED_EDITOR_STATE")
    if get("encoding") != 65001:
        raise _Stop("UTF8_REQUIRED")
    if (get("selections") != 1 or get("mode") != 0 or get("virtual_caret")
            or get("virtual_anchor") or get("completion") or get("calltip")):
        raise _Stop("SIMPLE_SELECTION_REQUIRED")
    size, first, lines, page = (get(k) for k in ("size", "first", "lines", "page"))
    if not (0 <= size <= _MAX_DOC and 0 < lines <= size + 1 and 0 < page <= 100000):
        raise _Stop("EDITOR_SIZE_OR_PAGE_UNSUPPORTED")
    count = get("characters", size)
    caret, anchor = get("caret"), get("anchor")
    if (not 0 <= count <= size or not 0 <= caret <= size or not 0 <= anchor <= size
            or _position(editor, count, size) != size):
        raise _Stop("INVALID_EDITOR_POSITIONS")
    visible = get("display", lines - 1) + get("wrap_count", lines - 1)
    limit = max(0, visible - (page if get("end_at_last") else 1))
    state = {
        "byte_length": size, "characters": count, "lines": lines, "first_line": first,
        "screen_lines": page, "max_first_line": limit, "all_lines_visible": bool(get("all_visible")),
        "anchor": get("characters", anchor), "caret": get("characters", caret),
        "modified": bool(get("modified")), "read_only": bool(get("readonly")),
        "overtype": bool(get("overtype")), "undo_enabled": bool(get("undo")),
        "wrap_mode": get("wrap"),
    }
    if (_position(editor, state["anchor"], size) != anchor
            or _position(editor, state["caret"], size) != caret):
        raise _Stop("UNALIGNED_SELECTION")
    revision = (get("undo_actions"), get("undo_index"))
    if (get("buffer") != buffer or get("size") != size or get("caret") != caret
            or get("anchor") != anchor or get("first") != first):
        raise _Stop("UNSTABLE_EDITOR")
    editor.check()
    return state, buffer, revision


def _snapshot(editor, size):
    if size > _MAX_APPEND_DOC + 4 * _MAX_TEXT:
        raise _Stop("APPEND_DOCUMENT_TOO_LARGE")
    data = bytearray()
    for index in range(size):
        if index % 64 == 0:
            editor.check()
        data.append(editor.get("byte", index) & 255)
    data.decode("utf-8", errors="strict")
    return data


def _execute(editor, action, params, guard):
    before, document, revision = _state(editor)
    if action == "status":
        return {"ok": True, "mode": "read", "state": before}
    size = before["byte_length"]
    original = None
    if action == "editor.scroll":
        if not before["all_lines_visible"] or params["first_line"] > before["max_first_line"]:
            raise _Stop("UNREACHABLE_LINE")
    elif action == "editor.select":
        if params["end"] > before["characters"]:
            raise _Stop("SELECTION_OUT_OF_RANGE")
        if before["anchor"] != before["caret"]:
            raise _Stop("EXISTING_SELECTION")
        start = _position(editor, params["start"], size)
        end = _position(editor, params["end"], size)
    elif action == "editor.append":
        if size > _MAX_APPEND_DOC:
            raise _Stop("APPEND_DOCUMENT_TOO_LARGE")
        if (before["read_only"] or before["overtype"] or not before["undo_enabled"]
                or before["anchor"] != before["characters"] or before["caret"] != before["characters"]):
            raise _Stop("EDITABLE_COLLAPSED_END_REQUIRED")
        if editor.get("unicode_supported") != 1:
            raise _Stop("UNICODE_TEXT_UNSUPPORTED")
        original = _snapshot(editor, size)
    else:
        raise _Stop("UNKNOWN_EDITOR_ACTION")
    stamp = _stamp(editor.identity, action, params, before, document, revision,
                   original.hex() if original is not None else None)
    if _state(editor) != (before, document, revision):
        raise _Stop("UNSTABLE_EDITOR")
    if guard is None:
        return {"ok": True, "mode": "preview", "before": before, "guard": stamp}
    if guard != stamp:
        raise _Stop("EDITOR_PREVIEW_STALE")
    if action == "editor.scroll":
        editor.change("scroll", params["first_line"])
    elif action == "editor.select":
        editor.change("select", start, end)
    else:
        offset = size
        for char in params["text"]:
            get = editor.get
            if (get("buffer") != document or get("size") != offset
                    or get("caret") != offset or get("anchor") != offset
                    or get("selections") != 1 or get("readonly") or get("overtype")
                    or get("completion") or get("calltip") or get("encoding") != 65001):
                raise _Stop("EDITOR_CHANGED")
            editor.change("unicode", ord(char))
            offset += len(char.encode("utf-8"))
    time.sleep(0.06)
    after, same_doc, updated = _state(editor)
    if document != same_doc:
        raise _Stop("DOCUMENT_CHANGED")
    if action == "editor.append":
        wanted = original + params["text"].encode("utf-8")
        if (after["byte_length"] != len(wanted) or after["caret"] != after["characters"]
                or after["anchor"] != after["caret"]
                or _snapshot(editor, len(wanted)) != wanted
                or _state(editor) != (after, same_doc, updated)):
            raise _Stop("APPEND_VERIFICATION_FAILED")
    else:
        if (revision != updated or any(before[k] != after[k] for k in
                ("byte_length", "characters", "modified", "lines"))):
            raise _Stop("DOCUMENT_CHANGED")
        if action == "editor.select" and (editor.get("anchor"), editor.get("caret")) != (start, end):
            raise _Stop("SELECTION_VERIFICATION_FAILED")
        if action == "editor.scroll" and (after["first_line"] != params["first_line"]
                or (after["anchor"], after["caret"]) != (before["anchor"], before["caret"])):
            raise _Stop("SCROLL_VERIFICATION_FAILED")
    return {"ok": True, "mode": "apply", "verified": True, "before": before, "after": after}


def _dispatch(window, child, action, params, guard):
    editor = None
    try:
        editor = _Editor(window, child)
        with editor.watch(window.pid, child) as check:
            editor.check = check
            result = _execute(editor, action, params, guard)
            editor.ensure()
    except Exception as exc:
        attempted = bool(editor and editor.write_attempted)
        result = {**denied(str(exc) if isinstance(exc, _Stop) else "EDITOR_UNAVAILABLE"),
                  "outcome": "unknown" if attempted else "not_applied",
                  "outcome_unknown": attempted}
    if editor:
        result.update(foreground_changes_seen=editor.foreground_changes,
                      focus_changes_seen=editor.focus_changes)
        if editor.concurrency is not None:
            result["concurrency"] = editor.concurrency
    return result


def editor_action(window, action: str, params: dict, guard=None) -> dict:
    if not valid(action, params):
        return denied("INVALID_EDITOR_ARGUMENT")
    return _dispatch(window, params["child_hwnd"], action, params, guard)


def editor_status(window, child_hwnd: int) -> dict:
    if not _child_id(child_hwnd):
        return denied("INVALID_EDITOR_ARGUMENT")
    return _dispatch(window, child_hwnd, "status", {}, None)
