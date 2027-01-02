"""Scoped operations on an existing window. No general mouse, key, or message RPC."""
from __future__ import annotations

from dataclasses import dataclass
from copy import deepcopy
import os
import secrets
import threading
import time

from . import desktop, widgets, listview, editor, owner_rules, catalog, codex_input
from .policy import denied
from .wpf_rules import WPF_ACTIONS, valid_wpf
from .thirdparty_rules import QT_ACTIONS, valid_qt

ELECTRON_ACTIONS = {"electron.append","electron.scroll"}
CHROMIUM_ACTIONS = frozenset({"chromium.append","chromium.scroll","chromium.expand","chromium.select"})
RICH_ACTIONS = frozenset({"rich.append","rich.select"})
NEW_ACTIONS = CHROMIUM_ACTIONS | RICH_ACTIONS | owner_rules.ACTIONS | {"viewport.scroll"}
EXTENDED = ({"text.append", "list.select", "control.check", "control.select", "control.invoke"} | QT_ACTIONS | ELECTRON_ACTIONS | WPF_ACTIONS
            | widgets.ACTIONS | editor.ACTIONS | listview.ACTIONS | NEW_ACTIONS | codex_input.ACTIONS)
ACTIONS = {"explorer.refresh", "explorer.select", "scroll.up", "scroll.down"} | EXTENDED


def enabled():
    return sorted(ACTIONS.intersection(x.strip() for x in
                  os.getenv("BCU_WINDOW_ACTIONS", "").split(",")))


def _folder(window):
    return window.executable.casefold() == "explorer.exe" and window.class_name == "CabinetWClass"


def _background(window):
    import win32gui
    import win32process
    try:
        fg = win32gui.GetForegroundWindow()
        return bool(fg and window.pid != win32process.GetWindowThreadProcessId(fg)[1])
    except Exception:
        return False


def _topology(window):
    """Count native tab containers only. Visibility cannot identify the active tab."""
    import win32gui as gui
    import win32process
    tabs, views = [], []

    def visit(child, _):
        kind = gui.GetClassName(child)
        if (kind in ("ShellTabWindowClass", "SHELLDLL_DefView")
                and win32process.GetWindowThreadProcessId(child)[1] == window.pid):
            (tabs if kind == "ShellTabWindowClass" else views).append(child)
        return True

    try:
        gui.EnumChildWindows(window.hwnd, visit, None)
        return {"tab_containers": len(tabs), "shell_views": len(views),
                "minimized": bool(gui.IsIconic(window.hwnd)),
                "selection_known": False, "actionable": False}
    except Exception:
        return {}


def tabs(binding, folder=""):
    def read(window):
        if not _folder(window):
            return denied("EXPECTED_EXPLORER_FOLDER")
        from .explorer import explorer_tabs
        return explorer_tabs(window.hwnd, window.pid, folder=folder)
    return desktop._with_binding(binding, read)


def status(binding, tab_id=0):
    def read(window):
        if not _folder(window):
            return denied("EXPECTED_EXPLORER_FOLDER")
        from .explorer import explorer_action
        result = dict(explorer_action(window.hwnd, window.pid, **({"tab_id":tab_id} if tab_id else {})))
        result.pop("state_token", None)
        if result.get("error") == "AMBIGUOUS_OR_UNSUPPORTED_TABS":
            result.update(_topology(window))
        return result
    return desktop._with_binding(binding, read)


@dataclass(frozen=True)
class _Plan:
    binding: str
    action: str
    params: dict
    guard: object
    expires: float


def _validate(action, params):
    if not isinstance(action, str) or action not in ACTIONS or type(params) is not dict:
        return False
    if action in codex_input.ACTIONS:
        return codex_input.valid(action,params)
    if action in widgets.ACTIONS:
        return widgets.valid(action,params)
    if action in editor.ACTIONS:
        return editor.valid(action,params)
    if action in listview.ACTIONS:
        return listview.valid(action,params)
    if action in QT_ACTIONS:
        return valid_qt(action,params)
    if action in WPF_ACTIONS:
        return valid_wpf(action,params)
    if action in ELECTRON_ACTIONS:
        from .electron_native import valid
        return valid(action,params)
    if action in CHROMIUM_ACTIONS:
        from .chromium import valid
        return valid(action,params)
    if action in RICH_ACTIONS:
        from .richtext import valid_rich
        return valid_rich(action,params)
    if action in owner_rules.ACTIONS:
        return owner_rules.valid(action,params)
    if action=="viewport.scroll":
        from .viewport import valid_viewport
        return valid_viewport(action,params)
    if action.startswith("explorer.") and "tab_id" in params:
        if not desktop._integer(params["tab_id"], 1, 0xffffffff):
            return False
        params = {k:v for k,v in params.items() if k!="tab_id"}
    if action in EXTENDED:
        if not desktop._integer(params.get("child_hwnd"), 1, 0xffffffff):
            return False
        fields=set(params)-{"child_hwnd"}
        if action=="control.invoke":
            return not fields
        if action=="control.check":
            return fields=={"checked"} and type(params["checked"]) is bool
        if action in ("list.select","control.select"):
            return fields=={"index"} and desktop._integer(params["index"],0,65534 if action=="list.select" else 999)
        return (fields=={"text"} and type(params["text"]) is str and 1<=len(params["text"])<=1024
                and not any(ord(c)<32 and c not in "\n\r\t" or 0xd800<=ord(c)<=0xdfff for c in params["text"]))
    if action == "explorer.refresh":
        return not params
    if action == "explorer.select":
        return (set(params) == {"item"} and isinstance(params["item"], str)
                and 0 < len(params["item"]) <= 255 and params["item"] not in (".", "..")
                and not any(c in '/\\:*?"<>|' or ord(c) < 32 for c in params["item"]))
    return (params.keys() in ({"child_hwnd"}, {"child_hwnd", "lines"})
            and desktop._integer(params["child_hwnd"], 1, (1 << 63) - 1)
            and desktop._integer(params.get("lines", 1), 1, 10))


