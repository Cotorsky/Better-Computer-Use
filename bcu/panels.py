"""Anonymous, read-only panel maps for third-party desktop windows.

Discovering a role, an available pattern or a matching rule never creates a plan.
No title, content, control label, identifier, selector, geometry or path is returned.
"""
from __future__ import annotations

from collections import Counter
import ctypes as ct
import json
from pathlib import Path, PureWindowsPath
import subprocess

from . import catalog, desktop, live, scroll, text, viewport, viewport_rules
from .control_native import NativeControls
from .policy import denied
from .target_lock import TargetLockError, target_lock

# Only public product IDs, never a guess based on human aliases or title text.
_PRODUCTS = frozenset({
    "qq", "wechat", "cloudmusic", "qqlive", "bilibili", "baidunetdisk", "quarkdrive",
    "clashverge", "mipc", "pikpak", "qoder", "discord", "lmstudio", "teams", "meeting",
    "svp", "potplayer", "spotify", "qbittorrent", "obs", "pureref",
})
_SURFACES = {
    "List": "list", "Tree": "tree", "DataGrid": "grid", "Table": "table",
    "ToolBar": "toolbar", "MenuBar": "menubar", "Tab": "tabs", "Document": "document",
}
_FRAMEWORKS = {"WPF", "Win32", "WinForm", "WinUI", "XAML", "Chrome", "Chromium", "DirectUI",
               "Qt", "Qt5", "Qt6", "MSAA", "Other"}
_PATTERNS = ("scroll", "edit", "select", "invoke", "expand", "toggle")
_COMMON = dict(read_only=True, candidate_only=True, reads_text=False, captured=False,
               write_attempted=False, foreground_fallback=False, grants_permissions=False)
_REASONS = {
    "SENSITIVE_WINDOW", "FOCUSED_ELEMENT", "PANEL_TREE_UNAVAILABLE", "PANEL_TREE_INVALID",
    "PANEL_TREE_TIMEOUT", "TARGET_CHANGED", "TARGET_IN_FOREGROUND", "TARGET_FOCUS_CHANGED",
    "TARGET_LOCK_UNAVAILABLE", "TARGET_BUSY", "TARGET_ABANDONED", "TARGET_LOCK_RELEASE_FAILED",
    "FOCUS_MONITOR_UNAVAILABLE", "EVENT_OWNER_UNAVAILABLE", "FOREGROUND_CHANGED",
    "NO_ACTIVE_DESKTOP", "WINDOW_STATE_CHANGED", "PROTECTION_UNKNOWN", "CAPTURE_PROTECTED",
    "FOCUS_GUARD", "VIEWPORT_GUARD_FAILED", "VIEWPORT_FOREGROUND_CHANGED", "FOCUS_SCOPE_CHANGED",
    "USE_APP_SPECIFIC_ROUTE",
}
_Stop = scroll._Stop


def supports_image(executable):
    """Metadata discovery only. No aliases, title matching or authority."""
    profile=catalog.from_image(executable)
    return profile is not None and profile.key in _PRODUCTS


def _error(code):
    return {**denied(code if code in _REASONS else "PANEL_MAP_UNAVAILABLE"), **_COMMON}


def _slot(w):
    """Only classify the original top-level HWND. Never restore, show or activate it."""
    import win32gui as gui
    import win32process
    if not gui.IsWindowVisible(w.hwnd) or gui.GetAncestor(w.hwnd, 2) != w.hwnd:
        return "hidden"
    if w.class_name in catalog.HELPER_CLASSES:
        return "helper"
    if gui.IsIconic(w.hwnd):
        return "minimized"
    if not gui.IsWindowEnabled(w.hwnd):
        return "disabled"
    fg = gui.GetForegroundWindow()
    if not fg:
        return "no_foreground"
    if fg == w.hwnd:
        return "foreground"
    fg_owner = gui.GetAncestor(fg, 3)
    if not fg_owner:
        return "unknown_owner"
    for other in {fg, fg_owner}:
        _, pid = win32process.GetWindowThreadProcessId(other)
        if not pid:
            return "unknown_owner"
        if pid == w.pid:
            return "same_app_foreground"
    if gui.GetWindow(w.hwnd, 4):  # GW_OWNER
        return "owned_popup"
    if gui.GetWindowLong(w.hwnd, -20) & (0x08000000 | 0x80):  # no-activate / tool window
        return "helper"
    l, t, r, b = gui.GetWindowRect(w.hwnd)
    if r-l < 100 or b-t < 60:
        return "small_surface"
    return _display_state(w.hwnd)


