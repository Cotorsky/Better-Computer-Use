"""Explicit, thread-bound, single-shot access to the standard Windows Codex composer.

Only fixed UIA actions are accepted. No generic key, script, clipboard, file or chat API.
"""
from __future__ import annotations

import base64
import ctypes as ct
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import subprocess

from . import codex_context as context, desktop
from .policy import denied
from .scroll import _Stop
from .target_lock import target_lock, TargetLockError

DRAFTS=frozenset({"codex.fill","codex.append","codex.edit","codex.delete"})
SUBMIT="codex.submit"
ACTIONS=DRAFTS | {SUBMIT}
LANES=("auto","foreground","background")
_SELECTIONS=("caret","not_exposed","placeholder","range","unverified")
_BLOCKING=("range","unverified")
_ID=re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
_HEX=re.compile(r"[0-9a-f]{64}")
_BAD=re.compile(r"[\x00-\x09\x0b-\x1f\x7f\ud800-\udfff\ufffc\u2028\u2029\u202a-\u202e\u2066-\u2069]")
_ERRORS=frozenset("""
    AUTO_FOCUS_UNSAFE INPUT_UNVERIFIED DESKTOP_UNVERIFIED DESKTOP_CHANGED TARGET_CHANGED
    FOREGROUND_UNKNOWN OTHER_HOST_WINDOW_ACTIVE LANE_CHANGED HOST_ACTIVATION_AMBIGUOUS
    MONITOR_UNAVAILABLE FOCUS_CHANGED HOST_INTERACTION USER_INPUT_ACTIVE COMPOSER_NO_RUNTIME_ID THREAD_UNVERIFIED
    COMPOSER_PATTERN_MISSING HOST_CHANGED THREAD_TITLE_CHANGED THREAD_DOCUMENT_CHANGED
    AMBIGUOUS_THREAD DOCUMENT_UNAVAILABLE THREAD_NOT_VISIBLE THREAD_HEADING_UNVERIFIED AMBIGUOUS_COMPOSER
    COMPOSER_NOT_VISIBLE COMPOSER_GROUP_UNVERIFIED COMPOSER_TOOLBAR_UNVERIFIED
    ATTACHMENT_OR_CONTEXT AMBIGUOUS_PRIMARY_BUTTON UNKNOWN_PRIMARY_BUTTON COMPLEX_DRAFT
    COMPOSER_CHANGED READ_ONLY_DRAFT UNSUPPORTED_DRAFT DRAFT_READBACK_CONFLICT
    COMPOSER_SELECTION_AMBIGUOUS COMPOSER_HAS_SELECTION COMPOSER_CARET_UNVERIFIED
    AMBIGUOUS_WHITESPACE UNSUPPORTED_TEXT DRAFT_NOT_EMPTY INVALID_CHARACTER_BOUNDARY MIXED_OR_HIDDEN_DRAFT
    PHRASE_NOT_FOUND PHRASE_NOT_UNIQUE THREAD_BUSY DRAFT_MISMATCH SUBMIT_UNAVAILABLE FOCUSED_SUBMIT_UNSAFE
    NO_CHANGE COMPOSER_PREVIEW_STALE LOGICAL_FOCUS_CHANGED DRAFT_VERIFICATION_FAILED
    INDEPENDENT_READBACK_MISMATCH PROCESS_CHANGED COMPOSER_UNAVAILABLE COMPOSER_CONNECTION_UNAVAILABLE
    COMPOSER_READ_UNAVAILABLE INVALID_OPERATION
    INVALID_PHASE INVALID_OR_EXPIRED_PLAN UNVERIFIED_SUBMIT_CONTROLS
""".split())


def tick_ms():
    # Worker and server compare the same monotonic Windows counter.
    clock=ct.WinDLL("kernel32").GetTickCount64
    clock.restype=ct.c_ulonglong
    return clock()


def _text(s):
    return type(s) is str and len(s)<=8192 and not _BAD.search(s) and len(s.encode("utf-16-le"))<=16384


def valid_target(thread_id,title,mode):
    return (type(thread_id) is str and _ID.fullmatch(thread_id) is not None and
            _text(title) and 1<=len(title)<=240 and title.strip()==title and "\n" not in title and
            title.casefold() not in {"codex","new chat","new thread","new conversation","新对话","新聊天"} and
            type(mode) is str and mode in LANES)


