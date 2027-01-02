"""Explicitly scoped actions for a packaged, renamed Electron desktop host."""

from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path, PureWindowsPath
import secrets
import subprocess
import sys
import threading

from . import chromium_rules as policy
from . import electron_native as stock
from .chromium_rules import CHROMIUM_ACTIONS, valid
from .policy import denied
from .scroll import _Stop


ACTIONS = CHROMIUM_ACTIONS
_KEY = secrets.token_bytes(32)
_GATE = threading.Lock()
_ERRORS = stock._STOP_CODES | {
    "CHROMIUM_CONNECTION_UNAVAILABLE",
    "SINGLE_DOCUMENT_REQUIRED", "LOGICAL_FOCUS_CHANGED", "UNSAFE_DISCLOSURE",
    "BAD_SUMMARY", "BAD_PANEL", "PANEL_STATE_MISMATCH", "ALREADY_AT_TARGET",
    "BAD_OPERATION", "UNSAFE_SCROLL", "UNSAFE_INPUT",
    "SELECTION_CHANGED", "UNSAFE_SELECTION", "SELECTION_NOT_VERIFIED",
}
_UNITS = {"chromium.scroll": "vertical_percent", "chromium.append": "utf16_length",
          "chromium.expand": "expanded", "chromium.select": "target_selected"}


def _script(guard=None):
    shared = Path(stock.__file__).resolve()
    if guard is None:
        base = shared.with_suffix(".ps1").read_text("ascii")
        guard, marker, _ = base.partition("# BEGIN STRICT COM WORKER")
        if not marker:
            raise _Stop("GUARD_UNAVAILABLE")
    # Only installed module paths, never paths supplied by clients or rules.
    sources = [shared.with_suffix(".cs"), Path(__file__).resolve().with_suffix(".cs")]
    operands = ["[IO.File]::ReadAllText('" + str(p).replace("'", "''") + "')" for p in sources]
    worker = Path(__file__).with_suffix(".ps1").read_text("ascii")
    return guard + "\nAdd-Type -TypeDefinition (" + " + [char]10 + ".join(operands) + ")\n" + worker


def _invoke(request):
    import win32api
    ps = Path(win32api.GetSystemDirectory()) / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    result = subprocess.run(
        [str(ps), "-NoLogo", "-NoProfile", "-NonInteractive", "-MTA", "-Command", _script()],
        input=json.dumps(request, allow_nan=False).encode("ascii"),
        capture_output=True, check=True, timeout=14, creationflags=subprocess.CREATE_NO_WINDOW,
    )
    if len(result.stdout) > 196608:
        raise _Stop("INVALID_CHROMIUM_RESULT")
    return json.loads(result.stdout.decode("utf-8-sig"))


def _check_host(root):
    import win32api
    path = Path(root["image"])
    if root["window_class"] != "Chrome_WidgetWin_1" or policy.browser_name(path.name):
        raise _Stop("APP_OR_BROWSER_ROUTE_REQUIRED")
    # Reject a renamed browser by its embedded original file name or product.
    try:
        for lang, page in win32api.GetFileVersionInfo(str(path), r"\VarFileInfo\Translation"):
            block = "\\StringFileInfo\\%04x%04x\\" % (lang, page)
            for field in ("OriginalFilename", "ProductName"):
                try:
                    value = win32api.GetFileVersionInfo(str(path), block + field).casefold()
                except (win32api.error, AttributeError):
                    continue
                if ((policy.browser_name(value) and value != "electron.exe")
                        or value in ("google chrome", "microsoft edge", "chromium", "brave", "firefox")
                        or "webview2" in value):
                    raise _Stop("APP_OR_BROWSER_ROUTE_REQUIRED")
    except win32api.error:
        pass  # Read-only metadata can be incomplete. Writes also require package proof.


def _authorize(root, action, params, guard):
    rules, digest = policy.rules()
    rule = rules.get(params["rule"])
    if (not rule or rule["action"] != action or rule["window_class"] != root["window_class"]
            or PureWindowsPath(rule["executable"]) != PureWindowsPath(root["image"])):
        raise _Stop("CHROMIUM_RULE_REQUIRED")
    stamp = hashlib.blake2s(json.dumps([root, digest, action, params], sort_keys=True).encode("ascii"),
                            key=_KEY).hexdigest()
    if guard is not None and (type(guard) is not dict or set(guard) != {"stamp", "identity"}
                              or guard["stamp"] != stamp or type(guard["identity"]) is not str
                              or not policy._DIGEST.fullmatch(guard["identity"])):
        raise _Stop("PREVIEW_STALE")
    document = policy.verify_package(root, rule)
    request = {k: rule.get(k, "") for k in ("action", "role", "automation_id", "selector",
                                           "parent_id", "panel_id", "caption")}
    if action == "chromium.select":
        request["panel_id"] = rule["from_id"]
    request.update(document=document, text=params.get("text", ""),
                   number=params.get("lines", int(params.get("expanded", False))))
    if guard is not None:
        request["identity"] = guard["identity"]
    return request, stamp


