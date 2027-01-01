"""Read-only, anonymous hardware prerequisites. Never grants or tests write access."""

from __future__ import annotations

import ctypes as ct
import json
from pathlib import Path
import re
import subprocess
import sys

if __name__ == "__main__" and sys.argv[1:] == ["--wifi-counts"]:
    # Isolated base interpreter, without third-party packages.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bcu import system_win as win
from bcu.system import system_action


FEATURES = ("brightness", "input", "wifi", "media")
_MEDIA_ACTIONS = ("play", "pause", "toggle", "next", "previous")
_POLICY = {"read_only": True, "write_verified": False, "authorization_checked": False}


def _report(feature, counts, reasons=(), actions=(), *, unknown=False, **flags):
    reasons = sorted(set(reasons))
    if unknown:
        state = "unknown"
        actions = ()
    elif actions:
        state = "limited" if reasons else "available"
    else:
        state = "blocked"
    return {"ok": not unknown, "feature": feature, "state": state,
            "counts": counts, "reasons": reasons, "candidate_actions": list(actions),
            **flags, **_POLICY}


def _unknown(feature, reason):
    return _report(feature, {}, [reason], unknown=True)


def _brightness(data):
    if data.get("ok") is not True:
        return _unknown("brightness", "DISPLAY_QUERY_FAILED")
    counts = {"wmi": 0, "ddc": 0, "vcp": 0}
    reasons = set()
    for monitor in data["monitors"]:
        backend = {"WMI": "wmi", "DDC/CI": "ddc",
                   "DDC/CI VCP 0x10": "vcp"}.get(monitor.get("method"))
        if not backend:
            reasons.add("UNKNOWN_MONITOR_METHOD")
            continue
        counts[backend] += 1
    counts["endpoints"] = sum(counts.values())
    failed = data.get("unavailable", {})
    if "wmi" in failed:
        error = str(failed["wmi"]).lower().replace("_", "")
        reasons.add({"wmiaccessdenied": "WMI_DENIED", "wminotsupported": "WMI_UNSUPPORTED",
                     "wminotfound": "WMI_NOT_FOUND"}.get(error, "WMI_UNAVAILABLE"))
    if "ddc" in failed:
        reasons.add("DDC_QUERY_FAILED")
    diagnostics = data.get("display_diagnostics", [])
    counts["external_probe_failures"] = len(diagnostics)
    for item in diagnostics:
        if "reason" in item:
            reasons.add({"missing_display_identity": "DISPLAY_IDENTITY_UNAVAILABLE",
                         "ambiguous_or_no_physical_monitor": "NO_UNIQUE_PHYSICAL_MONITOR",
                         "no_physical_handle": "PHYSICAL_HANDLE_UNAVAILABLE"
                         }.get(item["reason"], "DISPLAY_QUERY_FAILED"))
        for method in ("ddc", "vcp"):
            if method not in item:
                continue
            message = str(item[method]).lower()
            category = next((label for fragment, label in (
                ("access denied", "DENIED"), ("not supported", "UNSUPPORTED"),
                ("not a settable", "READ_ONLY"), ("invalid brightness range", "INVALID_RANGE"),
            ) if fragment in message), "READ_FAILED")
            reasons.add(f"{method.upper()}_{category}")
    actions = []
    if counts["endpoints"]:
        actions.append("brightness.set")
    else:
        reasons.add("NO_BRIGHTNESS_ENDPOINT")
    return _report("brightness", counts, reasons, actions,
                   unknown=not actions and "ddc" in failed and "wmi" in failed)


def _input(data):
    if data.get("ok") is not True:
        if data.get("error") == "no_layouts":
            return _report("input", {"layouts": 0}, ["NO_LOADED_LAYOUT"])
        return _unknown("input", "INPUT_QUERY_FAILED")
    modes = data["layouts"]
    if (not isinstance(modes, list) or type(data.get("per_app")) is not bool
            or not all(isinstance(v, str) and re.fullmatch(r"[a-fA-F0-9]{8}", v) for v in modes)):
        return _unknown("input", "INPUT_QUERY_FAILED")
    count = len({v.upper() for v in modes})
    reasons = []
    if not data["per_app"]:
        reasons.append("PER_APP_SWITCHING_DISABLED")
    if count < 2:
        reasons.append("NO_ALTERNATE_LAYOUT" if count else "NO_LOADED_LAYOUT")
    return _report("input", {"layouts": count}, reasons, ["input.set"] if not reasons else [],
                   per_app=data["per_app"])


