"""One-player GSMTC discovery and single-use commands with a pinned WinRT session.

The native worker only exists during a request or an approved preview's short
lifetime. No process enumeration, COM initialization or background task at import.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import queue
import secrets
import subprocess
import threading
import time

from . import catalog
from .policy import Plans, denied
from .target_lock import TargetLockError, target_lock

ACTIONS = frozenset({"media.play", "media.pause", "media.toggle", "media.previous", "media.next"})
_STATES = frozenset({"Closed", "Opened", "Changing", "Stopped", "Playing", "Paused"})
_MISSING = frozenset({"PLAYER_NOT_RUNNING", "NO_EXACT_MEDIA_SOURCE", "AMBIGUOUS_MEDIA_SOURCE",
                      "UNVERIFIED_PLAYER_PROCESS", "AMBIGUOUS_PLAYER_IDENTITY", "UNSTABLE_SESSION_IDENTITY"})
_ERRORS = _MISSING | {"PLAYER_CHANGED", "PLAYER_STATE_CHANGED", "MEDIA_CONTROL_UNAVAILABLE",
                      "MEDIA_READ_FAILED", "MEDIA_TIMEOUT", "MEDIA_EXPIRED", "MEDIA_REJECTED",
                      "PLAYBACK_NOT_VERIFIED", "MEDIA_IDENTITY_UNAVAILABLE"}
_TIMEOUT = 60
_MAX_WORKERS = 4
_SLOTS = threading.BoundedSemaphore(_MAX_WORKERS)


class _Refused(Exception):
    pass


def _product(name):
    if type(name) is not str or len(name)>128 or not name.isprintable():
        return None
    key=name.strip().casefold()
    for p in catalog.PROFILES:
        if not p.media:
            continue
        images=tuple(n.lower()+".exe" for n in p.images)
        if key in images:
            # The user can specifically name one PotPlayer build.
            return p.key,(key,)
        if len(images)>1 and key+".exe" in images:
            return p.key,(key+".exe",)
        if key in {v.casefold() for v in (p.key,p.label,*p.names,*p.images)}:
            return p.key,images
    return None


def _available(state,mask):
    offered=set()
    if state in ("Playing","Paused"):
        if mask & 4:
            offered.add("media.toggle")
        if mask & 8:
            offered.add("media.previous")
        if mask & 16:
            offered.add("media.next")
    if state in ("Paused","Stopped") and mask & 1:
        offered.add("media.play")
    if state=="Playing" and mask & 2:
        offered.add("media.pause")
    return sorted(offered)


def _valid_state(state):
    return type(state) is str and state in _STATES


def _preview_status(report, images):
    if (type(report) is not dict or report.get("attempted") is not False
            or report.get("ok") is not True):
        error=report.get("error") if type(report) is dict else None
        raise _Refused(error if type(error) is str and error in _ERRORS else "MEDIA_READ_FAILED")
    pid,mask,state=report.get("pid"),report.get("mask"),report.get("state")
    if (not _valid_state(state) or type(mask) is not int or not 0<=mask<=31
            or type(pid) is not int or not 1<=pid<=0xffffffff
            or report.get("image") not in images
            or report.get("kind") not in ("executable","package_aumid")):
        raise _Refused("MEDIA_READ_FAILED")
    actions=_available(state,mask)
    # Never return a process path, native identity, AUMID, or another player's data.
    return pid,{"available":True,"state":state,"image":report["image"],"matched_by":report["kind"],
               "available_actions":actions,"permitted_actions":sorted(set(actions)&Plans.enabled())}


def _result(report,action,before):
    """Keep acknowledgement, verified state and uncertain side effects distinct."""
    unknown={**denied("MEDIA_RESULT_UNAVAILABLE"),"outcome_unknown":True}
    if type(report) is not dict or type(report.get("attempted")) is not bool:
        return unknown
    attempted=report["attempted"]
    if report.get("ok") is not True:
        code=report.get("error")
        return {**denied(code if type(code) is str and code in _ERRORS else "MEDIA_RESULT_UNAVAILABLE"),
                "attempted":attempted,"outcome_unknown":attempted}
    after=report.get("state")
    if not attempted or report.get("accepted") is not True or not _valid_state(after):
        return unknown
    if action in ("media.previous","media.next"):
        # Track metadata is not read, so we cannot prove the track changed.
        return dict(ok=True,attempted=True,accepted=True,verified=False,verification="command_accepted",
                    state=after,outcome_unknown=True)
    want="Paused" if action=="media.pause" or action=="media.toggle" and before=="Playing" else "Playing"
    if after!=want:
        return {**denied("PLAYBACK_NOT_VERIFIED"),"accepted":True,"verified":False,"state":after,
                "attempted":True,"outcome_unknown":True}
    return dict(ok=True,attempted=True,accepted=True,verified=True,state=after,
                verification="playback_state",outcome_unknown=False)


class _Worker:
    def __init__(self):
        if os.name!="nt":
            raise _Refused("WINDOWS_REQUIRED")
        import win32api
        exe=Path(win32api.GetSystemDirectory())/"WindowsPowerShell/v1.0/powershell.exe"
        script=Path(__file__).with_name("media_worker.ps1").read_text(encoding="ascii")
        environment={k:v for k,v in os.environ.items() if k.upper() in
                     {"SYSTEMROOT","WINDIR","COMSPEC","TEMP","TMP","LOCALAPPDATA",
                      "USERPROFILE","PROGRAMFILES","PROGRAMFILES(X86)","PROGRAMW6432",
                      "OS","PROCESSOR_ARCHITECTURE","NUMBER_OF_PROCESSORS"}}
        environment["PATH"]=os.pathsep.join((str(exe.parent.parent.parent),str(exe.parent)))
        self.proc=subprocess.Popen([str(exe),"-NoLogo","-NoProfile","-NonInteractive","-MTA",
                                    "-Command",script],cwd=exe.parent,env=environment,
                                   stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                                   creationflags=subprocess.CREATE_NO_WINDOW)

    def exchange(self, request):
        data=(json.dumps(request,ensure_ascii=True)+"\n").encode("ascii")
        self.proc.stdin.write(data)
        self.proc.stdin.flush()
        replies=queue.Queue(maxsize=1)

        def read():
            try:
                replies.put(self.proc.stdout.readline(4097))
            except (ValueError,OSError):
                replies.put(None)
        reader=threading.Thread(target=read,name="BCU-player-receipt",daemon=True)
        reader.start()
        try:
            raw=replies.get(timeout=12)
        except queue.Empty:
            raise _Refused("MEDIA_TIMEOUT") from None
        if not raw or len(raw)>4096 or not raw.endswith(b"\n"):
            raise _Refused("MEDIA_RESULT_UNAVAILABLE")
        return json.loads(raw.decode("utf-8-sig"))

    def close(self):
        try:
            self.proc.stdin.close()
        except OSError:
            pass
        try:
            self.proc.wait(timeout=.4)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait(timeout=3)
        finally:
            self.proc.stdout.close()


@dataclass
class _Pending:
    app: str
    action: str
    state: str
    pid: int
    expires: float
    worker: _Worker
    timer: threading.Timer


def _close(worker,timer=None):
    try:
        if timer is not None:
            timer.cancel()
        if worker is not None:
            worker.close()
    except (OSError,ValueError,subprocess.SubprocessError):
        pass
    finally:
        _SLOTS.release()


class MediaPlans:
    """Isolated from generic system plans. No worker ever uses the default player."""
    def __init__(self,clock=time.monotonic):
        self._clock=clock
        self._pending={}
        self._lock=threading.Lock()

    def status(self,app):
        return self._start(app,None)

    def preview(self,app,action):
        if type(action) is not str or action not in ACTIONS:
            return denied("UNKNOWN_MEDIA_ACTION")
        return self._start(app,action)

    def _start(self,app,action):
        target=_product(app)
        if target is None:
            return denied("EXPECTED_MEDIA_PLAYER")
        key,images=target
        base={"app":key,"mode":"preview" if action else "read","read_only":True,"global_fallback":False}
        if action:
            base.update(action=action,enabled=action in Plans.enabled())
            if not base["enabled"]:
                return dict(base,ok=True,available=False,reason="ACTION_DISABLED")
        if not _SLOTS.acquire(blocking=False):
            return denied("MEDIA_BUSY")
        worker=None
        kept=False
        try:
            worker=_Worker()
            raw=worker.exchange(dict(images=images,op=action.split(".")[1] if action else "status"))
            pid,info=_preview_status(raw,images)
            if not action:
                return {**base,"ok":True,**info}
            if action not in info["available_actions"]:
                return {**base,**info,"ok":True,"available":False,"reason":"MEDIA_CONTROL_UNAVAILABLE"}
            if action not in info["permitted_actions"]:
                return dict(base,ok=False,enabled=False,error="ACTION_DISABLED")
            with self._lock:
                if any(entry.app==key for entry in self._pending.values()):
                    return denied("PLAYER_PREVIEW_PENDING")
                token="player."+secrets.token_urlsafe(24)
                timer=threading.Timer(_TIMEOUT,self._expire,args=(token,))
                timer.daemon=True
                record=_Pending(key,action,info["state"],pid,self._clock()+_TIMEOUT,worker,timer)
                timer.start()
                self._pending[token]=record
                kept=True
            return {**base,"ok":True,**info,"plan":token,"expires_in":_TIMEOUT}
        except _Refused as exc:
            code=str(exc)
            if code in _MISSING:
                return dict(base,ok=True,available=False,reason=code,available_actions=[],permitted_actions=[])
            return {**base,**denied(code)}
        except Exception:
            return {**base,**denied("MEDIA_READ_FAILED")}
        finally:
            if not kept:
                _close(worker)

    def _expire(self,token):
        with self._lock:
            item=self._pending.pop(token,None)
        if item:
            _close(item.worker,item.timer)

    def close(self):
        with self._lock:
            items,self._pending=self._pending,{}
        for item in items.values():
            _close(item.worker,item.timer)

    def apply(self,plan):
        if type(plan) is not str:
            return denied("INVALID_OR_EXPIRED_PLAN")
        with self._lock:
            item=self._pending.pop(plan,None)
        if not item:
            return denied("INVALID_OR_EXPIRED_PLAN")
        invoked=False
        try:
            with target_lock(item.pid):
                if self._clock()>=item.expires:
                    return denied("INVALID_OR_EXPIRED_PLAN")
                if item.action not in Plans.enabled():
                    return denied("ACTION_DISABLED")
                invoked=True
                result=_result(item.worker.exchange({"phase":"commit"}),item.action,item.state)
                return dict(result,app=item.app,action=item.action,before=item.state,
                            mode="apply",global_fallback=False)
        except TargetLockError as exc:
            return {**denied(exc.code),"outcome_unknown":invoked}
        except Exception:
            return {**denied("MEDIA_RESULT_UNAVAILABLE"),"outcome_unknown":invoked}
        finally:
            _close(item.worker,item.timer)