def _display_state(hwnd):
    """A hidden virtual-desktop or protected surface is not a candidate."""
    cloaked, affinity = ct.c_uint32(), ct.c_uint32()
    query=ct.WinDLL("dwmapi").DwmGetWindowAttribute
    query.argtypes=[ct.c_void_p,ct.c_uint,ct.c_void_p,ct.c_uint]
    query.restype=ct.c_long
    if query(hwnd,14,ct.byref(cloaked),ct.sizeof(cloaked)):
        return "display_unknown"
    if cloaked.value:
        return "cloaked"
    protect=ct.WinDLL("user32").GetWindowDisplayAffinity
    protect.argtypes=[ct.c_void_p,ct.c_void_p]
    protect.restype=ct.c_int
    if not protect(hwnd,ct.byref(affinity)):
        raise _Stop("PROTECTION_UNKNOWN")
    if affinity.value:
        raise _Stop("CAPTURE_PROTECTED")
    return "background"


def _read(w, limit):
    import win32api
    ps=Path(win32api.GetSystemDirectory())/"WindowsPowerShell/v1.0/powershell.exe"
    script = Path(__file__).with_suffix(".ps1").read_text(encoding="ascii") + """
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
$r=[Console]::In.ReadToEnd() | ConvertFrom-Json
$map=Get-PanelMap $r.hwnd $r.pid $r.limit
[Console]::Write(($map|ConvertTo-Json -Compress -Depth 6))
"""
    try:
        p=subprocess.run([str(ps),"-NoLogo","-NoProfile","-NonInteractive","-MTA","-Command",script],
            input=json.dumps(dict(hwnd=w.hwnd,pid=w.pid,limit=limit)).encode("ascii"),
            timeout=6, capture_output=True,check=True,creationflags=subprocess.CREATE_NO_WINDOW)
        if len(p.stdout)>65536:
            raise _Stop("PANEL_TREE_INVALID")
        return json.loads(p.stdout.decode("utf-8-sig"))
    except subprocess.TimeoutExpired:
        raise _Stop("PANEL_TREE_TIMEOUT") from None
    except (ValueError,OSError,subprocess.SubprocessError):
        raise _Stop("PANEL_TREE_UNAVAILABLE") from None


def _summarize(report,limit):
    """Each pattern belongs to its nearest containing region. Never double count nested rows."""
    if type(report) is not dict:
        raise _Stop("PANEL_TREE_INVALID")
    if report.get("ok") is not True:
        raise _Stop(report["error"] if report.get("error") in ("FOCUSED_ELEMENT","SENSITIVE_WINDOW")
                    else "PANEL_TREE_UNAVAILABLE")
    rows=report.get("rows")
    if (type(rows) is not list or not 1<=len(rows)<=limit
            or type(report.get("truncated")) is not bool
            or any(not desktop._integer(report.get(k),0,limit) for k in ("inaccessible","foreign"))):
        raise _Stop("PANEL_TREE_INVALID")
    frameworks=Counter()
    totals=Counter()
    regions=[]
    owners=[]
    for i,row in enumerate(rows):
        if (type(row) is not dict or not desktop._integer(row.get("parent"),0 if i else -1,i-1)
                or type(row.get("role")) is not str or type(row.get("framework")) is not str
                or any(type(row.get(k)) is not bool for k in ("visible",*_PATTERNS))):
            raise _Stop("PANEL_TREE_INVALID")
        owner=owners[row["parent"]] if i else None
        if row["visible"]:
            fw=row["framework"]
            frameworks[fw if fw in _FRAMEWORKS else "Other"]+=1
            role=row["role"]
            group=_SURFACES.get(role)
            if not group and row["scroll"] and role in ("Pane","Group","Custom"):
                group="scroll_area"
            if group or owner is None:
                owner=len(regions)
                regions.append(dict(kind=group or "surface",patterns=Counter()))
            for key in _PATTERNS:
                if row[key] and (key!="edit" or role=="Edit"):
                    regions[owner]["patterns"][key]+=1
                    totals[key]+=1
        owners.append(owner)
    panels=[{"kind":item["kind"],"patterns":dict(item["patterns"])} for item in regions
            if item["patterns"] or item["kind"]!="surface"]
    return dict(visible_enabled=sum(frameworks.values()),frameworks=dict(frameworks),
                visible_patterns=dict(totals),panels=panels,
                truncated=report["truncated"],inaccessible=report["inaccessible"],foreign=report["foreign"])


