"""Operator-approved, state-verifiable native controls with an independent UIA check."""

import ctypes as ct
import json
from pathlib import Path
import subprocess
import sys
import threading
import time

if __name__ == "__main__" and not __package__:
    # Isolated child interpreter. Use the same installed module directory, not cwd.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    __package__ = "bcu"

from . import control_rules as rules
from .control_native import NativeControls
from .scroll import _Stop, _event_report

_GATE = threading.Lock()


def _validate(hwnd, pid, action, child_hwnd, apply, expected, checked, index):
    if (any(type(x) is not int or not 0 < x < 0xFFFFFFFF for x in (hwnd, pid, child_hwnd))
            or hwnd == child_hwnd or 0xFFFF in (hwnd, child_hwnd)
            or type(action) is not str or action not in rules.SUPPORTED or type(apply) is not bool):
        raise _Stop("INVALID_ARGUMENT")
    if ((action == "control.check" and type(checked) is not bool)
            or (action != "control.check" and checked is not None)
            or (action == "control.select" and (type(index) is not int or not 0 <= index <= 999))
            or (action != "control.select" and index is not None)):
        raise _Stop("INVALID_ARGUMENT")
    if (apply and (type(expected) is not dict or not expected)) or (not apply and expected is not None):
        raise _Stop("CONTROL_PREVIEW_REQUIRED")


def _uia(hwnd, pid, limit, child=0):
    folder = ct.create_unicode_buffer(32768)
    if not ct.windll.kernel32.GetSystemDirectoryW(folder, len(folder)):
        raise _Stop("SYSTEM_DIRECTORY_UNAVAILABLE")
    exe = Path(folder.value) / "WindowsPowerShell/v1.0/powershell.exe"
    script = Path(__file__).with_name("control_probe.ps1").read_text("ascii")
    try:
        proc = subprocess.run([str(exe), "-NoProfile", "-NoLogo", "-NonInteractive",
                               "-MTA", "-Command", script],
                              input=json.dumps([hwnd, pid, limit, child]).encode("ascii"),
                              capture_output=True, timeout=5, check=True,
                              creationflags=subprocess.CREATE_NO_WINDOW)
        report = json.loads(proc.stdout.decode("utf-8-sig"))
        if report["ok"] is not True or not isinstance(report["nodes"], list):
            raise ValueError
        return report
    except subprocess.TimeoutExpired:
        raise _Stop("CONTROL_UIA_TIMEOUT") from None
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        raise _Stop("CONTROL_UIA_UNAVAILABLE") from None


def _supports(node, child, action):
    _, role, capability = rules.SUPPORTED[action]
    return (node.get("framework") == "Win32" and node.get("child_hwnd") == child
            and node.get("enabled") is True and node.get("role") == role
            and node.get(capability) is True)


def _inspect(d, hwnd, pid, limit):
    root = d.root(hwnd, pid)
    table, _ = rules.load_rules()
    with d.watch(pid, hwnd) as check:
        report = _uia(hwnd, pid, limit)
        check()
        if d.root(hwnd, pid) != root:
            raise _Stop("TARGET_CHANGED")
        for node in report["nodes"]:
            child = node.get("child_hwnd")
            node["candidate_action"] = None
            node["rule_present"] = False
            if not child or child == hwnd or node.get("framework") != "Win32":
                continue
            try:
                info = d.describe(root, child)
            except _Stop:
                continue
            action = info["action"]
            if action not in rules.SUPPORTED or not _supports(node, child, action):
                continue
            cid = info["control_id"]
            node["control_id"] = cid
            # This is structural evidence only. Labels and item contents are not
            # fetched here. Preview enforces semantics and the expected outcome.
            node["candidate_action"] = action
            node["rule_present"] = bool(
                rules.rule_for(table, root["image"], root["window_class"], cid, action))
        check()
        if d.root(hwnd, pid) != root:
            raise _Stop("TARGET_CHANGED")
        return {**report, "structural_only": True, "rules_configured": bool(table)}


