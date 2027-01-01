"""One native UIA vertical SmallIncrement or SmallDecrement on a pinned view."""

import hashlib
import json
import math
import os
from pathlib import Path, PureWindowsPath
import secrets
import subprocess
import sys
import threading

from . import viewport_rules as policy
from .control_native import NativeControls
from .policy import denied
from .scroll import _Stop, _process_birth
from .thirdparty import _monitor_result
from .viewport_rules import VIEWPORT_ACTIONS, valid_viewport

_GATE = threading.Lock()
_KEY = secrets.token_bytes(32)
_ERRORS = {
    "AUTO_FOCUS_UNSAFE","NO_RUNTIME_ID","SCROLL_PATTERN_MISSING","FOREIGN_OR_UNKNOWN_OWNER",
    "SENSITIVE_WINDOW","FOCUSED_ELEMENT","BAD_WINDOW","UNBOUND_ANCESTRY","TOO_MANY_VIEWPORTS",
    "AMBIGUOUS_VIEWPORT","MISSING_ANCHOR","UNAVAILABLE","NO_VERTICAL_SCROLL","UNKNOWN_SCROLL_STATE",
    "VIEWPORT_NOT_FOUND","VIEWPORT_NOT_ELIGIBLE","SCROLL_BOUNDARY","PREVIEW_STALE","VIEWPORT_CHANGED",
    "LAYOUT_OR_HORIZONTAL_CHANGE","SCROLL_READBACK_FAILED","FOCUS_GUARD","PROCESS_CHANGED",
    "READBACK_MISMATCH","EXECUTABLE_CHANGED","RULES_CHANGED","BAD_OPERATION","PROVIDER_REFUSED","FOCUS_SCOPE_CHANGED",
}


def _script():
    base = Path(__file__).parent
    guard, marker, _ = (base/"thirdparty_worker.ps1").read_text("ascii").partition("$lab = -not")
    if not marker or "class QtGuard" not in guard or "UnhookWinEvent" not in guard:
        raise _Stop("VIEWPORT_GUARD_UNAVAILABLE")
    guard = guard.replace("BcuQtLab","BcuViewportLab").replace("QtGuard","ViewportGuard")
    code = (base/"viewport.cs").read_text("ascii")
    return guard + "\nAdd-Type -TypeDefinition @'\n" + code + "\n'@\n" + (base/"viewport.ps1").read_text("ascii")


def _run(request):
    import win32api
    exe = Path(win32api.GetSystemDirectory())/"WindowsPowerShell/v1.0/powershell.exe"
    env = {k:v for k,v in os.environ.items() if not k.upper().startswith("VIEWPORT_LAB_")}
    data = subprocess.run([str(exe),"-NoProfile","-NonInteractive","-NoLogo","-MTA","-Command",_script()],
                          input=json.dumps(request,allow_nan=False).encode("ascii"),capture_output=True,
                          creationflags=subprocess.CREATE_NO_WINDOW,timeout=14,env=env,check=True)
    if len(data.stdout)>196608:
        raise _Stop("INVALID_VIEWPORT_RESULT")
    return json.loads(data.stdout.decode("utf-8-sig"))


def _hex(value):
    return type(value) is str and bool(policy.DIGEST.fullmatch(value))


def _percent(value):
    return type(value) in (int,float) and math.isfinite(value) and 0 <= value <= 100


def _report(result, phase):
    if type(result) is not dict:
        raise _Stop("INVALID_VIEWPORT_RESULT")
    if result.get("ok") is not True:
        error = result.get("error")
        raise _Stop(error if type(error) is str and error in _ERRORS else "VIEWPORT_REFUSED")
    if (result.get("attempted") is not (phase=="apply") or result.get("auto_focus") is not False
            or type(result.get("document_marker")) is not bool
            or result.get("initially_active") is not False or result.get("activation_changed") is not False
            or result.get("keyboard_focus_changed") is not False or result.get("foreground_changed") is not False
            or result.get("foreground_events")!=0 or result.get("focus_events")!=0
            or result.get("checks",0)<2):
        raise _Stop("VIEWPORT_GUARD_FAILED")