# Only control flags and a status enum cross the PowerShell boundary. Do not
# query track properties, playback timelines, app identifiers or album art.
_MEDIA_READ = """
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager,Windows.Media.Control,ContentType=WindowsRuntime]
$method = [System.WindowsRuntimeSystemExtensions].GetMethods() |
    Where-Object { $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and
        $_.GetParameters().Count -eq 1 -and
        $_.GetParameters()[0].ParameterType.Name -like 'IAsyncOperation?1' } |
    Select-Object -First 1
$type = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager]
$task = $method.MakeGenericMethod($type).Invoke($null, @($type::RequestAsync()))
if (-not $task.Wait(3000)) { throw 'timeout' }
$manager = $task.Result
$session = $manager.GetCurrentSession()
$info = if ($null -ne $session) { $session.GetPlaybackInfo() } else { $null }
$controls = $info.Controls
$report = @{
    sessions = @($manager.GetSessions()).Count
    current = $null -ne $session
    status = if ($info) { $info.PlaybackStatus.ToString() } else { $null }
    play = [bool]$controls.IsPlayEnabled
    pause = [bool]$controls.IsPauseEnabled
    toggle = [bool]$controls.IsPlayPauseToggleEnabled
    next = [bool]$controls.IsNextEnabled
    previous = [bool]$controls.IsPreviousEnabled
}
[Console]::Write(($report | ConvertTo-Json -Compress))
"""


def _media(data):
    count = data.get("sessions")
    if type(count) is not int or not 0 <= count <= 65535 or type(data.get("current")) is not bool:
        return _unknown("media", "MEDIA_QUERY_FAILED")
    actions, reasons = [], []
    state = data.get("status")
    if state not in ("Closed", "Opened", "Changing", "Stopped", "Playing", "Paused"):
        state = None
    if not count:
        reasons.append("NO_MEDIA_SESSION")
    elif not data["current"]:
        reasons.append("NO_CURRENT_SESSION")
    elif not state:
        reasons.append("PLAYBACK_INFO_UNAVAILABLE")
    elif state in ("Closed", "Changing"):
        reasons.append("SESSION_NOT_STABLE")
    else:
        actions = ["media." + key for key in _MEDIA_ACTIONS if data.get(key) is True]
        if not actions:
            reasons.append("NO_SUPPORTED_CONTROL")
        elif len(actions) < len(_MEDIA_ACTIONS):
            reasons.append("SOME_CONTROLS_DISABLED")
    return _report("media", {"sessions": count, "current_controls": len(actions)},
                   reasons, actions, current_session=data["current"], playback=state)


def _radio(pointer, size):
    # WLAN_RADIO_STATE starts with a DWORD followed by WLAN_PHY_RADIO_STATE records.
    if not pointer or size < 4:
        return None
    count = ct.c_uint32.from_address(pointer).value
    if not 0 < count <= 64 or size < 4 + 12 * count:
        return None
    phys = (ct.c_uint32 * (3 * count)).from_address(pointer + 4)
    modes = [(phys[i + 1], phys[i + 2]) for i in range(0, len(phys), 3)]
    if (1, 1) in modes:
        return True
    return False if all(2 in mode for mode in modes) else None


