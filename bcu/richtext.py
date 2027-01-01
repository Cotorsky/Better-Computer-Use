"""Bound native RichEdit ranges. No application-wide COM lookup or Word startup."""

import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import re
import subprocess
import sys
import threading

from . import scroll, text
from ._appfiles import configured_path, read_json_bytes
from .control_native import _image
from .policy import denied
from .thirdparty import _monitor_result

RICH_ACTIONS = frozenset(("rich.append", "rich.select"))
_CLASSES = {"RichEdit20W", "RICHEDIT50W"}
_GATE = threading.Lock()
_Stop = scroll._Stop


def _script(verify=False):
    # Reuse only the out-of-context WinEvent and desktop monitor.
    root = Path(__file__).parent
    guard, split, _ = (root / "thirdparty_worker.ps1").read_text("ascii").partition("$lab = -not")
    if not split or "public static class QtGuard" not in guard or "UnhookWinEvent" not in guard:
        raise _Stop("RICH_GUARD_UNAVAILABLE")
    source = root / ("rich_probe.ps1" if verify else "rich_worker.ps1")
    worker = source.read_text("ascii")
    if not verify:
        if worker.count("// RICH_BOUNDARY_RULES") != 1:
            raise _Stop("RICH_GUARD_UNAVAILABLE")
        worker = worker.replace("// RICH_BOUNDARY_RULES",(root/"rich_boundaries.cs").read_text("ascii"))
    return guard.replace("QtGuard", "RichGuard").replace("BcuQtLab", "BcuRichLab") + "\n" + worker


def _number(value, low, high):
    return type(value) is int and low <= value <= high


def _handle(value):
    return _number(value, 1, 0xFFFFFFFE) and value != 0xFFFF


def _alias(value):
    return type(value) is str and bool(re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,47}", value))


def _phrase(value):
    return (type(value) is str and 1 <= len(value) <= 128 and value.isprintable()
            and bool(value.strip()) and "\ufffc" not in value)


def valid_rich(action, params):
    if (type(action) is not str or action not in RICH_ACTIONS or type(params) is not dict
            or not _alias(params.get("rule")) or not _handle(params.get("child_hwnd"))):
        return False
    if action == "rich.append":
        value = params.get("text")
        return (set(params) == {"rule","child_hwnd","text"} and type(value) is str
                and 1 <= len(value) <= 256 and value.isprintable() and bool(value.strip())
                and "\ufffc" not in value)
    fields = {"rule","child_hwnd","start","end"}
    return (set(params) in (fields,fields | {"expect_text"})
            and _number(params["start"],0,8192) and _number(params["end"],params["start"],8192)
            and ("expect_text" not in params or (_phrase(params["expect_text"]) and
                 text._units(params["expect_text"]) == params["end"]-params["start"])))


def _pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError
        result[key] = value
    return result


def _parse(raw):
    doc = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_pairs)
    if (type(doc) is not dict or set(doc) != {"version","rules"}
            or type(doc["version"]) is not int or doc["version"] != 1
            or type(doc["rules"]) is not list or len(doc["rules"]) > 64):
        raise ValueError
    rules, seen = {}, set()
    for r in doc["rules"]:
        if (type(r) is not dict or set(r) != {"rule","action","executable","window_class","control_class","control_id"}
                or not _alias(r["rule"]) or r["rule"] in rules or type(r["executable"]) is not str
                or type(r["action"]) is not str or r["action"] not in RICH_ACTIONS | {"rich.find"}
                or type(r["control_class"]) is not str or r["control_class"] not in _CLASSES
                or not _number(r["control_id"],1,65534) or type(r["window_class"]) is not str
                or not 1 <= len(r["window_class"]) <= 255 or not r["window_class"].isprintable()
                or set(r["window_class"]).intersection("*?")):
            raise ValueError
        exe = PureWindowsPath(r["executable"])
        if (not exe.is_absolute() or not re.fullmatch("[a-zA-Z]:",exe.drive)
                or exe.suffix.casefold() != ".exe" or exe.name.casefold() in text._SENSITIVE
                or any(p==".." or p.endswith((" ", ".")) or not p.isprintable()
                       or set(p).intersection('*?:"|<>') for p in exe.parts[1:])):
            raise ValueError
        key = (exe, r["window_class"], r["control_class"], r["control_id"], r["action"])
        if key in seen:
            raise ValueError
        seen.add(key)
        rules[r["rule"]] = r
    return rules, hashlib.sha256(raw).hexdigest()


def _rules():
    if not os.getenv("BCU_RICH_RULES"):
        return {}, ""
    try:
        return _parse(read_json_bytes(configured_path("BCU_RICH_RULES"),65536))
    except (OSError,ValueError,RecursionError):
        raise _Stop("INVALID_RICH_RULES") from None


