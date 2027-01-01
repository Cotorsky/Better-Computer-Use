"""Choose a constrained path from the actual bound process and a requested task."""
from .apps import app_route
from . import desktop, live, widgets, scroll
from .policy import denied
from .support import family
import os

SYSTEM = {"volume": "volume.get", "audio": "audio.sessions", "media": "media.status",
          "brightness": "brightness.list", "input": "input.list", "wifi": "wifi.list"}


def _pick(adapter, goal):
    return {"ok": True, "app": adapter, "goal": goal, "foreground_fallback": False}


def _stop(reason):
    return {**denied(reason), "foreground_fallback": False, "next": None}


def _window(w, app, goal):
    kind = family(w)
    chromium = w.class_name.startswith("Chrome_WidgetWin_")
    if kind == "explorer" and not live._folder(w):
        return _stop("NOT_A_FOLDER_WINDOW")
    if app != "all" and app_route(app)["app"] != kind:
        return _stop("BOUND_APP_MISMATCH")
    base = _pick(kind, goal)
    if kind == "notepad++":
        if not os.getenv("BCU_EDITOR_EXE"):
            return _stop("EDITOR_NOT_CONFIGURED")
        action={"append":"editor.append","select":"editor.select","reveal":"editor.scroll"}.get(goal)
        if goal not in ("live","inspect","") and not action:
            return _stop("UNSUPPORTED_EDITOR_GOAL")
        return {**base,"next":"bcu_editor_status","action":action,"enabled":action in live.enabled(),
                "requires_explicit_target":True,"requires_preview":bool(action)}
    if goal=="reveal" and kind=="win32" and not chromium:
        data=desktop._children(w,200)
        ids=[c["hwnd"] for c in data.get("controls",[]) if c["visible"] and c["enabled"]
             and c["class_name"]=="SysListView32"]
        if not ids:
            return _stop("NO_NATIVE_REPORT")
        return {**base,"next":"bcu_inspect_controls","candidate_hwnds":ids,
                "action":"report.reveal","requires_preview":True}
    if goal in ("refresh", "select", "tabs") and kind == "explorer":
        if goal == "tabs":
            return {**base, "next":"bcu_explorer_tabs"}
        action = "explorer." + goal
        return {**base, "next": "bcu_explorer_status", "preview": "bcu_window_preview",
                "multi_tab": "bcu_explorer_tabs", "action": action, "enabled": action in live.enabled()}
    if goal in ("append","check","click","select","scroll.up","scroll.down"):
        if kind in ("browser","eagle","after_effects","photoshop"):
            return _handoff(kind,goal)
        if kind in ("qt","wpf") and goal!="click" and os.getenv("BCU_"+kind.upper()+"_RULES"):
            action=kind+"."+("scroll" if goal.startswith("scroll.") else goal)
            return {**base,"next":"bcu_"+kind+"_capabilities","action":action,
                    "enabled":action in live.enabled(),"requires_matching_rule":True,
                    "preview":"bcu_text_preview" if goal=="append" else "bcu_window_preview"}
        if kind=="electron" and goal in ("append","scroll.up","scroll.down") and os.getenv("BCU_ELECTRON_RULES"):
            action="electron.append" if goal=="append" else "electron.scroll"
            return {**base,"next":"bcu_electron_capabilities","action":action,
                    "enabled":action in live.enabled(),"requires_matching_rule":True,
                    "preview":"bcu_text_preview" if goal=="append" else "bcu_window_preview"}
        if kind in ("qt","electron") or (kind=="win32" and chromium):
            if not os.getenv("BCU_WIDGET_RULES"):
                return {**_stop("OPT_IN_PROVIDER_REQUIRED"),"inspect":"bcu_control_capabilities"}
            action = "widget."+{"click":"invoke","scroll.up":"scroll","scroll.down":"scroll"}.get(goal,goal)
            return {**base,"next":"bcu_window_preview","action":action,
                    "enabled":action in live.enabled(),"requires_explicit_widget":True}
        if kind != "win32":
            return _stop("USE_APP_SPECIFIC_INTERFACE")
    if goal in ("append","select","check","click"):
        by_class={"append":{k:"text.append" for k in scroll._EDIT_CLASSES},
                  "select":{"ListBox":"list.select","ComboBox":"control.select"},
                  "check":{"Button":"control.check"},"click":{"Button":"control.invoke"}}[goal]
        data=desktop._children(w,200)
        candidates=[{"child_hwnd":c["hwnd"],"action":by_class[scroll._class_hint(c["class_name"])]}
                    for c in data.get("controls",[]) if c["visible"] and c["enabled"]
                    and scroll._class_hint(c["class_name"]) in by_class]
        if not candidates:
            return {**_stop("NO_NATIVE_CANDIDATE"),"inspect":"bcu_control_capabilities"}
        return {**base,"next":"bcu_window_support","candidates":candidates,
                "preview":"bcu_text_preview" if goal=="append" else "bcu_window_preview",
                "requires_preview":True,"requires_explicit_target":True,"truncated":data["truncated"]}
    if goal in ("scroll.up", "scroll.down"):
        if kind in ("browser", "after_effects", "photoshop", "eagle"):
            return _handoff(kind, goal)
        if kind != "win32":
            return _stop("UNSUPPORTED_WINDOW_GOAL")
        data = desktop._children(w, 200)
        if not data.get("ok"):
            return _stop(data.get("error", "INSPECTION_FAILED"))
        ids = [c["hwnd"] for c in data["controls"] if c["visible"] and c["enabled"]
               and scroll._class_hint(c["class_name"]) in scroll._USER_CLASSES]
        if not ids:
            return _stop("NO_NATIVE_SCROLL_CANDIDATE")
        return {**base, "next": "bcu_inspect_controls" if len(ids) != 1 or data["truncated"]
                else "bcu_window_preview", "candidate_hwnds": ids, "truncated": data["truncated"],
                "action": goal, "enabled": goal in live.enabled(), "requires_preview": True}
    if goal in ("", "inspect", "live"):
        if kind == "explorer":
            return {**base, "next": "bcu_explorer_status"}
        if kind in ("qt","wpf"):
            return {**base,"next":"bcu_"+kind+"_capabilities","requires_matching_rule":True}
        if kind=="electron":
            return {**base,"next":"bcu_electron_capabilities","requires_matching_rule":True}
        if chromium and kind=="win32":
            return {**base,"next":"bcu_control_capabilities","opt_in_provider_required":True}
        if kind == "win32":
            return {**base, "next": "bcu_window_support", "metadata_fallback": "bcu_uia_tree"}
        return _unbound(kind, "live")
    return _stop("UNSUPPORTED_WINDOW_GOAL")