def _inventory(result,framework,limit):
    count, skipped, truncated = (result.get(k) for k in ("providers","skipped","truncated"))
    rows = result.get("nodes")
    if (type(rows) is not list or type(count) is not int or not 0<=count<=1024
            or type(skipped) is not int or not 0<=skipped<=limit or type(truncated) is not bool
            or truncated!=(count>limit) or len(rows)+skipped!=min(count,limit)):
        raise _Stop("INVALID_VIEWPORT_RESULT")
    nodes = []
    for item in rows:
        if (item.get("framework")!=framework or item.get("role") not in policy.ROLES[framework]
                or item.get("anchor") not in ("automation_id","structure","none")
                or type(item.get("eligible")) is not bool or type(item.get("unique")) is not bool
                or not _hex(item.get("selector"))):
            raise _Stop("INVALID_VIEWPORT_RESULT")
        row = {key:item[key] for key in ("role","framework","selector","anchor","eligible","unique")}
        if row["eligible"]:
            y,size = item.get("percent"),item.get("view_percent")
            if (truncated or row["anchor"]=="none" or not row["unique"] or not _percent(y)
                    or not _percent(size) or not 0<size<100
                    or sum(x.get("selector")==row["selector"] for x in rows)!=1):
                raise _Stop("INVALID_VIEWPORT_RESULT")
            row.update(percent=y,view_percent=size,can_up=y>0,can_down=y<100)
        else:
            reason=item.get("reason")
            row["reason"]=reason if reason in _ERRORS else "NOT_ELIGIBLE"
        nodes.append(row)
    return {"providers":count,"skipped":skipped,"truncated":truncated,"nodes":nodes}


def _authorize(root,params,guard):
    rules,digest = policy.load_rules()
    rule = rules.get(params["rule"])
    if (not rule or PureWindowsPath(rule["executable"])!=PureWindowsPath(root["image"])
            or root["window_class"]!=rule["window_class"]):
        raise _Stop("VIEWPORT_RULE_REQUIRED")
    framework,exe_hash = policy.host(root)
    if framework!=rule["framework"] or exe_hash!=rule["exe_sha256"]:
        raise _Stop("EXECUTABLE_CHANGED")
    stamp = hashlib.blake2s(json.dumps([root,digest,params],sort_keys=True).encode("ascii"),
                            key=_KEY).hexdigest()
    if guard is not None and (type(guard) is not dict or set(guard)!={"identity","stamp"}
                              or guard["stamp"]!=stamp or not _hex(guard["identity"])):
        raise _Stop("PREVIEW_STALE")
    return dict(role=rule["role"],selector=rule["selector"],framework=framework,exe_sha256=exe_hash,
                policy=digest,lines=params["lines"]),stamp