class _RichControl(text._Control):
    @staticmethod
    def validate_control(name, real, style):
        if name not in _CLASSES or real != name or style & (0x8 | 0x10 | 0x20 | 0x400 | 0x2000):
            raise _Stop("EXPECTED_RICHEDIT")
        scroll._validate_class(name, real, style, multiline=False)


def _request(target, birth, digest, action, params, guard):
    child, _, kind, cid, _ = target["chain"][0]
    root = target["chain"][-1][0]
    req = {"hwnd": root, "child": child, "pid": target["pid"], "control_class": kind,
           "control_id": cid, "birth": birth, "action": action, "rules_digest": digest}
    if not action:
        req["phase"] = "status" if digest else "metadata"
        return req, None
    if action == "rich.find":
        if guard is not None or not _phrase(params["needle"]):
            raise _Stop("INVALID_FIND")
        req.update(phase="find",needle=params["needle"])
        return req, None
    stamp = hashlib.sha256(json.dumps([target,birth,digest,action,params],sort_keys=True).encode("ascii")).hexdigest()
    req.update(phase="preview" if guard is None else "apply")
    if action == "rich.append":
        req["text"] = params["text"]
    else:
        req.update(start=params["start"],end=params["end"])
        if "expect_text" in params:
            req["expect_text"] = params["expect_text"]
    if guard is not None:
        if (type(guard) is not dict or set(guard) != {"stamp","identity"} or guard["stamp"] != stamp
                or type(guard["identity"]) is not str or not re.fullmatch("[0-9a-f]{64}",guard["identity"])):
            raise _Stop("PREVIEW_STALE")
        req["identity"] = guard["identity"]
    return req, stamp


def _run(req):
    import win32api
    exe = Path(win32api.GetSystemDirectory()) / "WindowsPowerShell/v1.0/powershell.exe"
    env = {k:v for k,v in os.environ.items() if not k.upper().startswith("RICH_LAB_")}
    result = subprocess.run([str(exe),"-NoLogo","-NoProfile","-NonInteractive","-MTA","-Command",_script()],
                            input=json.dumps(req).encode("ascii"), capture_output=True, timeout=12,
                            env=env, creationflags=subprocess.CREATE_NO_WINDOW, check=True)
    return json.loads(result.stdout.decode("utf-8-sig"))


def _matches(r, image, root_class, kind, cid):
    return (PureWindowsPath(r["executable"]) == PureWindowsPath(image)
            and r["window_class"] == root_class and r["control_class"] == kind and r["control_id"] == cid)


def _response(data, req, stamp):
    if data.get("ok") is not True:
        reason = data.get("error")
        if not isinstance(reason,str) or not re.fullmatch("[A-Z_]{3,48}",reason):
            reason = "RICH_PROVIDER_UNAVAILABLE"
        raise _Stop(reason)
    if (data.get("stage") != "verified" or data.get("checks",0) < 2
            or any(data.get(field) is not False for field in (
                "initially_active","activation_changed","foreground_changed","keyboard_focus_changed"))
            or data.get("focus_events") != 0 or data.get("foreground_events") != 0):
        raise _Stop("RICH_FOCUS_GUARD")
    allowed = ("units","selection","read_only","format_runs","bold_units","italic_units","underlined_units",
               "append_units","requested","after_units","after_selection","prefix_preserved","format_preserved",
               "matches","start","end","match_bold","match_italic","match_underlined","expected_text_confirmed")
    answer = {key:data[key] for key in allowed if key in data}
    numbers = {"units","format_runs","bold_units","italic_units","underlined_units",
               "append_units","after_units","matches","start","end"}
    for key, value in answer.items():
        if key in numbers:
            if not _number(value,0,0x7fffffff):
                raise _Stop("INVALID_RICH_RESULT")
        elif key in ("selection","requested","after_selection"):
            if (type(value) is not list or len(value)!=2 or not _number(value[0],0,65534)
                    or not _number(value[1],value[0],65534)):
                raise _Stop("INVALID_RICH_RESULT")
        elif not (type(value) is bool or (key.startswith("match_") and value is None)):
            raise _Stop("INVALID_RICH_RESULT")
    if (not {"units","selection","read_only"} <= answer.keys() or type(data["attempted"]) is not bool
            or (req["phase"] != "apply" and data["attempted"])):
        raise _Stop("INVALID_RICH_RESULT")
    if req["phase"] == "find":
        count, status = answer.get("matches"), data.get("range_status")
        fields = {"start","end","match_bold","match_italic","match_underlined"}
        if count is None or count > answer["units"]:
            raise _Stop("INVALID_RICH_RESULT")
        if status == "unique":
            if (count != 1 or not fields <= answer.keys()
                    or not 0 <= answer["start"] < answer["end"] <= answer["units"]
                    or answer["end"]-answer["start"] != text._units(req["needle"])):
                raise _Stop("INVALID_RICH_RESULT")
        elif (status != ("no_match" if count==0 else "unsafe_boundary" if count==1 else "ambiguous")
              or fields.intersection(answer)):
            raise _Stop("INVALID_RICH_RESULT")
        answer["range_status"] = status
    method = "ITextDocument.Range+EM_SETSEL" if req.get("action") == "rich.select" else "ITextDocument.Range"
    answer.update(ok=True, mode=req["phase"], method=method,
                  control_id=req["control_id"], control_class=req["control_class"],
                  rule_present=bool(req["rules_digest"]), write_attempted=data["attempted"])
    if req["phase"] == "preview":
        if data["attempted"] is not False or not re.fullmatch("[0-9a-f]{64}",data["identity"]):
            raise _Stop("INVALID_RICH_RESULT")
        answer["guard"] = {"stamp":stamp, "identity":data["identity"]}
    if req["phase"] == "apply":
        if not all(data.get(k) is True for k in ("prefix_preserved","format_preserved","verified")):
            raise _Stop("RICH_READBACK_FAILED")
        answer.update(verified=True, changed=data["attempted"])
    return answer


