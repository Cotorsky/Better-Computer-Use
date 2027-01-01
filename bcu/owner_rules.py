"""Exact, local rules for reviewed Win32 owner-draw controls and warmed tree branches."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import PureWindowsPath

from . import control_rules
from ._appfiles import configured_path, read_json_bytes
from .scroll import _Stop

_FIELDS = {
    "owner.scroll": "lines",
    "owner.select": "index",
    "owner.reveal": "index",
    "owner.expand": "path",
    "owner.collapse": "path",
}
ACTIONS = frozenset(_FIELDS)
_DETAILS = {"lines": "max_lines", "index": "indices", "path": "paths"}
_BASE = {"executable", "window_class", "control_id", "action"}
_KINDS = {"owner.scroll": "ListBox", "owner.select": "ListBox",
          "owner.reveal": "SysListView32", "owner.expand": "SysTreeView32",
          "owner.collapse": "SysTreeView32"}


def _index(value):
    return type(value) is int and 0 <= value <= 65534


def _path(value):
    return (type(value) is list and 1 <= len(value) <= 6
            and all(type(n) is int and 0 <= n <= 31 for n in value) and sum(value) <= 48)


def valid(action, params):
    if type(action) is not str or action not in ACTIONS or type(params) is not dict:
        return False
    field = _FIELDS[action]
    hwnd = params.get("child_hwnd")
    if (set(params) != {"child_hwnd", field} or type(hwnd) is not int
            or not 1 <= hwnd < 0xffffffff or hwnd == 0xffff):
        return False
    value = params[field]
    if field == "lines":
        return type(value) is int and 1 <= abs(value) <= 10
    return _index(value) if field == "index" else _path(value)


def candidates(name, real, style):
    """Metadata hint only. Native identity is rechecked before any control query."""
    if type(name) is not str or name != real or type(style) is not int or not style & 0x40000000:
        return []
    if name == "ListBox":
        # Fixed-height owner-drawn, single column, single selection. No virtual data.
        if style & 0x10 and not style & (0x20 | 0x200 | 0x8 | 0x800 | 0x2000 | 0x4000):
            return ["owner.scroll", "owner.select"]
    if name == "SysListView32":
        # LVS_REPORT + LVS_OWNERDRAWFIXED. Reject edit labels/no scroll/virtual data.
        if style & 3 == 1 and style & 0x400 and not style & (0x200 | 0x1000 | 0x2000):
            return ["owner.reveal"]
    if name == "SysTreeView32" and not style & (0x8 | 0x100):  # edit labels or checkboxes
        return ["owner.expand", "owner.collapse"]
    return []


def _local_image(value):
    if type(value) is not str or len(value) > 32767:
        raise ValueError
    path = PureWindowsPath(value)
    if (not path.is_absolute() or len(path.drive) != 2 or not path.drive[0].isascii()
            or not path.drive[0].isalpha() or path.suffix.casefold() != ".exe"
            or any(part in (".", "..") or not part.isprintable() or part.endswith((" ", "."))
                   or any(c in part for c in '*?:"|<>') for part in path.parts[1:])):
        raise ValueError
    return path


def _parse_rule(rule):
    if type(rule) is not dict or type(rule.get("action")) is not str or rule["action"] not in ACTIONS:
        raise ValueError
    field = _FIELDS[rule["action"]]
    detail = _DETAILS[field]
    if (set(rule) != _BASE | {detail} or not control_rules.is_id(rule["control_id"])
            or not control_rules._text(rule["window_class"])):
        raise ValueError
    allowed = rule[detail]
    if field == "lines":
        if type(allowed) is not int or not 1 <= allowed <= 10:
            raise ValueError
    elif field == "index":
        if (type(allowed) is not list or not 1 <= len(allowed) <= 64
                or not all(_index(n) for n in allowed) or len(set(allowed)) != len(allowed)):
            raise ValueError
    elif (type(allowed) is not list or not 1 <= len(allowed) <= 32
          or not all(_path(p) for p in allowed)
          or len({tuple(p) for p in allowed}) != len(allowed)):
        raise ValueError
    return _local_image(rule["executable"]), rule["window_class"], rule["control_id"], rule["action"]


def parse_rules(raw):
    try:
        doc = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=control_rules._pairs)
        if (type(doc) is not dict or set(doc) != {"version", "rules"}
                or type(doc["version"]) is not int or doc["version"] != 1
                or type(doc["rules"]) is not list or len(doc["rules"]) > 128):
            raise ValueError
        table = {}
        for rule in doc["rules"]:
            key = _parse_rule(rule)
            if key in table:
                raise ValueError
            table[key] = rule
        return table, hashlib.sha256(raw).hexdigest()
    except (ValueError, TypeError, RecursionError, OverflowError):
        raise _Stop("INVALID_OWNER_RULES") from None


def load_rules():
    if not os.environ.get("BCU_OWNER_RULES"):
        return {}, ""
    try:
        return parse_rules(read_json_bytes(configured_path("BCU_OWNER_RULES"), 65536))
    except (OSError, ValueError):
        raise _Stop("OWNER_RULES_UNAVAILABLE") from None


def rule_count():
    try:
        return len(load_rules()[0])
    except _Stop:
        return None


def authorize(root, cid, kind, action, params):
    if action not in {part.strip() for part in os.getenv("BCU_WINDOW_ACTIONS", "").split(",")}:
        raise _Stop("ACTION_DISABLED")
    if kind != _KINDS[action]:
        raise _Stop("OWNER_ACTION_MISMATCH")
    table, digest = load_rules()
    rule = table.get((PureWindowsPath(root["image"]), root["window_class"], cid, action))
    if not rule:
        raise _Stop("OWNER_RULE_REQUIRED")
    field = _FIELDS[action]
    allowed = rule[_DETAILS[field]]
    if field == "lines":
        permitted = abs(params["lines"]) <= allowed
    else:
        permitted = params[field] in allowed
    if not permitted:
        raise _Stop("OWNER_VALUE_NOT_ALLOWED")
    return digest
