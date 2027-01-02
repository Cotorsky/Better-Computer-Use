"""Choose a constrained path from the actual bound process and a requested task."""
from .apps import app_route
from . import desktop, live, scroll, catalog
from .policy import denied
from .support import family
from .viewport_rules import candidate_host
import os

SYSTEM = {"volume": "volume.get", "audio": "audio.sessions", "media": "media.status",
          "brightness": "brightness.list", "input": "input.list", "wifi": "wifi.list"}


def _pick(adapter, goal):
    return {"ok": True, "app": adapter, "goal": goal, "foreground_fallback": False}


def _stop(reason):
    return {**denied(reason), "foreground_fallback": False, "next": None}


def _window(w, app, goal):
    product = family(w)
    kind = catalog.backend(w,product)
    chromium = w.class_name.startswith("Chrome_WidgetWin_")
    if kind == "explorer" and not live._folder(w):
        return _stop("NOT_A_FOLDER_WINDOW")
    if app != "all" and app_route(app)["app"] != product:
        return _stop("BOUND_APP_MISMATCH")
    if product=="browser" and catalog.browser_image(app) not in (None,w.executable.casefold()):
        return _stop("BOUND_APP_MISMATCH")
    base = {**_pick(product, goal),"backend":kind}
    if kind=="helper":
        return _stop("HELPER_WINDOW")
    if product=="codex" and goal in ("draft","fill","append","edit","delete","submit","send",
                                      "codex.fill","codex.append","codex.edit","codex.delete","codex.submit"):
        operation=goal.removeprefix("codex.")
        if operation=="send": operation="submit"
        if operation=="draft":
            return {**base,"next":"bcu_codex_status","requires_unique_thread":True,"read_only":True}
        action="codex."+operation
        return {**base,"next":"bcu_codex_status","action":action,"enabled":action in live.enabled(),
                "preview":"bcu_codex_submit_preview" if operation=="submit" else "bcu_codex_draft_preview",
                "requires_preview":True,"requires_unique_thread":True,"explicit_send_required":operation=="submit"}
    if goal=="panels":
        from .panels import supports_image
        if not supports_image(w.executable):
            return _stop("USE_APP_SPECIFIC_ROUTE")
        return {**base,"next":"bcu_panel_map","read_only":True}
    if product=="everything" and goal=="search":
        return _unbound(product,goal)
    if product=="unverified_host":
        return {**_stop("HOST_IDENTITY_UNVERIFIED"),"inspect":"bcu_window_diagnose"}
    if goal in ("audio","media") and product in catalog.BY_ID:
        return _sessions(product,goal,w.executable)
    if product in catalog.BY_ID and catalog.BY_ID[product].family in catalog.EXTRA_FAMILIES:
        if goal in ("", "inspect", "live", "diagnose"):
            if product=="codex":
                return {**base,"next":"bcu_window_diagnose","read_only":True,
                        "composer_status":"bcu_codex_status","requires_unique_thread":True}
            from .panels import supports_image
            if supports_image(w.executable):
                base["panel_probe"]="bcu_panel_map"
            return {**base,"next":"bcu_window_diagnose","read_only":True}
    if kind=="inspect_only":
        return {**_stop("NO_VERIFIED_BACKGROUND_ACTION"),"inspect":"bcu_window_diagnose"}
    if goal=="viewport.scroll" and candidate_host(w,kind):
        return {**base,"next":"bcu_viewport_capabilities","action":"viewport.scroll",
                "enabled":"viewport.scroll" in live.enabled(),"requires_matching_rule":True,
                "requires_preview":True,"preview":"bcu_window_preview"}
    if kind=="chromium" or (kind=="win32" and chromium and goal in
                            ("append","scroll.up","scroll.down","expand","collapse","select")):
        if goal=="select" and product!="win32":
            return {**_stop("AUDITED_SAMPLE_ONLY"),"inspect":"bcu_window_diagnose"}
        action={"append":"chromium.append","expand":"chromium.expand","collapse":"chromium.expand","select":"chromium.select",
                "scroll.up":"chromium.scroll","scroll.down":"chromium.scroll"}.get(goal)
        if not action:
            return {**_stop("NO_VERIFIED_CHROMIUM_ACTION"),"inspect":"bcu_window_diagnose"}
        return {**base,"next":"bcu_chromium_capabilities","action":action,
                "requires_matching_rule":True,"enabled":action in live.enabled(),
                "audited_sample_only":action=="chromium.select",
                **({"scroll_probe":"bcu_viewport_capabilities"} if action=="chromium.scroll" and candidate_host(w,kind) else {}),
                "preview":"bcu_text_preview" if goal=="append" else "bcu_window_preview",
                "requires_preview":True}
    if not chromium and kind in ("owner_only","win32"):
        if goal in ("rich.select","rich.append","rich.find","rich.inspect"):
            return {**base,"next":"bcu_rich_status","action":goal,"requires_matching_rule":goal!="rich.inspect",
                    "requires_preview":goal in live.RICH_ACTIONS,
                    "then":"bcu_rich_find" if goal=="rich.find" else
                        "bcu_text_preview" if goal=="rich.append" else
                        "bcu_window_preview" if goal=="rich.select" else None}
        specific={"expand":"owner.expand","collapse":"owner.collapse","owner.select":"owner.select",
                  "owner.reveal":"owner.reveal","owner.scroll":"owner.scroll"}.get(goal)
        if kind=="owner_only" and not specific:
            specific={"select":"owner.select","reveal":"owner.reveal","scroll.up":"owner.scroll",
                      "scroll.down":"owner.scroll"}.get(goal)
        if specific:
            return {**base,"next":"bcu_window_support","action":specific,
                    "requires_matching_rule":True,"enabled":specific in live.enabled(),
                    "requires_preview":True,"requires_explicit_target":True}
        if kind=="owner_only":
            return {**_stop("NO_GENERIC_CUSTOM_WRITE"),"inspect":"bcu_window_diagnose"}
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
            return {**base,"next":"bcu_chromium_capabilities","requires_matching_rule":True,
                    **({"scroll_probe":"bcu_viewport_capabilities"} if candidate_host(w,kind) else {}),
                    "inspect":"bcu_window_diagnose"}
        if kind == "win32":
            return {**base, "next": "bcu_window_support", "metadata_fallback": "bcu_uia_tree"}
        return _unbound(kind, "live")
    return _stop("UNSUPPORTED_WINDOW_GOAL")


