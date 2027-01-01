"""Bound UIA for an exact, pinned Electron runtime and operator-approved local documents."""

from __future__ import annotations

import hashlib
from html.parser import HTMLParser
import json
import math
import ntpath
import os
from pathlib import Path, PureWindowsPath
import re
import secrets
import stat
import subprocess
import sys
import threading

from ._appfiles import configured_path, read_json_bytes
from .policy import denied
from . import scroll


ACTIONS = frozenset({"electron.append", "electron.scroll"})
_CLASS = "Chrome_WidgetWin_1"
# Verified x64 Electron 41.0.0 distribution, not any executable with a Chromium class.
_EXE_HASH = "456cb634c74c746e6b9672ce691a91b7d4a7d6342083a4dfabe155f61d83f061"
_ROLE = {"electron.append": "Edit", "electron.scroll": "Group"}
_FIELDS = {"rule", "action", "window_class", "executable", "document", "document_sha256",
           "role", "automation_id", "selector"}
_HEX = re.compile(r"[a-f0-9]{64}")
_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,63}")
_STOP_CODES = {
    "AUTO_FOCUS_UNSAFE", "FOCUS_GUARD", "BAD_TARGET", "CONTROL_NOT_UNIQUE", "CONTROL_NOT_FOUND",
    "TARGET_CHANGED", "LOCAL_DOCUMENT_REQUIRED", "DOCUMENT_MISMATCH", "DOCUMENT_AMBIGUOUS",
    "DOCUMENT_MISSING", "PREVIEW_STALE", "READBACK_MISMATCH", "PATTERN_UNAVAILABLE",
    "FOREIGN_ANCESTOR", "UNBOUND_ANCESTRY", "TREE_TOO_LARGE", "TEXT_MODEL_MISMATCH",
    "END_POSITION_UNAVAILABLE", "CARET_NOT_AT_END", "UNSAFE_TEXT", "NOT_A_TEXTBOX", "READ_ONLY",
    "SCROLL_UNAVAILABLE", "SCROLL_BOUNDARY", "SELECTOR_CHANGED", "TEXT_READBACK_FAILED",
    "SCROLL_READBACK_FAILED", "EMPTY_VALUE_UNVERIFIED",
}
_KEY = secrets.token_bytes(32)
_GATE = threading.Lock()
_Stop = scroll._Stop


def valid(action, params):
    if type(action) is not str or action not in ACTIONS or type(params) is not dict:
        return False
    field = "text" if action == "electron.append" else "lines"
    if (set(params) != {"rule", field} or type(params["rule"]) is not str
            or not _NAME.fullmatch(params["rule"])):
        return False
    value = params[field]
    if field == "lines":
        return type(value) is int and value in (-1, 1)
    return type(value) is str and 1 <= len(value) <= 128 and value.isprintable() and bool(value.strip())


def _unique(pairs):
    result = {}
    for k, v in pairs:
        if k in result:
            raise ValueError
        result[k] = v
    return result


def _local(value):
    path = PureWindowsPath(value)
    if (not path.is_absolute() or not re.fullmatch(r"[A-Za-z]:", path.drive)
            or any(part == ".." or part.endswith((".", " ")) or not part.isprintable()
                   or set(part) & set('*?:"|<>') for part in path.parts[1:])
            or (ntpath.isreserved(value) if hasattr(ntpath, "isreserved") else path.is_reserved())):
        raise ValueError
    return path


def parse_rules(raw):
    doc = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique)
    if (type(doc) is not dict or set(doc) != {"version", "rules"}
            or type(doc["version"]) is not int or doc["version"] != 1
            or type(doc["rules"]) is not list or len(doc["rules"]) > 64):
        raise ValueError
    seen, rules = set(), {}
    for item in doc["rules"]:
        if (type(item) is not dict or set(item) != _FIELDS
                or any(type(value) is not str for value in item.values())
                or not _NAME.fullmatch(item["rule"]) or item["rule"] in rules
                or item["action"] not in ACTIONS or item["role"] != _ROLE[item["action"]]
                or item["window_class"] != _CLASS or not _NAME.fullmatch(item["automation_id"])
                or not _HEX.fullmatch(item["selector"]) or not _HEX.fullmatch(item["document_sha256"])):
            raise ValueError
        exe, path = _local(item["executable"]), _local(item["document"])
        key = (exe, path, item["automation_id"])
        if exe.name.lower() != "electron.exe" or path.suffix.lower() not in (".html", ".htm") or key in seen:
            raise ValueError
        seen.add(key)
        rules[item["rule"]] = item
    return rules, hashlib.sha256(raw).hexdigest()


def _rules():
    if not os.getenv("BCU_ELECTRON_RULES"):
        return {}, ""
    try:
        return parse_rules(read_json_bytes(configured_path("BCU_ELECTRON_RULES"), 65536))
    except (OSError, ValueError, TypeError, RecursionError):
        raise _Stop("INVALID_ELECTRON_RULES") from None


