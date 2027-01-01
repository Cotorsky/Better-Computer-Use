"""Read-only triage of one bound window. No UIA actions, names, values or screenshots."""
from __future__ import annotations

import ctypes as ct
import os

from . import desktop, live, scroll, text, listview
from .apps import app_route
from .control_native import _classify
from .policy import denied
from .wpf_rules import wpf_class


def family(window):
    try:
        return app_route(window.executable)["app"]
    except (ValueError, KeyError):
        if window.class_name.startswith("Qt"):
            return "qt"
        if wpf_class(window.class_name):
            return "wpf"
        return "win32"


def _candidate(d, w, row):
    """Evaluate the real class and style, without sending any control messages."""
    child, raw = row["hwnd"], row["class_name"]
    name = scroll._class_hint(raw)
    if (not row["visible"] or not row["enabled"] or row["width"] <= 0 or row["height"] <= 0
            or name not in scroll._USER_CLASSES | {"SysListView32", "Button", "ComboBox"}):
        return []
    try:
        cls = ct.create_unicode_buffer(256)
        real = ct.create_unicode_buffer(256)
        if (not d._class(child, cls, len(cls)) or cls.value != raw
                or not d._real(child, real, len(real)) or name != real.value
                or d.owner(child)[1] != w.pid or not d._child(w.hwnd, child)
                or d._ancestor(child, 2) != w.hwnd):
            return []
        style = d._style(child, -16)
        if name == "SysListView32":
            listview._Report.validate_control(name, real.value, style)
            return ["report.reveal"]
        if name in ("Button", "ComboBox"):
            action = _classify(name, style)
            return [action] if action and row["parent_hwnd"] == w.hwnd else []
        actions = []
        try:
            scroll._validate_class(name, real.value, style)
            actions.extend(("scroll.up", "scroll.down"))
        except scroll._Stop:
            pass
        try:
            text._Control.validate_control(name, real.value, style)
            actions.append("text.append" if name in scroll._EDIT_CLASSES else "list.select")
        except scroll._Stop:
            pass
        return actions
    except (OSError, scroll._Stop):
        return []


def _collect(w, counts, limit):
    kind = family(w)
    enabled = set(live.enabled())
    out = dict(ok=True, app=kind, read_only=True, foreground_fallback=False,
               background=live._background(w), candidate_only=True, controls=[],
               verified_actions=[], preview_required=True, direct_text_requires_ime=False)
    if w.executable.casefold() in text._SENSITIVE or w.class_name.casefold() in text._RESTRICTED_CLASSES:
        return {**denied("SENSITIVE_TARGET"), "foreground_fallback":False}
    if kind == "explorer":
        if live._folder(w):
            return dict(out, next="bcu_explorer_tabs", requires_tab_identity=True)
        return dict(out, next=None, reason="NOT_A_FOLDER_WINDOW")
    if kind in ("qt", "electron", "wpf"):
        if kind != "wpf":
            out["provider_rules_declared"] = counts.get("widget")
        return dict(out, next="bcu_"+kind+"_capabilities", rules_declared=counts.get(kind),
                    requires_matching_rule=True)
    if kind == "notepad++" and not os.getenv("BCU_EDITOR_EXE"):
        return dict(out, next=None, reason="EDITOR_NOT_CONFIGURED")
    if kind != "win32":
        route = app_route(kind)
        return dict(out, next="bcu_route", mode=route["mode"], interface=route["interface"],
                    verify_target_again=True)
    if w.class_name.startswith("Chrome_WidgetWin_"):
        return dict(out, next="bcu_control_capabilities", framework_hint="chromium",
                    provider_rules_declared=counts.get("widget"), requires_matching_rule=True,
                    reason="NO_GENERIC_CHROMIUM_WRITE")
    data = desktop._children(w, limit)
    if not data.get("ok"):
        return dict(out, next=None, reason=data["error"])
    out["truncated"] = data["truncated"]
    d = scroll._Desktop()
    for row in data["controls"]:
        actions = _candidate(d, w, row)
        if not actions:
            continue
        needs_rule = actions[0].startswith("control.")
        out["controls"].append(dict(
            child_hwnd=row["hwnd"], class_name=row["class_name"], actions=actions,
            enabled_types=sorted(enabled.intersection(actions)),
            requires_matching_rule=needs_rule,
            **({"rules_declared":counts.get("control")} if needs_rule else {})))
    if not out["background"]:
        out.update(next=None, reason="BACKGROUND_REQUIRED")
    elif not out["controls"]:
        out.update(next="bcu_control_capabilities", reason="NO_NATIVE_CANDIDATE")
    else:
        out.update(next="bcu_inspect_controls",
                   preview={"text.append":"bcu_text_preview", "other":"bcu_window_preview"})
    return out


def window_support(binding, counts, limit=80):
    if not desktop._integer(limit, 1, 200):
        return denied("INVALID_ARGUMENT")
    return desktop._with_binding(binding, lambda w: _collect(w, counts, limit))