def _dispatch(window, action, params, guard=None):
    # Several Codex conversations can each have a local server. Do not let
    # two of them validate/write the same target while another call is busy.
    from .target_lock import target_lock, TargetLockError
    try:
        with target_lock(window.pid):
            return _dispatch_locked(window, action, params, guard)
    except TargetLockError as exc:
        uncertain = guard is not None and exc.code == "TARGET_LOCK_RELEASE_FAILED"
        return {**denied(exc.code), "outcome_unknown": uncertain}


def _dispatch_locked(window, action, params, guard=None):
    if action in codex_input.ACTIONS:
        # Only the dedicated composer verifier can admit foreground writes.
        # It separately verifies the package, thread, label, tools and actual lane.
        return codex_input.transact(window,action,params,guard)
    if not _background(window):
        return denied("BACKGROUND_REQUIRED")
    from .support import family
    from .text import _SENSITIVE, _RESTRICTED_CLASSES
    if window.executable.casefold() in _SENSITIVE or window.class_name.casefold() in _RESTRICTED_CLASSES:
        return {**denied("SENSITIVE_TARGET"),"outcome_unknown":False}
    product=family(window)
    if product in ("codex","unverified_host"):
        return {**denied("HOST_WINDOW_READ_ONLY"),"outcome_unknown":False}
    kind=catalog.backend(window,product)
    web=window.class_name.startswith("Chrome_WidgetWin_")
    # Apply the same product boundary even if a caller bypasses the route advice.
    if (kind in ("helper","inspect_only","browser","after_effects","photoshop","eagle",
                 "excel","vscode","blender","comfyui") or
            (kind=="explorer")!=action.startswith("explorer.") or
            (kind=="notepad++")!=(action in editor.ACTIONS) or
            (action in QT_ACTIONS and kind!="qt") or
            (action in WPF_ACTIONS and kind!="wpf") or
            (action in ELECTRON_ACTIONS and kind!="electron") or
            (action=="chromium.select" and product!="win32") or
            (action in widgets.ACTIONS and not (kind in ("qt","electron","chromium")
                                              or kind=="win32" and web))):
        return {**denied("USE_APP_SPECIFIC_ROUTE"),"outcome_unknown":False}
    if action=="viewport.scroll":
        from .viewport_rules import candidate_host
        if not candidate_host(window,kind):
            return {**denied("USE_APP_SPECIFIC_ROUTE"),"outcome_unknown":False}
        from .viewport import viewport_action
        return viewport_action(window,action,params,guard)
    if action in CHROMIUM_ACTIONS:
        if not web or kind not in ("chromium","win32"):
            return {**denied("USE_APP_SPECIFIC_ROUTE"),"outcome_unknown":False}
        from .chromium import chromium_action
        return chromium_action(window,action,params,guard)
    if action in owner_rules.ACTIONS:
        if web or kind not in ("owner_only","win32"):
            return {**denied("USE_APP_SPECIFIC_ROUTE"),"outcome_unknown":False}
        from .ownerdraw import owner_action
        return owner_action(window,action,params,guard)
    if action in RICH_ACTIONS:
        if web or kind not in ("win32","owner_only"):
            return {**denied("USE_APP_SPECIFIC_ROUTE"),"outcome_unknown":False}
        from .richtext import rich_action
        return rich_action(window,action,params,guard)
    # A caller cannot bypass the chosen application route by feeding a child
    # handle directly to a generic Edit/ListBox/WM_COMMAND operation.
    if action in {"scroll.up","scroll.down","text.append","list.select","report.reveal",
                  "control.check","control.select","control.invoke"}:
        if kind != "win32" or web:
            return {**denied("USE_APP_SPECIFIC_ROUTE"),"outcome_unknown": False}
    if action in widgets.ACTIONS:
        return widgets.widget_action(window, action, params, guard)
    if action in editor.ACTIONS:
        return editor.editor_action(window,action,params,guard)
    if action in listview.ACTIONS:
        return listview.reveal(window,params,guard)
    if action in QT_ACTIONS:
        from .thirdparty import qt_action
        return qt_action(window,action,params,guard)
    if action in WPF_ACTIONS:
        from .wpf import wpf_action
        return wpf_action(window,action,params,guard)
    if action in ELECTRON_ACTIONS:
        from .electron_native import electron_action
        return electron_action(window,action,params,guard)
    if action in ("text.append","list.select"):
        from .text import text_action
        return text_action(window.hwnd, window.pid, action.split(".")[1], **params,
                           apply=guard is not None, expected=guard)
    if action.startswith("control."):
        from .control import control_action
        return control_action(window.hwnd, window.pid, action, **params,
                              apply=guard is not None, expected=guard)
    if action.startswith("explorer."):
        if not _folder(window):
            return denied("EXPECTED_EXPLORER_FOLDER")
        from .explorer import explorer_action
        return explorer_action(window.hwnd, window.pid, action.split(".")[1], **params,
                               apply=guard is not None, expected_state=guard or "")
    from .scroll import scroll_window
    return scroll_window(window.hwnd, window.pid, action=action.split(".")[1], **params,
                         apply=guard is not None, expected=guard)