class _DeclaredTarget(HTMLParser):
    """Require a matching static native input or scroll region in the pinned HTML."""
    def __init__(self, rule):
        super().__init__()
        self.rule = rule
        self.matches = []

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        if fields.get("id") != self.rule["automation_id"]:
            return
        allowed = (len(fields) == len(attrs)
                   and not set(fields) & {"disabled", "readonly", "hidden", "contenteditable"}
                   and not any(name.startswith("on") for name in fields))
        if self.rule["action"] == "electron.append":
            allowed = (allowed and tag == "input" and fields.get("type", "text") == "text"
                       and fields.get("role", "textbox") == "textbox"
                       and fields.get("autocomplete") in (None, "off"))
        else:
            allowed = allowed and tag in ("div", "section") and fields.get("role") == "region"
        self.matches.append(allowed)


def _check_file(path):
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or path.resolve(strict=True) != path):
        raise _Stop("UNSAFE_ELECTRON_FILE")
    if sys.platform == "win32":
        import ctypes
        if ctypes.WinDLL("kernel32").GetDriveTypeW(path.anchor) != 3:
            raise _Stop("LOCAL_FIXED_DRIVE_REQUIRED")
    return info


def _document(item):
    path = Path(item["document"])
    if _check_file(path).st_size > 2 * 1024 * 1024:
        raise _Stop("DOCUMENT_TOO_LARGE")
    with path.open("rb") as stream:
        raw = stream.read(2 * 1024 * 1024 + 1)
    if hashlib.sha256(raw).hexdigest() != item["document_sha256"]:
        raise _Stop("DOCUMENT_CHANGED")
    parsed = _DeclaredTarget(item)
    parsed.feed(raw.decode("utf-8-sig"))
    parsed.close()
    if parsed.matches != [True]:
        raise _Stop("UNSAFE_HTML_CONTROL")


def _runtime(root):
    path = Path(root["image"])
    if root["window_class"] != _CLASS or path.name.lower() != "electron.exe":
        raise _Stop("EXPECTED_STOCK_ELECTRON")
    if _check_file(path).st_size != 222836224:
        raise _Stop("UNVERIFIED_ELECTRON_RUNTIME")
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != _EXE_HASH:
            raise _Stop("UNVERIFIED_ELECTRON_RUNTIME")


def _authorize(root, action, params, guard):
    rules, digest = _rules()
    match = rules.get(params["rule"])
    if (not match or match["action"] != action or root["window_class"] != match["window_class"]
            or PureWindowsPath(root["image"]) != PureWindowsPath(match["executable"])):
        raise _Stop("ELECTRON_RULE_REQUIRED")
    _document(match)
    stamp = hashlib.blake2s(json.dumps([root, digest, action, params], sort_keys=True).encode("ascii"),
                            key=_KEY).hexdigest()
    request = dict(action=action, document=match["document"], selector=match["selector"],
                   automation_id=match["automation_id"], text=params.get("text", ""),
                   lines=params.get("lines", 0))
    if guard is not None:
        if (type(guard) is not dict or set(guard) != {"stamp", "identity"}
                or guard["stamp"] != stamp or type(guard["identity"]) is not str
                or not _HEX.fullmatch(guard["identity"])):
            raise _Stop("PREVIEW_STALE")
        request["identity"] = guard["identity"]
    return request, stamp


def _script():
    com = Path(__file__).with_suffix(".cs").read_text("ascii")
    body = Path(__file__).with_suffix(".ps1").read_text("ascii")
    return "$ErrorActionPreference='Stop'\nAdd-Type -TypeDefinition @'\n" + com + "\n'@\n" + body


def _run(request):
    import win32api
    command = Path(win32api.GetSystemDirectory()) / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    process = subprocess.run(
        [str(command), "-NoLogo", "-NoProfile", "-NonInteractive", "-MTA", "-Command", _script()],
        input=json.dumps(request, allow_nan=False).encode("ascii"), capture_output=True,
        creationflags=subprocess.CREATE_NO_WINDOW, check=True, timeout=12,
    )
    if len(process.stdout) > 65536:
        raise _Stop("INVALID_ELECTRON_RESULT")
    return json.loads(process.stdout.decode("utf-8-sig"))


def _validate(report, phase):
    if report.get("ok") is not True:
        code = report.get("error")
        raise _Stop(code if code in _STOP_CODES else "ELECTRON_PROVIDER_REFUSED")
    if (report.get("auto_focus") is not False or report.get("attempted") is not (phase == "apply")
            or report.get("checks", 0) < 2 or report.get("focus_events") != 0
            or report.get("foreground_events") != 0 or report.get("initially_active") is not False
            or report.get("activation_changed") is not False or report.get("keyboard_focus_changed") is not False):
        raise _Stop("ELECTRON_GUARD_FAILED")