def valid(action,p):
    if (type(action) is not str or action not in ACTIONS or type(p) is not dict or
            set(p)!={"thread_id","title","mode","text","find","explicit_send"} or
            not valid_target(p["thread_id"],p["title"],p["mode"]) or
            type(p["explicit_send"]) is not bool or not _text(p["text"]) or not _text(p["find"])):
        return False
    t,f=p["text"],p["find"]
    if action==SUBMIT:
        return p["explicit_send"] is True and not f and bool(t.strip()) and t==t.strip()
    if p["explicit_send"]:
        return False
    if action=="codex.delete":
        return bool(f.strip()) and not t
    if action=="codex.edit":
        return bool(f.strip()) and bool(t.strip()) and f!=t
    return not f and bool(t.strip())


def parameters(thread_id,thread_title,mode,text="",find="",explicit_send=False):
    return dict(thread_id=thread_id,title=thread_title,mode=mode,text=text,find=find,explicit_send=explicit_send)


def _script():
    # Reuse the checked UIA interface declarations, not a second copy of their ABI.
    root=Path(__file__).resolve().parent
    ref="'"+str(root).replace("'","''")+"'"
    code=r"""
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
$folder=__CODE_FOLDER__
function Read-Source([string]$part){
    [IO.File]::ReadAllText([IO.Path]::Combine($folder,$part))
}
$abi=Read-Source 'electron_native.cs'
$offset=$abi.IndexOf('namespace ElectronNative {')
$end=$abi.IndexOf('    public sealed class Descriptor')
if ($offset -lt 0 -or $end -le $offset) {throw 'ABI mismatch'}
$abi=$abi.Substring($offset,$end-$offset)
$nativeGuard=Read-Source 'codex_guard.cs'
$src=$nativeGuard+[char]10+$abi+'}'+[char]10+(Read-Source 'rich_boundaries.cs')+[char]10+(Read-Source 'codex_editor.cs')
Add-Type -TypeDefinition $src
"""
    return code.replace("__CODE_FOLDER__",ref)+"\n"+(root/"codex_worker.ps1").read_text("ascii")


def _worker(request):
    import win32api
    exe=Path(win32api.GetSystemDirectory())/"WindowsPowerShell/v1.0/powershell.exe"
    p=subprocess.run([str(exe),"-NoLogo","-NoProfile","-NonInteractive","-MTA","-Command",_script()],
        creationflags=subprocess.CREATE_NO_WINDOW,timeout=13,
        input=json.dumps(request,ensure_ascii=True,allow_nan=False).encode("ascii"),
        capture_output=True,check=True)
    if len(p.stdout)>8192:
        raise _Stop("COMPOSER_INVALID_RESPONSE")
    return json.loads(p.stdout.decode("utf-8-sig"))


def _validate(report,phase,lane):
    if type(report) is not dict:
        raise _Stop("COMPOSER_INVALID_RESPONSE")
    if report.get("ok") is not True:
        code=report.get("error")
        raise _Stop(code if type(code) is str and code in _ERRORS else "COMPOSER_REFUSED")
    pending=report.get("pending_readback",False)
    if (type(pending) is not bool or (pending and phase!="apply") or
            type(report.get("discovery_reconnected",False)) is not bool or
            any(type(report.get(k)) is not bool for k in ("busy","can_submit","focused")) or
            report.get("selection") not in _SELECTIONS or
            (report["selection"] in _BLOCKING and (phase in ("preview","apply") or report["can_submit"])) or
            report.get("auto_focus") is not False or
            report.get("stage")!=("readback_required" if pending else "verified") or
            report.get("attempted") is not (phase=="apply") or
            report.get("foreground") is not (lane=="foreground") or
            report.get("changed_focus") is not False or not desktop._integer(report.get("checks"),2,1000) or
            not all(desktop._integer(report.get(k),0,0) for k in ("focus_events","foreground_events"))):
        raise _Stop("COMPOSER_GUARD_FAILED")
    for name in ("before", "requested" if phase in ("status","preview") else "after"):
        if not desktop._integer(report.get(name),0,8192):
            raise _Stop("COMPOSER_INVALID_RESPONSE")