def _perform(root,params,guard,limit,invoke):
    request = dict(hwnd=root["hwnd"],pid=root["pid"],birth=root["birth"],
                   executable=root["image"],limit=limit)
    common = dict(ok=True,client="CUIAutomation8",auto_focus=False,window_class=root["window_class"],
                  unit="vertical_percent")
    if params is None:
        framework,exe_hash = policy.host(root)
        report=invoke(dict(request,framework=framework,phase="inspect"))
        _report(report,"inspect")
        if report["document_marker"] and framework!="Chrome":
            raise _Stop("FOCUSED_ELEMENT")
        return dict(common,framework=framework,exe_sha256=exe_hash,write_attempted=False,
                    document_marker=report["document_marker"],
                    **_inventory(report,framework,limit))
    approved,stamp = _authorize(root,params,guard)
    request.update(approved)
    phase = "preview" if guard is None else "apply"
    report = invoke(dict(request,phase=phase,identity="" if guard is None else guard["identity"]))
    _report(report,phase)
    if report["document_marker"] and (approved["framework"]!="Chrome" or approved["role"]=="Document"):
        raise _Stop("FOCUSED_ELEMENT")
    before=report.get("before")
    if not _percent(before) or (before==0 and params["lines"]==-1) or (before==100 and params["lines"]==1):
        raise _Stop("INVALID_VIEWPORT_POSITION")
    common.update(framework=approved["framework"],role=approved["role"],rule=params["rule"],
                  document_marker=report["document_marker"],
                  action="viewport.scroll",lines=params["lines"],before=before,write_attempted=phase=="apply")
    if phase=="preview":
        if not _hex(report.get("identity")):
            raise _Stop("INVALID_VIEWPORT_RESULT")
        return dict(common,guard={"stamp":stamp,"identity":report["identity"]})
    after=report.get("after")
    if (not _percent(after) or (after-before)*params["lines"]<=0 or not _hex(report.get("post_identity"))):
        raise _Stop("SCROLL_READBACK_FAILED")
    second=invoke(dict(request,phase="verify",identity=report["post_identity"]))
    _report(second,"verify")
    if (not _percent(second.get("after")) or second["after"]!=after
            or second["document_marker"]!=report["document_marker"]):
        raise _Stop("READBACK_MISMATCH")
    _authorize(root,params,guard)
    return dict(common,after=after,verified=True,independent_readback=True,changed=True)


def _scoped(hwnd,pid,limit,params=None,guard=None,bound_class=None):
    if (any(type(v) is not int or not 0<v<0xffffffff for v in (hwnd,pid)) or hwnd==0xffff
            or type(limit) is not int or not 1<=limit<=256):
        return denied("INVALID_ARGUMENT")
    if sys.platform!="win32":
        return denied("WINDOWS_REQUIRED")
    if not _GATE.acquire(blocking=False):
        return denied("VIEWPORT_BUSY")
    d=None
    attempted=False
    try:
        d=NativeControls()
        root=d.root(hwnd,pid)
        if bound_class is not None and root["window_class"]!=bound_class:
            raise _Stop("TARGET_CHANGED")
        with d.watch(pid,hwnd) as check:
            original=d.background_only(pid)

            def invoke(request):
                nonlocal attempted
                check()
                if (d.root(hwnd,pid)!=root or _process_birth(pid)!=root["birth"]
                        or d.background_only(pid)!=original or d.foreground_changes
                        or (d.concurrency or {}).get("external_foreground_switches")):
                    raise _Stop("TARGET_CHANGED")
                submitted=request["phase"]=="apply"
                if submitted:
                    attempted=True
                result=_run(dict(request,start_foreground=original))
                if submitted and result.get("attempted") is False:
                    attempted=False
                check()
                if d.root(hwnd,pid)!=root:
                    raise _Stop("TARGET_CHANGED")
                return result

            result=_perform(root,params,guard,limit,invoke)
    except _Stop as exc:
        result={**denied(str(exc)),"outcome_unknown":attempted}
    except subprocess.TimeoutExpired:
        result={**denied("VIEWPORT_TIMEOUT"),"outcome_unknown":attempted}
    except Exception:
        result={**denied("VIEWPORT_UNAVAILABLE"),"outcome_unknown":attempted}
    finally:
        _GATE.release()
    return _monitor_result(d,result,"VIEWPORT") if d is not None else result


def inspect_viewport(hwnd,pid,limit=160):
    """Read pinned identity candidates only, never content, names, URLs or screenshots."""
    return _scoped(hwnd,pid,limit)


def viewport_action(window,action,params,guard=None):
    if not valid_viewport(action,params):
        return denied("INVALID_VIEWPORT_ACTION")
    try:
        if params["rule"] not in policy.load_rules()[0]:
            return {**denied("VIEWPORT_RULE_REQUIRED"),"outcome_unknown":False}
    except _Stop as exc:
        return {**denied(str(exc)),"outcome_unknown":False}
    return _scoped(window.hwnd,window.pid,256,params,guard,window.class_name)


def viewport_probe():
    """Developer-only self-test, using fixed isolated samples."""
    from .viewport_lab import run
    return run()