def _execute(d, hwnd, pid, action, child, apply, expected, checked, index):
    _validate(hwnd, pid, action, child, apply, expected, checked, index)
    root = d.root(hwnd, pid)
    info = d.describe(root, child)
    if info["action"] != action:
        raise _Stop("CONTROL_ACTION_MISMATCH")
    cid = info["control_id"]
    table, digest = rules.load_rules()
    rule = rules.rule_for(table, root["image"], root["window_class"], cid, action)
    companion = None

    def unchanged():
        if d.root(hwnd, pid) != root or d.describe(root, child) != info:
            raise _Stop("TARGET_CHANGED")
        if companion and d.result_control(root, rule) != companion:
            raise _Stop("RESULT_CONTROL_CHANGED")

    with d.watch(pid, child) as check:
        unchanged()
        if action == "control.invoke" and d.caption(child) not in rules._REFRESH:
            raise _Stop("BUTTON_NOT_ALLOWED")
        elements = _uia(hwnd, pid, 1, child)["nodes"]
        check()
        unchanged()
        if len(elements) != 1 or not _supports(elements[0], child, action):
            raise _Stop("CONTROL_UIA_MISMATCH")
        if not rule:
            if apply:
                raise _Stop("CONTROL_RULE_REQUIRED")
            return rules.guidance(action, root["window_class"], cid, index)
        if action == "control.invoke":
            companion = d.result_control(root, rule)

        def state(after=False):
            return d.state(info, rule, companion, checked, index, after=after)

        before, requested, count = state()
        guard = {"identity": root, "control": info, "result": companion, "digest": digest,
                 "before": before, "requested": requested, "count": count}
        response = {"ok": True, "action": action, "authorized": True, "control_id": cid,
                    "before": before, "requested": requested,
                    "verification": "result_control" if companion else "control_state",
                    "uia_role": elements[0]["role"]}
        unchanged()
        check()
        if not apply:
            return {**response, "mode": "preview", "guard": guard}
        if guard != expected or rules.load_rules()[1] != digest:
            raise _Stop("CONTROL_PREVIEW_STALE")
        if before != requested:
            if state() != (before, requested, count):
                raise _Stop("CONTROL_PREVIEW_STALE")
            unchanged()
            check()
            d.background_only(pid)
            # A refresh handler can launch an external application. Treat a
            # foreground transition after dispatch as an uncertain outcome.
            d.strict_after_invoke = action == "control.invoke"
            d.apply_one(root, info, requested)
            # No retry or compensating action even if the program is unresponsive.
            for _ in range(10):
                time.sleep(0.015)
                check()
        unchanged()
        after, _, current_count = state(after=True)
        if companion:
            # A refresh may post a follow-up event. Observe the known result
            # without resending the action or waiting past an unexpected state.
            for _ in range(12):
                if after != before:
                    break
                time.sleep(0.05)
                check()
                unchanged()
                after, _, current_count = state(after=True)
        check()
        unchanged()
        if after != requested or current_count != count:
            raise _Stop("CONTROL_READBACK_FAILED")
        return {**response, "mode": "apply", "after": after, "verified": True,
                "changed": before != after}


def _worker(mode, args):
    d = NativeControls()
    try:
        if mode == "inspect":
            _inspection_args(*args)
            result = _inspect(d, *args)
        elif mode == "action":
            result = _execute(d, *args)
        else:
            raise _Stop("INVALID_ARGUMENT")
    except _Stop as exc:
        result = {"ok": False, "error": str(exc), "outcome_unknown": d.write_attempted}
    return {**result, **_event_report(d), "write_attempted": d.write_attempted,
            "focus_changes_seen": d.focus_changes,
            "source_accessibility_events": d.source_accessibility_events,
            "foreground_events": d.foreground_events,
            "foreground_changes_seen": d.foreground_changes}


def _request(mode, args, apply=False):
    try:
        payload = json.dumps(args, allow_nan=False).encode("ascii")
        if len(payload) > 32768:
            raise ValueError
    except (ValueError, RecursionError, TypeError):
        return {"ok": False, "error": "INVALID_ARGUMENT"}
    if sys.platform != "win32":
        return {"ok": False, "error": "WINDOWS_REQUIRED"}
    if not _GATE.acquire(blocking=False):
        return {"ok": False, "error": "CONTROL_BUSY"}
    try:
        cmd = [getattr(sys, "_base_executable", sys.executable), "-I", "-S",
               str(Path(__file__).resolve()), mode]
        proc = subprocess.run(cmd, input=payload, capture_output=True, check=True,
                              timeout=9, creationflags=subprocess.CREATE_NO_WINDOW)
        result = json.loads(proc.stdout)
        if type(result) is not dict or type(result.get("ok")) is not bool:
            raise ValueError
        return result
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "CONTROL_TIMEOUT", "outcome_unknown": apply}
    except (OSError, ValueError, subprocess.SubprocessError):
        return {"ok": False, "error": "CONTROL_WORKER_FAILED", "outcome_unknown": apply}
    finally:
        _GATE.release()


def _inspection_args(hwnd, pid, limit):
    if (any(type(x) is not int or not 0 < x < 0xFFFFFFFF for x in (hwnd, pid))
            or hwnd == 0xFFFF or type(limit) is not int or not 1 <= limit <= 160):
        raise _Stop("INVALID_ARGUMENT")


def inspect_capabilities(hwnd: int, pid: int, limit: int = 60) -> dict:
    """Inspect structural capabilities only. Call inside desktop._with_binding."""
    try:
        _inspection_args(hwnd, pid, limit)
    except _Stop as exc:
        return {"ok": False, "error": str(exc)}
    return _request("inspect", [hwnd, pid, limit])


def control_action(hwnd: int, pid: int, action: str, child_hwnd: int, *, apply=False,
                   expected=None, checked=None, index=None) -> dict:
    """Keep preview guards internal to the server. Never accept them from the model."""
    args = [hwnd, pid, action, child_hwnd, apply, expected, checked, index]
    try:
        _validate(*args)
    except _Stop as exc:
        return {"ok": False, "error": str(exc), "outcome_unknown": False}
    return _request("action", args, apply)


if __name__ == "__main__" and sys.argv[1:] in (["inspect"], ["action"]):
    print(json.dumps(_worker(sys.argv[1], json.load(sys.stdin.buffer))))
