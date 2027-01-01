"""Controlled background operations on reviewed native owner-drawn and tree controls."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    __package__ = "bcu"

from . import scroll
from .owner_native import OwnerControls, State
from .owner_rules import ACTIONS, authorize, candidates, rule_count, valid

__all__ = ["ACTIONS", "candidates", "owner_action", "rule_count", "valid"]
_Stop = scroll._Stop


def _operation(action, params, state):
    if action == "owner.scroll":
        before = state["top"]
        requested = max(0, min(state["maximum"], before + params["lines"]))
        return before, requested, requested != before
    if action == "owner.select":
        before = state["selected"]
        return before, params["index"], params["index"] != before
    if action == "owner.reveal":
        index = params["index"]
        top = state["top"]
        return top, index, not top <= index < top + state["page"]
    expanded = action == "owner.expand"
    return state["expanded"], expanded, state["expanded"] != expanded


def _verified(action, prior, after, requested):
    # Never publish the tree's native handles or the identities of other rows.
    if action == "owner.select":
        if ({**prior, "selected": requested, "top": after["top"]} != after
                or not 0 <= after["top"] <= prior["maximum"]):
            raise _Stop("OWNER_SELECTION_READBACK_FAILED")
        return dict(after=after["selected"], first_line=after["top"])
    if action in ("owner.scroll", "owner.reveal"):
        top = after["top"]
        if {**prior, "top": top} != after:
            raise _Stop("OWNER_VIEW_OR_SELECTION_CHANGED")
        if action == "owner.reveal":
            if not top <= requested < top + after["page"]:
                raise _Stop("OWNER_REVEAL_READBACK_FAILED")
            return dict(after=top, visible=True, selection_preserved=True, focus_item_preserved=True)
        if top != requested:
            raise _Stop("OWNER_SCROLL_READBACK_FAILED")
        return dict(after=top, selection_preserved=True)
    if {**prior, "expanded": requested} != after:
        raise _Stop("OWNER_TREE_READBACK_FAILED")
    return dict(after=after["expanded"], selection_preserved=True)


def _transaction(d, hwnd, pid, child, action, params, guard):
    root, identity = d.identify(hwnd, pid, child)
    kind, cid = identity["class_name"], identity["chain"][0][3]
    rules_digest = authorize(root, cid, kind, action, params)
    with d.watch(pid, child) as check:
        def confirm():
            check()
            if d.identify(hwnd, pid, child) != (root, identity):
                raise _Stop("OWNER_TARGET_CHANGED")
            d.background_only(pid)
            check()

        control = State(d, child, kind, check)
        confirm()
        prior = control.read(action, params)
        before, requested, change = _operation(action, params, prior)
        response = dict(ok=True, authorized=True, class_name=kind, control_id=cid, action=action,
                        count=prior["count"], before=before, requested=requested,
                        change_needed=change, mode="preview" if guard is None else "apply")
        # The fingerprint contains the rule version, exact target, opaque native
        # handles and state. Only the digest reaches the in-memory plan store.
        value = [root, identity, rules_digest, action, params, prior]
        signature = hashlib.sha256(json.dumps(value, sort_keys=True).encode("ascii")).hexdigest()
        confirm()
        if guard is None:
            return {**response, "guard": {"state": signature}}
        if guard != {"state": signature}:
            raise _Stop("OWNER_PREVIEW_STALE")
        if control.read(action, params) != prior:
            raise _Stop("OWNER_PREVIEW_STALE")
        if authorize(root, cid, kind, action, params) != rules_digest:
            raise _Stop("OWNER_RULES_CHANGED")
        confirm()
        if change:
            control.change(action, prior, requested)
            for _ in range(8):
                time.sleep(.012)
                check()
        confirm()
        after = control.read(action, params)
        confirm()
        if not change and prior != after:
            raise _Stop("OWNER_PREVIEW_STALE")
        return {**response, **_verified(action, prior, after, requested),
                "verified": True, "changed": change}


def _validate(hwnd, pid, action, params, guard):
    if (not valid(action, params) or type(hwnd) is not int or not 0 < hwnd < 0xffffffff
            or hwnd == 0xffff or hwnd == params["child_hwnd"] or type(pid) is not int
            or not 0 < pid <= 0xffffffff):
        raise _Stop("INVALID_OWNER_ARGUMENTS")
    if guard is not None and (type(guard) is not dict or set(guard) != {"state"}
                              or type(guard["state"]) is not str
                              or not re.fullmatch("[0-9a-f]{64}", guard["state"])):
        raise _Stop("OWNER_PREVIEW_REQUIRED")
    if action not in {part.strip() for part in os.getenv("BCU_WINDOW_ACTIONS", "").split(",")}:
        raise _Stop("ACTION_DISABLED")
    if not os.environ.get("BCU_OWNER_RULES"):
        raise _Stop("OWNER_RULE_REQUIRED")


def _worker(hwnd, pid, action, params, guard):
    d = OwnerControls()
    try:
        _validate(hwnd, pid, action, params, guard)
        if pid == os.getpid():
            raise _Stop("OWNER_TARGET_CHANGED")
        result = _transaction(d, hwnd, pid, params["child_hwnd"], action, params, guard)
    except Exception as exc:
        result = dict(ok=False, error=str(exc) if isinstance(exc, _Stop) else "OWNER_UNAVAILABLE",
                      outcome_unknown=d.write_attempted)
    return {**result, **scroll._event_report(d), "write_attempted": d.write_attempted,
            "foreground_changes_seen": d.foreground_changes, "focus_changes_seen": d.focus_changes,
            "list_item_focus_events": d.list_item_focus_events}


def owner_action(window, action, params, guard=None):
    """Called inside the host binding, plan policy and target-PID lock."""
    try:
        _validate(window.hwnd, window.pid, action, params, guard)
    except _Stop as exc:
        return dict(ok=False, error=str(exc), outcome_unknown=False)
    if sys.platform != "win32":
        return dict(ok=False, error="WINDOWS_REQUIRED", outcome_unknown=False)
    cmd = [getattr(sys, "_base_executable", sys.executable), "-I", "-S",
           str(Path(__file__).resolve()), "--worker"]
    try:
        child = subprocess.run(
            cmd, input=json.dumps([window.hwnd, window.pid, action, params, guard]).encode("ascii"),
            capture_output=True, check=True, timeout=6, creationflags=subprocess.CREATE_NO_WINDOW)
        result = json.loads(child.stdout)
        if type(result) is not dict or type(result.get("ok")) is not bool:
            raise ValueError
        return result
    except subprocess.TimeoutExpired:
        return dict(ok=False, error="OWNER_TIMEOUT", outcome_unknown=guard is not None)
    except (OSError, ValueError, subprocess.SubprocessError):
        return dict(ok=False, error="OWNER_WORKER_FAILED", outcome_unknown=guard is not None)


if __name__ == "__main__" and sys.argv[1:] == ["--worker"]:
    print(json.dumps(_worker(*json.load(sys.stdin.buffer))))