def _check_effect(report,operation,params):
    before=report["before"]
    units=len(params["text"].encode("utf-16-le"))//2
    matched=len(params["find"].encode("utf-16-le"))//2
    if operation=="submit":
        if report["busy"] or report["focused"] or not report["can_submit"] or before!=units:
            raise _Stop("SUBMIT_UNAVAILABLE")
        wanted=0
    else:
        if operation=="fill" and before:
            raise _Stop("DRAFT_NOT_EMPTY")
        if operation in ("delete","edit") and matched>before:
            raise _Stop("PHRASE_NOT_FOUND")
        wanted=before+units-matched
    if not desktop._integer(report.get("requested"),0,8192) or report["requested"]!=wanted:
        raise _Stop("COMPOSER_INVALID_RESPONSE")


def _transaction(root,action,params,lane,foreground,guard,invoke,deadline=0):
    operation=action.split(".")[-1]
    if guard is None:
        key=base64.b64encode(secrets.token_bytes(32)).decode("ascii")
    else:
        if (type(guard) is not dict or set(guard)!={"nonce","stamp","identity","lane","units","foreground"}
                or type(guard["identity"]) is not str or not _HEX.fullmatch(guard["identity"])
                or guard["lane"]!=lane or guard["foreground"]!=foreground):
            raise _Stop("COMPOSER_PREVIEW_STALE")
        key=guard["nonce"]
    stamp=hashlib.sha256(json.dumps([root,params,action,lane,foreground,key],
                                    sort_keys=True,ensure_ascii=True).encode("ascii")).hexdigest()
    if guard is not None and not secrets.compare_digest(guard["stamp"],stamp):
        raise _Stop("COMPOSER_PREVIEW_STALE")
    request=dict(hwnd=root["hwnd"],pid=root["pid"],birth=root["birth"],image=root["image"],
                 title=params["title"],nonce=key,lane=lane,foreground=foreground,deadline=deadline)
    phase="status" if operation=="status" else ("preview" if guard is None else "apply")
    report=invoke(dict(request,phase=phase,operation=operation,text=params["text"],find=params["find"],
                       expected="" if guard is None else guard["identity"]))
    _validate(report,phase,lane)
    result=dict(ok=True,mode=phase,position=lane,identity="package+thread+header+composer",
                before_units=report["before"],focused=report["focused"],busy=report["busy"],
                selection=report["selection"],selection_blocks_write=report["selection"] in _BLOCKING,
                can_submit=report["can_submit"],empty=report["before"]==0,
                uses_ime=False,simulated_keystrokes=False,clipboard=False,
                discovery_reconnected=report.get("discovery_reconnected",False),
                write_attempted=phase=="apply",submitted=False)
    if phase=="status":
        if params["text"]:
            if type(report.get("matches_expected")) is not bool:
                raise _Stop("COMPOSER_INVALID_RESPONSE")
            result["matches_expected"]=report["matches_expected"]
        return dict(result,read_only=True)
    _check_effect(report,operation,params)
    if phase=="preview":
        if type(report.get("identity")) is not str or not _HEX.fullmatch(report["identity"]):
            raise _Stop("COMPOSER_INVALID_RESPONSE")
        return dict(result,after_units=report["requested"],will_submit=action==SUBMIT,
                    guard=dict(nonce=key,stamp=stamp,identity=report["identity"],lane=lane,
                               foreground=foreground,units=report["requested"]))
    pending=report.get("pending_readback",False)
    if ((pending and action not in DRAFTS) or report.get("verified") is not (not pending) or
            type(report.get("text_event",False)) is not bool or
            (action==SUBMIT and report.get("text_event",False)) or
            report.get("submitted") is not (action==SUBMIT) or
            report.get("after")!=(report["before"] if pending else guard["units"]) or
            report.get("requested")!=guard["units"]
            or type(report.get("post_identity")) is not str or not _HEX.fullmatch(report["post_identity"])):
        raise _Stop("COMPOSER_VERIFY_FAILED")
    # This path has no text, search term or write verb. The permission and
    # original apply were single-use even if the first UIA reader was stale.
    readback=dict(request,phase="verify",operation="status",expected=report["post_identity"],
                  pending_readback=pending)
    if pending:
        original=report.get("original_identity")
        if type(original) is not str or not _HEX.fullmatch(original) or original==report["post_identity"]:
            raise _Stop("COMPOSER_INVALID_RESPONSE")
        readback["original"]=original
    second=invoke(readback)
    _validate(second,"verify",lane)
    if (second.get("verified") is not True or second["after"]!=guard["units"] or
            (pending and second.get("stable_pair") is not True) or
            (second["before"]!=second["after"] and not (pending and second["before"]==report["before"])) or
            second["focused"]!=report["focused"] or
            second["busy"]!=report.get("busy_after") or
            (not pending and second["selection"]!=report.get("selection_after"))):
        raise _Stop("INDEPENDENT_READBACK_MISMATCH")
    if type(report.get("busy_after")) is not bool:
        raise _Stop("COMPOSER_INVALID_RESPONSE")
    if action==SUBMIT:
        result.update(send_invoked=True,composer_cleared=True,delivery_verified=False,
                      outcome_unknown=not report["busy_after"],retry=False)
    return dict(result,after_units=second["after"],verified=True,independent_readback=True,
                text_change_event=report.get("text_event",False),
                initial_readback_stale=pending,reader_reconnected=second.get("discovery_reconnected",False),
                selection_after=second["selection"],selection_blocks_next_write=second["selection"] in _BLOCKING,
                submitted=action==SUBMIT and report["busy_after"],busy_after=report["busy_after"],
                evidence="composer_cleared_after_invoke" if action==SUBMIT else "editor_text_readback",
                foreground_changes_seen=0,focus_changes_seen=0,
                guard_checks=report["checks"]+second["checks"])