def _scroll_report(root,report):
    """Summarize the native inventory only. No selector, hash, direction or control text escapes."""
    if report.get("ok") is not True:
        code=report.get("error")
        if code in _REASONS:
            raise _Stop(code)
        return dict(checked=True,reason=code if code in {
            "BROWSER_OR_RESTRICTED_HOST","UNVERIFIED_EXECUTABLE","MISSING_VERSION_RESOURCE",
            "TOO_MANY_VIEWPORTS","VIEWPORT_TIMEOUT","VIEWPORT_BUSY","LOCAL_FIXED_DRIVE_REQUIRED"
        } else "VIEWPORT_UNAVAILABLE")
    if (report.get("auto_focus") is not False or report.get("write_attempted") is not False
            or report.get("window_class")!=root["window_class"] or report.get("truncated") is not False
            or not desktop._integer(report.get("skipped"),0,256)
            or type(report.get("nodes")) is not list or len(report["nodes"])>256):
        return dict(checked=True,reason="INCOMPLETE_OR_UNSAFE_VIEWPORT_MAP")
    rules=None
    try:
        rules=viewport_rules.load_rules()[0]
    except _Stop:
        pass
    allowed="viewport.scroll" in live.enabled()
    eligible=matched=0
    reasons=Counter()
    for node in report["nodes"]:
        if node["eligible"] and node["unique"]:
            eligible+=1
            if rules is not None and any(
                PureWindowsPath(rule["executable"])==PureWindowsPath(root["image"])
                and rule["window_class"]==root["window_class"]
                and rule["exe_sha256"]==report["exe_sha256"]
                and rule["framework"]==node["framework"] and rule["role"]==node["role"]
                and rule["selector"]==node["selector"] for rule in rules.values()):
                matched+=1
        else:
            why=node.get("reason")
            reasons[why if why in viewport._ERRORS else "NOT_ELIGIBLE"]+=1
    reason=("NO_VERIFIED_VIEWPORT" if not eligible else
            "INVALID_VIEWPORT_RULES" if rules is None else
            "VIEWPORT_RULE_REQUIRED" if not matched else
            "VIEWPORT_ACTION_DISABLED" if not allowed else "PREVIEW_REQUIRED")
    return dict(checked=True,reason=reason,eligible=eligible,matching_rules=matched,
                action_enabled=allowed,skipped=report["skipped"],blocked=dict(reasons))


def _map(w,product,limit):
    app=product.key
    backend=catalog.backend(w,app)
    status=_slot(w)
    result=dict(ok=True,app=app,window_state=status,**_COMMON)
    if status!="background":
        return dict(result,inspected=False)
    d=NativeControls()
    root=d.root(w.hwnd,w.pid)
    with d.watch(w.pid,w.hwnd) as check:
        def confirm():
            check()
            if d.foreground_changes or d.concurrency.get("external_foreground_switches"):
                raise _Stop("FOREGROUND_CHANGED")
            if _slot(w)!="background" or d.root(w.hwnd,w.pid)!=root:
                raise _Stop("WINDOW_STATE_CHANGED")
        confirm()
        # Chromium can expose a nearly empty tree on its first inspection.
        # Query native ScrollPattern availability first, without issuing a step.
        # The subsequent role traversal uses no provider control actions.
        view=dict(checked=False,reason="UNSUPPORTED_VIEWPORT_ROOT")
        if viewport_rules.candidate_host(w,backend):
            view=_scroll_report(root,viewport.inspect_viewport(w.hwnd,w.pid,limit))
            confirm()
        info=_summarize(_read(w,limit),limit)
        confirm()
        if not info["visible_patterns"].get("scroll"):
            if view.get("eligible"):
                view=dict(checked=True,reason="INCONSISTENT_PANEL_MAP")
            elif not view["checked"]:
                view["reason"]="NO_SCROLL_HINT"
    if d.foreground_changes or d.concurrency.get("external_foreground_switches"):
        raise _Stop("FOREGROUND_CHANGED")
    info["partial"]=bool(info["truncated"] or info["inaccessible"] or info["foreign"])
    return dict(result,inspected=True,**info,viewport=view)


def inspect_panels(binding,limit=160):
    """Inspect one known desktop app. Does not restore, select, focus or submit anything."""
    if not desktop._integer(limit,1,160):
        return denied("INVALID_LIMIT")

    def inspect(w):
        # No product-version lookup or UIA probing for host, browser or unknown programs.
        if not supports_image(w.executable):
            return _error("USE_APP_SPECIFIC_ROUTE")
        if w.executable.casefold() in text._SENSITIVE or w.class_name.casefold() in text._RESTRICTED_CLASSES:
            return _error("SENSITIVE_WINDOW")
        try:
            with target_lock(w.pid):
                return _map(w,catalog.from_image(w.executable),limit)
        except TargetLockError as err:
            return _error(err.code)
        except _Stop as err:
            return _error(str(err))
        except Exception:
            return _error("PANEL_MAP_UNAVAILABLE")
    return desktop._with_binding(binding,inspect)
