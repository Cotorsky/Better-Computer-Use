"""Choose a constrained path from the actual bound process and a requested task."""
from .apps import app_route
from . import desktop, live
from .policy import denied
import os

SYSTEM = {"volume": "volume.get", "audio": "audio.sessions", "media": "media.status",
          "brightness": "brightness.list", "input": "input.list", "wifi": "wifi.list"}


def _pick(adapter, goal):
    return {"ok": True, "app": adapter, "goal": goal, "foreground_fallback": False}


def _stop(reason):
    return {**denied(reason), "foreground_fallback": False, "next": None}


def _window(w, app, goal):
    try:
        kind = app_route(w.executable)["app"]
    except ValueError:
        kind = "win32"
    if kind == "explorer" and not live._folder(w):
        return _stop("NOT_A_FOLDER_WINDOW")
    if app != "all" and app_route(app)["app"] != kind:
        return _stop("BOUND_APP_MISMATCH")
    base = _pick(kind, goal)
    if goal in ("refresh", "select"):
        if kind != "explorer":
            return _stop("UNSUPPORTED_WINDOW_GOAL")
        action = "explorer." + goal
        return {**base, "next": "bcu_explorer_status", "preview": "bcu_window_preview",
                "action": action, "enabled": action in live.enabled()}
    if goal in ("scroll.up", "scroll.down"):
        if kind in ("browser", "after_effects", "photoshop", "eagle"):
            return _handoff(kind, goal)
        if kind != "win32":
            return _stop("UNSUPPORTED_WINDOW_GOAL")
        data = desktop._children(w, 200)
        if not data.get("ok"):
            return _stop(data.get("error", "INSPECTION_FAILED"))
        ids = [c["hwnd"] for c in data["controls"] if c["visible"] and c["enabled"]
               and c["class_name"] in ("Edit", "ListBox")]
        if not ids:
            return _stop("NO_NATIVE_SCROLL_CANDIDATE")
        return {**base, "next": "bcu_inspect_controls" if len(ids) != 1 or data["truncated"]
                else "bcu_window_preview", "candidate_hwnds": ids, "truncated": data["truncated"],
                "action": goal, "enabled": goal in live.enabled(), "requires_preview": True}
    if goal in ("", "inspect", "live"):
        if kind == "explorer":
            return {**base, "next": "bcu_explorer_status"}
        if kind == "win32":
            return {**base, "next": "bcu_inspect_controls", "metadata_fallback": "bcu_uia_tree"}
        return _unbound(kind, "live")
    return _stop("UNSUPPORTED_WINDOW_GOAL")


def _handoff(kind, goal):
    route = app_route(kind)
    return {**_pick(kind, goal), "next": "host_handoff", "interface": route["interface"],
            "probe": route["probe"], "availability": "check_host", "verify_target_again": True}


def _unbound(kind, goal):
    base = _pick(kind, goal)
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
    if (kind == "explorer" and goal in ("live", "inspect", "refresh", "select")) or (
            kind == "win32" and goal in ("live", "inspect", "scroll.up", "scroll.down")):
        return {**base, "next": "bcu_list_windows", "then": "bcu_bind"}
    return _stop("NO_SUPPORTED_PATH")


def recommend(app, goal, binding):
    if binding:
        return desktop._with_binding(binding, lambda w: _window(w, app, goal))
    if app == "system" and goal in SYSTEM:
        return {**_pick(app, goal), "next": "bcu_system_read", "action": SYSTEM[goal]}
    kind = app_route(app).get("app")
    return _unbound(kind, goal)