def _scoped(window,action,params,guard=None):
    attempted=False
    try:
        if os.name!="nt":
            raise _Stop("WINDOWS_REQUIRED")
        import win32gui
        root,cli=context.packaged_host(window)
        first=win32gui.GetForegroundWindow()
        if not first:
            raise _Stop("FOREGROUND_UNKNOWN")
        lane="foreground" if first==window.hwnd else "background"
        if params["mode"] not in ("auto",lane):
            raise _Stop("LANE_CHANGED")
        deadline=0
        if guard is not None:
            guard=dict(guard)
            deadline=guard.pop("deadline",0)
            if not desktop._integer(deadline,tick_ms()+1,tick_ms()+30000):
                raise _Stop("INVALID_OR_EXPIRED_PLAN")
        context.check_thread(cli,params["thread_id"],params["title"])
        def invoke(request):
            nonlocal attempted
            if context.packaged_host(window)!=(root,cli) or win32gui.GetForegroundWindow()!=first:
                raise _Stop("TARGET_CHANGED")
            if request["phase"]=="apply":
                if deadline<=tick_ms():
                    raise _Stop("INVALID_OR_EXPIRED_PLAN")
                attempted=True
            response=_worker(request)
            if request["phase"]=="apply" and response.get("attempted") is False:
                attempted=False
            if context.packaged_host(window)!=(root,cli) or win32gui.GetForegroundWindow()!=first:
                raise _Stop("TARGET_CHANGED")
            return response
        return _transaction(root,action,params,lane,first,guard,invoke,deadline)
    except _Stop as exc:
        code=str(exc)
    except subprocess.TimeoutExpired:
        code="COMPOSER_TIMEOUT"
    except Exception:
        code="COMPOSER_UNAVAILABLE"
    return {**denied(code),"outcome_unknown":attempted,"write_attempted":attempted,"retry":False}


def status(binding,thread_id,title,mode,expected_text=""):
    if not valid_target(thread_id,title,mode) or not _text(expected_text):
        return denied("INVALID_CODEX_TARGET")
    def inspect(window):
        try:
            with target_lock(window.pid):
                return _scoped(window,"codex.status",parameters(thread_id,title,mode,text=expected_text))
        except TargetLockError as exc:
            return denied(exc.code)
    return desktop._with_binding(binding,inspect)


def transact(window,action,params,guard=None):
    if not valid(action,params):
        return denied("INVALID_CODEX_OPERATION")
    return _scoped(window,action,params,guard)