def _handoff(kind, goal):
    route = app_route(kind)
    return {**_pick(kind, goal), "next": "host_handoff", "interface": route["interface"],
            "probe": route["probe"], "availability": "check_host", "verify_target_again": True}


def _sessions(kind,goal,name):
    if goal=="media" and not catalog.BY_ID[kind].media:
        return _stop("NO_EXACT_PLAYER_ROUTE")
    return {**_pick(kind,goal),"next":"bcu_app_sessions","lookup":name,"read_only":True,
            **({"player_status":"bcu_media_status","player_preview":"bcu_media_preview"} if goal=="media" else {}),
            "global_fallback":False,"requires_unique_session":True}


def _unbound(kind, goal):
    base = _pick(kind, goal)
    if kind=="codex" and goal in ("draft","fill","append","edit","delete","submit","send",
                                  "codex.fill","codex.append","codex.edit","codex.delete","codex.submit"):
        return {**base,"next":"bcu_list_windows","then":"bcu_bind","inspect":"bcu_codex_status",
                "requires_explicit_target":True,"requires_unique_thread":True,
                "explicit_send_required":goal in ("submit","send","codex.submit")}
    if kind=="everything" and goal=="search":
        if not os.getenv("BCU_EVERYTHING_EXE"):
            return _stop("EVERYTHING_NOT_CONFIGURED")
        return {**base,"next":"bcu_everything_search","read_only":True}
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
    if kind in catalog.BY_ID and catalog.BY_ID[kind].family in catalog.EXTRA_FAMILIES:
        return {**base,"next":"bcu_list_windows","then":"bcu_bind","inspect":"bcu_window_diagnose",
                "requires_explicit_target":True}
    if kind=="win32" and goal in ("rich.append","rich.select","rich.inspect","rich.find","viewport.scroll",
                                  "expand","collapse","owner.select","owner.scroll","owner.reveal"):
        return {**base,"next":"bcu_list_windows","then":"bcu_bind"}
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
    if goal in ("audio","media") and kind in catalog.BY_ID:
        return _sessions(kind,goal,app)
    return _unbound(kind, goal)