def _execute(d, window, params, action, guard):
    child = params["child_hwnd"]
    attempted = False
    try:
        hwnd, pid = window.hwnd, window.pid
        rules, digest = _rules()
        rule = rules.get(params.get("rule"))
        if action and (not rule or rule["action"] != action):
            raise _Stop("RICH_RULE_REQUIRED")
        image = _image(pid)
        identity = d.fingerprint(hwnd,pid,child)
        birth = scroll._process_birth(pid)
        chain = identity["chain"]
        if (len(chain)!=2 or chain[0][1]!=chain[1][1] or chain[1][2]!=window.class_name
                or chain[0][2] not in _CLASSES or not _number(chain[0][3],1,65534)):
            raise _Stop("EXPECTED_DIRECT_RICHEDIT")
        item = image, window.class_name, chain[0][2], chain[0][3]
        if action and not _matches(rule, *item):
            raise _Stop("RICH_RULE_REQUIRED")
        if not any(_matches(r,*item) for r in rules.values()):
            digest = ""
        req, stamp = _request(identity,birth,digest,action,params,guard)
        with d.watch(pid,child) as check:
            req["start_foreground"] = d.background_only(pid)
            check()
            if (d.foreground_changes or (d.concurrency or {}).get("external_foreground_switches")
                    or d.fingerprint(hwnd,pid,child)!=identity or scroll._process_birth(pid)!=birth):
                raise _Stop("TARGET_CHANGED")
            attempted = guard is not None
            report = _run(req)
            attempted = attempted and report.get("attempted") is not False
            check()
            if d.fingerprint(hwnd,pid,child)!=identity or scroll._process_birth(pid)!=birth:
                raise _Stop("TARGET_CHANGED")
            return _response(report,req,stamp)
    except _Stop as exc:
        return {**denied(str(exc)), "outcome_unknown":attempted}
    except subprocess.TimeoutExpired:
        return {**denied("RICH_WORKER_TIMEOUT"), "outcome_unknown":attempted}
    except Exception:
        return {**denied("RICH_WORKER_FAILED"), "outcome_unknown":attempted}


def _scoped(window,params,action=None,guard=None):
    if sys.platform!="win32":
        return denied("WINDOWS_REQUIRED")
    if not _GATE.acquire(blocking=False):
        return denied("RICH_BUSY")
    try:
        d = _RichControl()
        result = _execute(d,window,params,action,guard)
        return _monitor_result(d,result,"RICH")
    except Exception:
        return {**denied("RICH_WORKER_FAILED"), "outcome_unknown":guard is not None}
    finally:
        _GATE.release()


def _read(window,params,action=None):
    from .target_lock import target_lock, TargetLockError
    if sys.platform != "win32":
        return denied("WINDOWS_REQUIRED")
    try:
        with target_lock(window.pid):
            return _scoped(window,params,action)
    except TargetLockError as exc:
        return denied(exc.code)


def rich_status(window, child_hwnd):
    if not _handle(child_hwnd):
        return denied("INVALID_ARGUMENT")
    return _read(window,{"child_hwnd":child_hwnd})


def rich_find(window,child_hwnd,rule,needle):
    if not _handle(child_hwnd) or not _alias(rule) or not _phrase(needle):
        return denied("INVALID_FIND")
    return _read(window,{"child_hwnd":child_hwnd,"rule":rule,"needle":needle},"rich.find")


def rich_action(window,action,params,guard=None):
    if not valid_rich(action,params):
        return denied("INVALID_RICH_ACTION")
    return _scoped(window,params,action,guard)


def rich_probe():
    """Developer-only lab, with fixed data and no external window or file inputs."""
    if sys.platform!="win32":
        return denied("WINDOWS_REQUIRED")
    from .rich_lab import verify_editor
    results = {kind: verify_editor(kind) for kind in sorted(_CLASSES)}
    return {"ok": all(r["ok"] for r in results.values()), "controls":results,
            "scope":"non_input_desktop_only", "user_documents":False}