def _inventory(report, limit):
    rows = report["nodes"]
    if type(rows) is not list or len(rows) > limit or type(report["truncated"]) is not bool:
        raise _Stop("INVALID_ELECTRON_RESULT")
    controls = []
    for row in rows:
        if (row["role"] not in _ROLE.values() or not _HEX.fullmatch(row["selector"])
                or not _HEX.fullmatch(row["id_hash"])):
            raise _Stop("INVALID_ELECTRON_RESULT")
        controls.append(dict(role=row["role"], selector=row["selector"], id_hash=row["id_hash"],
                             enabled=bool(row["enabled"]), offscreen=bool(row["offscreen"])))
    return dict(nodes=controls, truncated=report["truncated"])


def _perform(root, action, params, guard, limit, invoke):
    phase = "inspect" if not action else ("preview" if guard is None else "apply")
    request = dict(hwnd=root["hwnd"], pid=root["pid"], birth=root["birth"],
                   executable=root["image"], phase=phase, limit=limit)
    if action:
        approved, stamp = _authorize(root, action, params, guard)
        request.update(approved)
    report = invoke(request)
    _validate(report, phase)
    base = dict(ok=True, mode=phase, client="CUIAutomation8", framework="Chrome", auto_focus=False)
    if phase == "inspect":
        return dict(base, window_class=_CLASS, **_inventory(report, limit))
    before = report["before"]
    if type(before) not in (int, float) or not math.isfinite(before):
        raise _Stop("INVALID_ELECTRON_RESULT")
    response = dict(base, action=action, rule=params["rule"], before=before,
                    unit="utf16_length" if action == "electron.append" else "vertical_percent")
    if phase == "preview":
        if not _HEX.fullmatch(report["identity"]):
            raise _Stop("INVALID_ELECTRON_RESULT")
        return dict(response, guard={"stamp": stamp, "identity": report["identity"]})
    if not _HEX.fullmatch(report["post_identity"]):
        raise _Stop("INVALID_ELECTRON_RESULT")
    after = report["after"]
    if type(after) not in (int, float) or not math.isfinite(after):
        raise _Stop("INVALID_ELECTRON_RESULT")
    if action == "electron.append":
        if after - before != len(params["text"].encode("utf-16-le")) // 2:
            raise _Stop("TEXT_READBACK_FAILED")
    elif not (0 <= after <= 100 and (after - before) * params["lines"] > 0):
        raise _Stop("SCROLL_READBACK_FAILED")
    verified = invoke(dict(request, phase="verify", text="", identity=report["post_identity"]))
    _validate(verified, "verify")
    if verified["after"] != after:
        raise _Stop("READBACK_MISMATCH")
    _authorize(root, action, params, guard)  # File or policy replacement during a call.
    return dict(response, verified=True, after=after, independent_readback=True)


def _scoped(hwnd, pid, limit, action=None, params=None, guard=None):
    if (type(limit) is not int or not 1 <= limit <= 160
            or any(type(n) is not int or not 0 < n < 0xFFFFFFFF for n in (hwnd, pid)) or hwnd == 65535):
        return denied("INVALID_ARGUMENT")
    if sys.platform != "win32":
        return denied("WINDOWS_REQUIRED")
    if not _GATE.acquire(blocking=False):
        return denied("ELECTRON_BUSY")
    attempted = False
    try:
        from .control_native import NativeControls
        desktop = NativeControls()
        root = desktop.root(hwnd, pid)
        _runtime(root)
        with desktop.watch(pid, hwnd) as check:
            def invoke(request):
                nonlocal attempted
                check()
                if desktop.root(hwnd, pid) != root:
                    raise _Stop("TARGET_CHANGED")
                if request["phase"] == "apply":
                    attempted = True
                result = _run(request)
                if request["phase"] == "apply" and result.get("attempted") is False:
                    attempted = False
                check()
                if desktop.root(hwnd, pid) != root:
                    raise _Stop("TARGET_CHANGED")
                return result

            result = _perform(root, action, params, guard, limit, invoke)
            check()
        return dict(result, foreground_changes_seen=desktop.foreground_changes,
                    focus_changes_seen=desktop.focus_changes, concurrency=desktop.concurrency)
    except _Stop as exc:
        return {**denied(str(exc)), "outcome_unknown": attempted}
    except subprocess.TimeoutExpired:
        return {**denied("ELECTRON_TIMEOUT"), "outcome_unknown": attempted}
    except Exception:
        return {**denied("ELECTRON_UNAVAILABLE"), "outcome_unknown": attempted}
    finally:
        _GATE.release()


def inspect_electron(hwnd: int, pid: int, limit: int = 80) -> dict:
    """List anonymous selectors in one explicitly bound stock Electron local document."""
    return _scoped(hwnd, pid, limit)


def electron_action(window, action: str, params: dict, guard=None) -> dict:
    """Dispatch only the two typed actions. A server-held plan is required for a write."""
    if not valid(action, params):
        return denied("INVALID_ELECTRON_ARGUMENT")
    if window.class_name != _CLASS or window.executable.lower() != "electron.exe":
        return denied("EXPECTED_STOCK_ELECTRON")
    return _scoped(window.hwnd, window.pid, 160, action, params, guard)
