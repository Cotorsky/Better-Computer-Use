"""Offline, operator-supplied allow-list. Neither the file nor rules are MCP inputs."""

import hashlib
import json
import os
from pathlib import PureWindowsPath
import re

from ._appfiles import configured_path, read_json_bytes
from .scroll import _Stop

SUPPORTED = {
    "control.check": ("Button", "CheckBox", "can_toggle"),
    "control.select": ("ComboBox", "ComboBox", "can_select"),
    "control.invoke": ("Button", "Button", "can_invoke"),
}
_BASE = {"executable", "window_class", "control_id", "action"}
_DETAILS = {
    "control.check": {"caption"},
    "control.select": {"items"},
    "control.invoke": {"caption", "result_id", "result"},
}
_REFRESH = {"Refresh", "&Refresh", "刷新", "刷新(&R)"}


def is_id(value):
    # Never accept standard OK, Cancel, Yes, No, system command, or static IDs.
    return type(value) is int and 100 <= value < 0xE000


def _text(value):
    return (type(value) is str and 0 < len(value) <= 128 and value.strip() == value
            and value.isprintable() and "*" not in value and "?" not in value)


def _pairs(items):
    out = {}
    for k, v in items:
        if k in out:
            raise ValueError("Duplicate key")
        out[k] = v
    return out


def _validate_rule(rule):
    action = rule.get("action") if isinstance(rule, dict) else None
    if (not isinstance(action, str) or action not in SUPPORTED
            or set(rule) != _BASE | _DETAILS[action] or not is_id(rule["control_id"])
            or not _text(rule["window_class"]) or not isinstance(rule["executable"], str)):
        return False
    exe = PureWindowsPath(rule["executable"])
    if (not exe.is_absolute() or exe.drive.startswith("\\") or exe.suffix.casefold() != ".exe"
            or exe.drive[1:] != ":" or not exe.drive[0].isalpha()
            or any(x == ".." or x.endswith((" ", ".")) or not x.isprintable()
                   or any(c in x for c in '*?:"|<>') for x in exe.parts[1:])):
        return False
    if action == "control.check":
        return _text(rule["caption"])
    if action == "control.select":
        items = rule["items"]
        return (type(items) is dict and 1 <= len(items) <= 64
                and all(re.fullmatch(r"0|[1-9][0-9]{0,2}", key) and _text(item)
                        for key, item in items.items()))
    result = rule["result"]
    return (is_id(rule["result_id"]) and rule["control_id"] != rule["result_id"]
            and _text(rule["caption"]) and rule["caption"] in _REFRESH
            and (result == {"kind": "counter_increment"}
                 or (type(result) is dict and set(result) == {"kind", "before", "after"}
                     and result["kind"] == "exact_transition" and _text(result["before"])
                     and _text(result["after"]) and result["before"] != result["after"])))


def parse_rules(data):
    try:
        doc = json.loads(data.decode("utf-8-sig"), object_pairs_hook=_pairs)
        if (type(doc) is not dict or set(doc) != {"version", "rules"}
                or type(doc["version"]) is not int or doc["version"] != 1
                or type(doc["rules"]) is not list or len(doc["rules"]) > 64):
            raise ValueError
        table = {}
        for rule in doc["rules"]:
            if not _validate_rule(rule):
                raise ValueError
            key = (PureWindowsPath(rule["executable"]), rule["window_class"], rule["control_id"])
            if key in table:
                raise ValueError
            table[key] = rule
        return table, hashlib.sha256(data).hexdigest()
    except (ValueError, TypeError, RecursionError, OverflowError):
        raise _Stop("INVALID_CONTROL_RULES") from None


def load_rules():
    if not os.environ.get("BCU_CONTROL_RULES"):
        return {}, ""
    try:
        data = read_json_bytes(configured_path("BCU_CONTROL_RULES"), 65536)
    except (ValueError, OSError):
        raise _Stop("CONTROL_RULES_UNAVAILABLE") from None
    return parse_rules(data)


def rule_for(table, image, window_class, cid, action):
    item = table.get((PureWindowsPath(image), window_class, cid))
    return item if item and item["action"] == action else None


def guidance(action, window_class, cid, index=None):
    template = {"executable": "<exact local executable path>", "window_class": window_class,
                "control_id": cid, "action": action}
    if action == "control.check":
        template["caption"] = "<exact checkbox caption>"
    elif action == "control.select":
        template["items"] = {str(index): "<unique item text>"}
    else:
        template.update(caption="<exact Refresh caption>", result_id="<sibling Static ID>",
                        result={"kind": "counter_increment"})
    return {"ok": True, "mode": "preview", "action": action, "authorized": False,
            "enabled": False, "guard": None, "reason": "CONTROL_RULE_REQUIRED",
            "setup": "Review the target independently. Configure BCU_CONTROL_RULES and BCU_WINDOW_ACTIONS.",
            "rule_template": template}
