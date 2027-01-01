"""Windows settings via narrow native APIs. Mutations default to previews."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import sys
from uuid import UUID


# '?' denotes an optional key. Keep this protocol discoverable by MCP clients.
ACTIONS = {
    "capabilities": {},
    "volume.get": {},
    "volume.set": {"percent": "0..100"},
    "volume.mute": {"muted": "bool"},
    "audio.sessions": {},
    "audio.set": {"session": "id from audio.sessions", "percent": "0..100"},
    "audio.mute": {"session": "id from audio.sessions", "muted": "bool"},
    "media.status": {"app?": "source app id"},
    **{f"media.{op}": {"app?": "source app id"} for op in
       ("play", "pause", "toggle", "next", "previous")},
    "brightness.list": {},
    "brightness.set": {"monitor": "id from brightness.list", "percent": "0..100"},
    "input.list": {},
    "input.set": {"pid": "positive int", "hwnd": "positive int", "layout": "HKL from input.list"},
    "wifi.list": {},
    "wifi.connect": {"interface": "GUID from wifi.list", "profile": "saved profile",
                     "allow_disconnect?": "bool (required true for apply)"},
}
READ_ONLY = frozenset({"capabilities", "volume.get", "audio.sessions", "media.status", "brightness.list",
                       "input.list", "wifi.list"})


def _validate(action: str, params: dict, apply: bool) -> None:
    if type(action) is not str or action not in ACTIONS:
        raise ValueError("Unknown action; use capabilities.")
    if type(params) is not dict or type(apply) is not bool:
        raise ValueError("Expected object params and boolean apply.")
    keys = ACTIONS[action]
    required = {k for k in keys if not k.endswith("?")}
    if not required <= params.keys() <= {k.rstrip("?") for k in keys}:
        raise ValueError(f"Expected keys: {list(keys)}")
    for key, value in params.items():
        if key in ("muted", "allow_disconnect"):
            if type(value) is not bool:
                raise ValueError(f"{key} must be a boolean.")
        elif key in ("percent", "pid", "hwnd"):
            lo, hi = {"percent": (0, 100), "pid": (1, 2**32 - 1),
                      "hwnd": (1, 2**63 - 1)}[key]
            if type(value) is not int or not lo <= value <= hi:
                raise ValueError(f"{key} must be an integer in [{lo}, {hi}].")
        elif (type(value) is not str or not value.strip() or len(value) > 512
              or any(ord(c) < 32 or 0xD800 <= ord(c) <= 0xDFFF for c in value)):
            raise ValueError(f"Invalid {key} string.")
        elif key == "interface":
            if str(UUID(value)) != value.lower():
                raise ValueError("Expected canonical interface GUID.")
        elif key == "layout" and not re.fullmatch(r"[0-9a-fA-F]{8}", value):
            raise ValueError("Expected an 8-digit hexadecimal layout.")
        elif key == "session" and not re.fullmatch(r"audio:[a-f0-9]{32}", value):
            raise ValueError("Use an exact session id returned by audio.sessions.")
        elif key == "profile" and len(value.encode("utf-16-le")) > 510:
            raise ValueError("Profile name too long.")
        elif key == "monitor" and not re.fullmatch(r"(?:ddc|wmi|vcp):[a-f0-9]{24}", value):
            raise ValueError("Use an exact monitor id returned by brightness.list.")


def _run_native(action: str, params: dict) -> dict:
    # A monitor driver or COM endpoint may block. Keep native calls out of the MCP
    # server process. Pass only data on stdin, never interpolate text into commands.
    result = subprocess.run(
        [sys.executable, "-I", "-S", str(Path(__file__).with_name("system_win.py"))],
        input=json.dumps([action, params, action not in READ_ONLY]).encode("ascii"), capture_output=True,
        creationflags=subprocess.CREATE_NO_WINDOW, timeout=25, check=True,
    )
    return json.loads(result.stdout)


def system_action(action: str, params: dict, apply: bool = False) -> dict:
    """Read native state or preview a change. apply must be a real bool."""
    try:
        _validate(action, params, apply)
    except ValueError as exc:
        return {"ok": False, "mode": "rejected", "error": "invalid_arguments",
                "message": str(exc), "action": action if type(action) is str else None}
    write = action not in READ_ONLY
    response = {"action": action, "mode": "apply" if write else "read"}
    if action == "capabilities":
        return {**response, "ok": True, "actions": {k: dict(v) for k, v in ACTIONS.items()},
                "read_only": sorted(READ_ONLY), "platform": "Windows",
                "note": "Capabilities describe interfaces, not hardware availability."}
    if write and not apply:
        preview = {**response, "ok": True, "mode": "preview", "params": dict(params),
                   "note": "Validated syntax only; no API invoked or hardware probed."}
        if action == "wifi.connect":
            preview["warning"] = "May interrupt remote access. Require allow_disconnect=true."
        elif action == "input.set":
            preview["note"] = ("Layout only. Windows global mode blocks per-window changes. "
                               "For Unicode content prefer bcu_text_preview, which never switches layouts.")
        return preview
    if action == "wifi.connect" and not params.get("allow_disconnect"):
        return {**response, "ok": False, "mode": "rejected", "error": "disconnect_risk",
                "message": "Changing Wi-Fi can interrupt remote access. Confirm allow_disconnect."}
    if os.name != "nt":
        return {**response, "ok": False, "error": "unsupported_platform",
                "message": "Native settings require Windows."}
    try:
        return {**response, **_run_native(action, params)}
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        return {**response, "ok": False, "error": "worker_failed",
                "message": type(exc).__name__, "outcome_unknown": write}