def _inventory(report, limit):
    rows, documents = report["nodes"], report["documents"]
    if (type(rows) is not list or len(rows) > limit or type(report["truncated"]) is not bool
            or type(documents) is not int or not 0 <= documents <= 4096):
        raise _Stop("INVALID_CHROMIUM_RESULT")
    nodes = []
    roles = ("Document", "Button", "Edit", "ListItem", "List", "Group", "Pane")
    for row in rows:
        if (row["role"] not in roles or any(
                row[k] != "" and not policy._DIGEST.fullmatch(row[k]) for k in ("selector", "id_hash"))):
            raise _Stop("INVALID_CHROMIUM_RESULT")
        patterns = [name for name in ("scroll", "value", "expand", "selection", "invoke")
                    if row.get(name) is True]
        selector = row["selector"]
        unique = (bool(selector) and not report["truncated"] and documents == 1
                  and sum(x["selector"] == selector for x in rows) == 1)
        nodes.append(dict(role=row["role"], id_hash=row["id_hash"], selector=selector,
                          enabled=row.get("enabled") is True, offscreen=row.get("offscreen") is not False,
                          focusable=row.get("focusable") is not False, patterns=patterns,
                          unique_in_view=unique))
    return {"nodes": nodes, "truncated": report["truncated"], "document_count": documents,
            "candidate_only": True, "write_authorized": False}


def _validate(result, phase):
    if result.get("ok") is not True:
        code = result.get("error")
        raise _Stop(code if code in _ERRORS else "CHROMIUM_PROVIDER_REFUSED")
    stock._validate(result, phase)


def _perform(root, action, params, guard, limit, invoke):
    phase = "inspect" if not action else "preview" if guard is None else "apply"
    request = dict(hwnd=root["hwnd"], pid=root["pid"], birth=root["birth"],
                   executable=root["image"], phase=phase, limit=limit)
    if action:
        payload, stamp = _authorize(root, action, params, guard)
        request.update(payload)
    report = invoke(request)
    _validate(report, phase)
    result = dict(ok=True, mode=phase, client="CUIAutomation8", auto_focus=False)
    if phase == "inspect":
        return dict(result, **_inventory(report, limit))
    before = report["before"]
    if type(before) not in (int, float) or not math.isfinite(before):
        raise _Stop("INVALID_CHROMIUM_RESULT")
    result.update(action=action, rule=params["rule"], before=before, unit=_UNITS[action])
    if phase == "preview":
        if not policy._DIGEST.fullmatch(report["identity"]):
            raise _Stop("INVALID_CHROMIUM_RESULT")
        return dict(result, guard={"stamp": stamp, "identity": report["identity"]})
    after = report["after"]
    if (not policy._DIGEST.fullmatch(report["post_identity"])
            or type(after) not in (int, float) or not math.isfinite(after)):
        raise _Stop("INVALID_CHROMIUM_RESULT")
    if action == "chromium.append":
        if after - before != len(params["text"].encode("utf-16-le")) // 2:
            raise _Stop("TEXT_READBACK_FAILED")
    elif action == "chromium.scroll":
        if not (0 <= after <= 100 and (after - before) * params["lines"] > 0):
            raise _Stop("SCROLL_READBACK_FAILED")
    elif action == "chromium.select":
        if before != 0 or after != 1:
            raise _Stop("SELECTION_NOT_VERIFIED")
        result["scope"] = "audited_selection_package_only"
    elif before not in (0, 1) or before == after or after != int(params["expanded"]):
        raise _Stop("PANEL_STATE_MISMATCH")
    observed = invoke(dict(request, phase="verify", text="", identity=report["post_identity"]))
    _validate(observed, "verify")
    if observed["after"] != after:
        raise _Stop("READBACK_MISMATCH")
    _authorize(root, action, params, guard)
    return dict(result, verified=True, after=after, independent_readback=True)


def _scoped(hwnd, pid, limit, action=None, params=None, guard=None):
    if (type(limit) is not int or not 1 <= limit <= 160
            or any(type(v) is not int or not 0 < v < 0xFFFFFFFF for v in (hwnd, pid))
            or hwnd == 0xFFFF):
        return denied("INVALID_ARGUMENT")
    if sys.platform != "win32":
        return denied("WINDOWS_REQUIRED")
    if not _GATE.acquire(blocking=False):
        return denied("CHROMIUM_BUSY")
    attempted = False
    try:
        from .control_native import NativeControls
        desktop = NativeControls()
        root = desktop.root(hwnd, pid)
        _check_host(root)
        desktop.strict_after_invoke = action in ("chromium.expand", "chromium.select")
        with desktop.watch(pid, hwnd) as check:
            def invoke(request):
                nonlocal attempted
                check()
                if desktop.root(hwnd, pid) != root:
                    raise _Stop("TARGET_CHANGED")
                if request["phase"] == "apply":
                    attempted = desktop.write_attempted = True
                report = _invoke(request)
                if request["phase"] == "apply" and report.get("attempted") is False:
                    attempted = False
                check()
                if desktop.root(hwnd, pid) != root:
                    raise _Stop("TARGET_CHANGED")
                return report

            result = _perform(root, action, params, guard, limit, invoke)
            check()
        return dict(result, foreground_changes_seen=desktop.foreground_changes,
                    focus_changes_seen=desktop.focus_changes, concurrency=desktop.concurrency)
    except _Stop as exc:
        return {**denied(str(exc)), "outcome_unknown": attempted}
    except subprocess.TimeoutExpired:
        return {**denied("CHROMIUM_TIMEOUT"), "outcome_unknown": attempted}
    except Exception:
        return {**denied("CHROMIUM_UNAVAILABLE"), "outcome_unknown": attempted}
    finally:
        _GATE.release()


def inspect_chromium(hwnd: int, pid: int, limit: int = 80) -> dict:
    """Read sanitized UIA hints only, even when the host has no authorized rule."""
    return _scoped(hwnd, pid, limit)


def chromium_action(window, action, params, guard=None):
    if not valid(action, params):
        return denied("INVALID_CHROMIUM_ARGUMENT")
    if window.class_name != "Chrome_WidgetWin_1" or policy.browser_name(window.executable):
        return denied("APP_OR_BROWSER_ROUTE_REQUIRED")
    return _scoped(window.hwnd, window.pid, 160, action, params, guard)