def _wifi_counts():
    # Read the interface state and radio opcode only. The profile-list API
    # returns an allocated buffer. Read its count header, never decode a name.
    api = ct.WinDLL("wlanapi")
    ptr, uint = win.PTR, win.UINT
    open_client = win.bind(api, "WlanOpenHandle", uint, uint, ptr, win.U32P, win.HP)
    close = win.bind(api, "WlanCloseHandle", uint, ptr, ptr)
    free = win.bind(api, "WlanFreeMemory", None, ptr)
    enumerate_interfaces = win.bind(api, "WlanEnumInterfaces", uint, ptr, ptr, win.HP)
    profiles = win.bind(api, "WlanGetProfileList", uint, ptr, ptr, ptr, win.HP)
    query = win.bind(api, "WlanQueryInterface", uint, ptr, ptr, uint, ptr, win.U32P, win.HP, ptr)
    client, interfaces = ptr(), ptr()
    error = open_client(2, None, ct.byref(uint()), ct.byref(client))
    if error:
        return {"error": error}
    try:
        error = enumerate_interfaces(client, None, ct.byref(interfaces))
        if error or not interfaces.value:
            return {"error": error}
        count = uint.from_address(interfaces.value).value
        if count > 256:
            return {"error": -1}
        rows = []
        for i in range(count):
            address = interfaces.value + 2 * ct.sizeof(uint) + i * ct.sizeof(win._Interface)
            interface = win._Interface.from_address(address)
            data, radio, size = ptr(), ptr(), uint()
            try:
                status = profiles(client, interface.guid, None, ct.byref(data))
                n = uint.from_address(data.value).value if not status and data.value else None
                radio_status = query(client, interface.guid, 4, None, ct.byref(size),
                                     ct.byref(radio), None)
                enabled = _radio(radio.value, size.value) if not radio_status else None
                rows.append({"state": interface.state, "profiles": n, "radio": enabled,
                             "denied": 5 in (status, radio_status)})
            finally:
                if radio.value:
                    free(radio)
                if data.value:
                    free(data)
        return {"rows": rows}
    finally:
        if interfaces.value:
            free(interfaces)
        close(client, None)


def _wifi(data):
    if "error" in data:
        code = {5: "WLAN_ACCESS_DENIED", 1062: "WLAN_SERVICE_STOPPED",
                1058: "WLAN_SERVICE_DISABLED"}.get(data["error"], "WLAN_QUERY_FAILED")
        return _unknown("wifi", code)
    rows = data["rows"]
    counts = {"adapters": len(rows), "connected": 0, "radios_on": 0,
              "saved_profiles": 0, "ready_adapters": 0}
    reasons = set()
    if not rows:
        reasons.add("NO_WLAN_ADAPTER")
    for row in rows:
        n = row["profiles"]
        if row.get("denied") is True:
            reasons.add("WLAN_ACCESS_DENIED")
        if row["state"] == 1:
            counts["connected"] += 1
        if row["state"] not in (1, 4):
            reasons.add("ADAPTER_BUSY_OR_UNAVAILABLE")
        if row["radio"] is True:
            counts["radios_on"] += 1
        else:
            reasons.add("RADIO_OFF" if row["radio"] is False else "RADIO_UNKNOWN")
        if type(n) is not int or not 0 <= n <= 1000000:
            reasons.add("PROFILE_COUNT_UNKNOWN")
            continue
        counts["saved_profiles"] += n
        if not n:
            reasons.add("NO_SAVED_PROFILE")
        if n and row["state"] in (1, 4) and row["radio"] is True and not row.get("denied"):
            counts["ready_adapters"] += 1
    actions = ["wifi.connect"] if counts["ready_adapters"] else []
    uncertain = {"RADIO_UNKNOWN", "PROFILE_COUNT_UNKNOWN", "WLAN_ACCESS_DENIED"}
    return _report("wifi", counts, reasons, actions,
                   unknown=not actions and bool(reasons & uncertain),
                   requires_disconnect_acknowledgement=True)


def _probe(feature):
    if sys.platform != "win32":
        return _unknown(feature, "WINDOWS_REQUIRED")
    try:
        if feature == "brightness":
            return _brightness(system_action("brightness.list", {}))
        if feature == "input":
            return _input(system_action("input.list", {}))
        if feature == "media":
            return _media(win._ps(_MEDIA_READ, {}))
        result = subprocess.run(
            [sys._base_executable, "-I", "-S", str(Path(__file__).resolve()), "--wifi-counts"],
            check=True, stdin=subprocess.DEVNULL, capture_output=True, timeout=8,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return _wifi(json.loads(result.stdout))
    except subprocess.TimeoutExpired:
        return _unknown(feature, "QUERY_TIMEOUT")
    except Exception:
        return _unknown(feature, "QUERY_UNAVAILABLE")


def readiness(feature: str) -> dict:
    """Return only anonymized counts and candidate actions, independent of write permission."""
    if feature == "all":
        reports = {name: _probe(name) for name in FEATURES}
        return {"ok": all(r["ok"] for r in reports.values()), "feature": "all",
                "features": reports, **_POLICY}
    if feature not in FEATURES:
        return {"ok": False, "error": "UNKNOWN_FEATURE", **_POLICY}
    return _probe(feature)


if __name__ == "__main__" and sys.argv[1:] == ["--wifi-counts"]:
    print(json.dumps(_wifi_counts()))