def _handoff(kind, goal):
    route = app_route(kind)
    return {**_pick(kind, goal), "next": "host_handoff", "interface": route["interface"],
            "probe": route["probe"], "availability": "check_host", "verify_target_again": True}


def _unbound(kind, goal):
    base = _pick(kind, goal)
    if kind=="photoshop" and goal=="file":
        return ({**base, "next":"bcu_psd_inspect"} if os.getenv("BCU_PSD_ROOT")
                else _stop("ADAPTER_DISABLED"))
    if kind in ("browser", "after_effects", "photoshop", "eagle") and goal in ("live", "inspect"):
        return _handoff(kind, goal)
    if kind == "blender" and goal == "live":
        return {**base, "next": "host_handoff", "availability": "check_host",
                **app_route(kind)["live_project"], "verify_target_again": True}
    routes = {
        ("excel", "create"): ("bcu_excel_create", ("BCU_EXCEL_ROOT",)),
        ("comfyui", "copy"): ("bcu_comfy_json", ("BCU_COMFY_ROOT",)),
        ("blender", "inspect"): ("bcu_blender_inspect", ("BCU_BLENDER_EXE", "BCU_BLENDER_ROOT")),
        ("blender", "move"): ("bcu_blender_location", ("BCU_BLENDER_EXE", "BCU_BLENDER_ROOT")),
        ("vscode", "diagnose"): ("bcu_vscode_diagnostics", ("BCU_VSCODE_EXE",)),
        ("vscode", "live"): ("bcu_vscode_snapshot", ("BCU_VSCODE_SNAPSHOT",)),
    }
    if (kind, goal) in routes:
        tool, options = routes[kind, goal]
        missing = [key for key in options if not os.getenv(key)]
        if missing:
            return {**_stop("ADAPTER_DISABLED"), "missing": missing}
        return {**base, "next": tool}
    if (kind == "explorer" and goal in ("live", "inspect", "refresh", "select","tabs")) or (
            kind in ("win32","qt","wpf","electron","notepad++") and goal in ("live", "inspect", "scroll.up", "scroll.down","click","check","select","append","reveal")):
        return {**base, "next": "bcu_list_windows", "then": "bcu_bind"}
    return _stop("NO_SUPPORTED_PATH")


def recommend(app, goal, binding):
    if binding:
        return desktop._with_binding(binding, lambda w: _window(w, app, goal))
    if app == "system" and goal in SYSTEM:
        return {**_pick(app, goal), "next": "bcu_system_read", "action": SYSTEM[goal]}
    kind = app_route(app).get("app")
    return _unbound(kind, goal)
