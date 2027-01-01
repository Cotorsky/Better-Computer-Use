"""Exact local WPF native-UIA policy. No implicit targets or editable command templates."""

import hashlib
import json
import os
from pathlib import PureWindowsPath
import re

from ._appfiles import configured_path, read_json_bytes

SPECS = {
    "wpf.check": ("CheckBox", "CheckBox", "checked", "Toggle"),
    "wpf.select": ("List", "ListBox", "index", "SelectionItem.Select"),
    "wpf.scroll": ("List", "ListBox", "lines", "Scroll.SmallStep"),
    "wpf.append": ("Edit", "TextBox", "text", "Value"),
}
WPF_ACTIONS = frozenset(SPECS)
_FIELDS = {"rule", "action", "executable", "window_class", "client", "framework",
           "role", "widget_class", "selector"}


def alias(value):
    return type(value) is str and bool(re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,47}", value))


def valid_wpf(action, params):
    if type(action) is not str or action not in WPF_ACTIONS or type(params) is not dict:
        return False
    key = SPECS[action][2]
    if set(params) != {"rule", key} or not alias(params["rule"]):
        return False
    v = params[key]
    if key == "checked":
        return type(v) is bool
    if key == "index":
        return type(v) is int and 0 <= v < 160
    if key == "lines":
        return type(v) is int and abs(v) == 1
    return type(v) is str and 1 <= len(v) <= 256 and v.isprintable() and bool(v.strip())


def _pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError
        result[key] = value
    return result


def wpf_class(value):
    return type(value) is str and bool(re.fullmatch(
        r"HwndWrapper\[[^\\\[\]*?;\x00-\x1f]{1,120};[^\\\[\]*?;\x00-\x1f]{0,80};"
        r"[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}\]", value))


def _label(value):
    return type(value) is str and 1 <= len(value) <= 128 and value.isprintable() and value.strip() == value


def parse_rules(raw):
    doc = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_pairs)
    if (type(doc) is not dict or set(doc) != {"version", "rules"} or type(doc["version"]) is not int
            or doc["version"] != 1 or type(doc["rules"]) is not list or len(doc["rules"]) > 64):
        raise ValueError
    table, seen = {}, set()
    for rule in doc["rules"]:
        if type(rule) is not dict or type(rule.get("action")) is not str or rule["action"] not in WPF_ACTIONS:
            raise ValueError
        role, cls, _, _ = SPECS[rule["action"]]
        extra = {"wpf.check": {"caption"}, "wpf.select": {"items"}}.get(rule["action"], set())
        if (set(rule) != _FIELDS | extra or not alias(rule["rule"]) or rule["rule"] in table
                or not wpf_class(rule["window_class"]) or rule["role"] != role or rule["widget_class"] != cls
                or rule["framework"] != "WPF" or rule["client"] != "CUIAutomation8"
                or type(rule["selector"]) is not str or not re.fullmatch("[0-9a-f]{64}", rule["selector"])
                or type(rule["executable"]) is not str):
            raise ValueError
        exe = PureWindowsPath(rule["executable"])
        if (not exe.is_absolute() or not re.fullmatch("[a-zA-Z]:", exe.drive)
                or exe.suffix.lower() != ".exe" or any(p==".." or p.endswith((" ", "."))
                    or not p.isprintable() or set(p).intersection('*?:"|<>') for p in exe.parts[1:])):
            raise ValueError
        if "caption" in extra and not _label(rule["caption"]):
            raise ValueError
        if "items" in extra:
            items = rule["items"]
            if (type(items) is not dict or not 1 <= len(items) <= 160
                    or any(not re.fullmatch("0|[1-9][0-9]{0,2}", key) or int(key) >= 160
                           or not _label(value) for key, value in items.items())
                    or len(set(items.values())) != len(items)):
                raise ValueError
        identity = (exe, rule["window_class"], rule["selector"], rule["action"])
        if identity in seen:
            raise ValueError
        seen.add(identity)
        table[rule["rule"]] = rule
    return table, hashlib.sha256(raw).hexdigest()


def rules():
    if not os.getenv("BCU_WPF_RULES"):
        return {}, ""
    return parse_rules(read_json_bytes(configured_path("BCU_WPF_RULES"), 65536))


def request(rule, params):
    action = rule["action"]
    if not valid_wpf(action, params) or params["rule"] != rule["rule"]:
        raise ValueError
    key = SPECS[action][2]
    number = int(params[key]) if key != "text" else 0
    label = rule["items"][str(number)] if action == "wpf.select" else rule.get("caption", "")
    return {"action": action, "selector": rule["selector"], "label": label,
            "number": number, "suffix": params.get("text", ""), "method": SPECS[action][3]}
