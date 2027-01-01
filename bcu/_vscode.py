"""Read only the documented, short-lived VS Code status fields."""

import json
import os
import re
import time

from ._appfiles import configured_path, read_json_bytes

_SEVERITIES = ("error", "warning", "information", "hint")


def _count(value, minimum=0):
    if type(value) is not int or not minimum <= value <= 2**31 - 1:
        raise ValueError("Invalid VS Code snapshot counter")
    return value


def _counts(data):
    return {key: _count(data[key]) for key in _SEVERITIES}


def _workspace(data):
    total = _counts(data["totals"])
    files = _counts(data["files_by_severity"])
    affected = _count(data["affected_files"])
    if (affected > sum(files.values()) or any(
            files[k] > min(affected, total[k]) or bool(files[k]) != bool(total[k])
            for k in _SEVERITIES)):
        raise ValueError("Inconsistent VS Code diagnostic counters")
    return {
        "coverage": "reported_only",
        "highest_severity": next((k for k in _SEVERITIES if total[k]), None),
        "affected_files": affected,
        "totals": total,
        "files_by_severity": files,
    }


def vscode_snapshot() -> dict:
    """Read an opted-in local extension snapshot. Never return stale editor state."""
    path = configured_path("BCU_VSCODE_SNAPSHOT")
    if not path.exists():
        return {"status": "not_published", "expires_in_seconds": 0}
    try:
        data = json.loads(read_json_bytes(path, 8192).decode("utf-8"))
        if data["schema"] not in ("bcu.vscode.1", "bcu.vscode.2"):
            raise ValueError("Unknown VS Code snapshot format")
        mode = data["mode"]
        if mode == "stopped":
            return {"status": "stopped", "expires_in_seconds": 0}
        if mode != "manual" and os.getenv("BCU_VSCODE_MANUAL_ONLY")=="1":
            return {"status": "manual_only", "expires_in_seconds": 0}
        ttl = {"manual": 300, "live": 30}[mode]
        timestamp = data["updated_ms"]
        now = time.time_ns() // 1_000_000
        if type(timestamp) is not int or not 0 < timestamp <= now:
            raise ValueError("Invalid VS Code snapshot timestamp")
        age = (now - timestamp) // 1000
        result = {"mode": mode, "age_seconds": age, "expires_in_seconds": max(0, ttl - age)}
        if age >= ttl:
            return {**result, "status": "expired"}
        result.update(status="fresh", visible_editors=_count(data["visible_editors"]),
                      workspace_folders=_count(data["workspace_folders"]), active=None)
        result["workspace_diagnostics"] = (
            _workspace(data["workspace_diagnostics"]) if data["schema"] == "bcu.vscode.2" else None
        )
        active = data["active"]
        if active is not None:
            if (type(active["dirty"]) is not bool
                    or not re.fullmatch(r"[a-zA-Z0-9_.+#-]{1,64}", active["language"])):
                raise ValueError("Invalid VS Code editor metadata")
            result["active"] = {
                "language": active["language"], "dirty": active["dirty"],
                "lines": _count(active["lines"], 1), "line": _count(active["line"], 1),
                "column": _count(active["column"], 1),
                "diagnostics": _counts(active["diagnostics"]),
            }
        return result
    except (KeyError, OSError, TypeError, RecursionError, UnicodeError, json.JSONDecodeError):
        raise ValueError("Expected a local snapshot from the BCU VS Code extension") from None