class WindowPlans:
    """Within one server serialize UI actions. A failed apply always consumes its token."""
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.pending = {}
        self.lock = threading.Lock()

    def _forget(self, key):
        with self.lock:
            self.pending.pop(key, None)

    def release(self, binding):
        with self.lock:
            self.pending = {k:p for k,p in self.pending.items() if p.binding != binding}
            return desktop.release_window(binding)

    def preview(self, binding, action, params):
        if not _validate(action, params):
            return denied("INVALID_WINDOW_ACTION")
        if action in EXTENDED and action not in enabled():
            return denied("ACTION_DISABLED")
        params = deepcopy(params)
        with self.lock:
            if action in codex_input.ACTIONS:
                # One conversation may have multiple window bindings. Even a
                # refused re-preview supersedes older intent for that thread.
                self.pending={k:p for k,p in self.pending.items()
                              if p.action not in codex_input.ACTIONS or
                              p.params["thread_id"]!=params["thread_id"]}
            result = dict(desktop._with_binding(binding, lambda w: _dispatch(w, action, params)))
            guard = result.pop("state_token" if action.startswith("explorer.") else "guard", None)
            result.pop("expires_in", None)  # Only the outer plan TTL applies to the client.
            if not result.get("ok"):
                return result
            if result.get("authorized") is False:
                return dict(ok=True, action=action, preview=result, enabled=False)
            if not guard:
                return denied("MISSING_TARGET_GUARD")
            response = dict(ok=True, action=action, preview=result, enabled=action in enabled())
            if response["enabled"]:
                now = self.clock()
                self.pending = {k: p for k, p in self.pending.items()
                                if p.expires > now and p.binding != binding}
                if len(self.pending) >= 32:
                    return denied("TOO_MANY_PENDING_PLANS")
                key = secrets.token_urlsafe(24)
                self.pending[key] = _Plan(binding, action, params, deepcopy(guard), now + 30)
                # Release unsubmitted text even if the server stays idle.
                if "text" in params or "expect_text" in params:
                    timer = threading.Timer(30, self._forget, (key,))
                    timer.daemon = True
                    timer.start()
                response.update(plan=key, expires_in=30)
            return response

    def apply(self, token):
        with self.lock:
            p = self.pending.pop(token, None)
            if not p or self.clock() >= p.expires:
                return denied("INVALID_OR_EXPIRED_PLAN")
            if p.action not in enabled():
                return denied("ACTION_DISABLED")
            attempted = False

            def execute(window):
                nonlocal attempted
                if self.clock() >= p.expires:
                    return denied("INVALID_OR_EXPIRED_PLAN")
                guard=p.guard
                if p.action in codex_input.ACTIONS:
                    remaining=min(p.expires-self.clock(),desktop._remaining(p.binding))
                    if remaining<=0:
                        return denied("INVALID_OR_EXPIRED_PLAN")
                    guard=dict(guard,deadline=codex_input.tick_ms()+int(remaining*1000)-40)
                attempted = True
                return _dispatch(window, p.action, p.params, guard)
            try:
                result = dict(desktop._with_binding(p.binding, execute))
            except Exception:
                result = denied("WINDOW_OPERATION_FAILED")
            result.pop("state_token", None)
            result.pop("guard", None)
            if attempted and not result.get("ok"):
                result.setdefault("outcome_unknown", result.get("outcome") != "not_applied"
                                  and result.get("error") != "BACKGROUND_REQUIRED")
            return {**result, "action": p.action}
