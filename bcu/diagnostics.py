"""Make role availability, permissions and actual application state separate."""
from __future__ import annotations

from collections import Counter
import os

from . import catalog,desktop,inventory,live,support,text,uia
from .apps import app_route
from .policy import denied
from .viewport_rules import candidate_host


def summarize(tree):
    if not tree.get("ok"):
        return {"ok":False,"error":tree.get("error","UIA_UNAVAILABLE")}
    nodes=tree.get("nodes",[])
    visible=[n for n in nodes if n.get("enabled") is True and n.get("offscreen") is False]
    patterns=Counter()
    for node in visible:
        if node.get("can_invoke"): patterns["invoke"]+=1
        if node.get("can_expand"): patterns["expand"]+=1
        if node.get("can_toggle"): patterns["toggle"]+=1
        if node.get("can_scroll"): patterns["scroll"]+=1
        if node.get("can_select_item"): patterns["select_item"]+=1
        if node.get("role")=="Edit" and node.get("can_value"): patterns["edit_value"]+=1
        if node.get("can_text"): patterns["text_read_pattern"]+=1
    return {"ok":True,"total":len(nodes),"visible_enabled":len(visible),
            "frameworks":dict(Counter(n["framework"] for n in nodes)),
            "roles":dict(Counter(n["role"] for n in visible)),
            "visible_patterns":dict(patterns),"truncated":bool(tree.get("truncated")),
            "skipped":int(tree.get("skipped",0))}


def diagnose(binding, limit, rule_counts):
    if not desktop._integer(limit,1,160):
        return denied("INVALID_LIMIT")
    def check(w):
        import win32gui
        if w.executable.casefold() in text._SENSITIVE or w.class_name.casefold() in text._RESTRICTED_CLASSES:
            return denied("SENSITIVE_TARGET")
        kind=support.family(w)
        backend=catalog.backend(w,kind)
        out=dict(ok=True,app=kind,backend=backend,read_only=True,candidate_only=True,
                 foreground_fallback=False,verified_actions=[],captured=False,
                 reads_text=False,requires_preview=True)
        if inventory.is_helper(w.hwnd,w.class_name) or kind=="explorer" and not live._folder(w):
            return dict(out,next=None,reason="HELPER_WINDOW")
        if win32gui.IsIconic(w.hwnd):
            return dict(out,next=None,reason="WINDOW_MINIMIZED")
        before=win32gui.GetForegroundWindow()
        structure=support._collect(w,rule_counts,limit)
        if not structure.get("ok"):
            return structure
        tree=summarize(uia._read(w,limit))
        after=win32gui.GetForegroundWindow()
        if before!=w.hwnd and after==w.hwnd:
            return denied("TARGET_BECAME_FOREGROUND")
        out.update(background=live._background(w),observed_foreground_change=before!=after,
                   uia=tree,native_candidate_count=len(structure["controls"]),
                   next=structure.get("next"),reason=structure.get("reason"))
        for k in ("rules_declared","requires_matching_rule","provider_rules_declared"):
            if k in structure: out[k]=structure[k]
        if tree.get("visible_patterns",{}).get("scroll") and candidate_host(w,backend):
            out["scroll_candidate"]={"inspect":"bcu_viewport_capabilities","requires_matching_rule":True,
                "rules_declared":rule_counts.get("viewport"),"enabled":"viewport.scroll" in live.enabled()}
        if not tree.get("ok") and not out["native_candidate_count"] and out["next"]=="bcu_control_capabilities":
            out.update(next=None,reason=tree["error"])
        return out
    return desktop._with_binding(binding,check)


def sessions(app, read):
    """Only expose sessions for one catalog product. Never guess the current player."""
    try:
        if not isinstance(app,str) or len(app)>128:
            return denied("EXPECTED_APP")
        key=app_route(app)["app"]
        product=catalog.BY_ID[key]
    except (KeyError,ValueError):
        return denied("EXPECTED_APP")
    images={s.casefold()+".exe" for s in product.images}
    # Browser families contain multiple different applications and background tabs.
    if key=="browser":
        exact=catalog.browser_image(app)
        if not exact: return denied("SPECIFY_BROWSER")
        images={exact}
    audio=read("audio.sessions",{})
    rows=[]
    if audio.get("ok"):
        for row in audio.get("sessions",[]):
            name=str(row.get("app") or "").casefold()
            if name=="chatgpt.exe":
                match=catalog.from_process(name,row.get("pid"))
                if not match or match.key!=key:
                    continue
            elif name not in images:
                continue
            rows.append({k:row[k] for k in ("session","app","state","pid","percent","muted","writable","multi_process") if k in row})
    eligible=[row for row in rows if row.get("writable") and not row.get("multi_process")]
    complete=audio.get("ok") is True and type(audio.get("skipped",0)) is int and audio.get("skipped",0)==0
    result=dict(ok=bool(audio.get("ok")),app=key,read_only=True,audio_sessions=rows,
                target_session=eligible[0]["session"] if complete and len(eligible)==1 and len(rows)==1 else None,
                media_source=None,media_match_count=0,global_fallback=False)
    if not audio.get("ok"): result.update(audio_error="AUDIO_UNAVAILABLE")
    elif not complete: result.update(audio_error="INCOMPLETE_AUDIO_INVENTORY")
    if product.media:
        media=read("media.status",{})
        result["media_available"]=bool(media.get("ok"))
        matches=[s for s in media.get("apps",[]) if type(s) is str and s.casefold() in images]
        result.update(media_match_count=len(matches),media_source=matches[0] if len(matches)==1 else None)
        if not matches: result["media_reason"]="NO_EXACT_MEDIA_SOURCE"
        elif len(matches)>1: result["media_reason"]="AMBIGUOUS_MEDIA_SOURCE"
    return result
