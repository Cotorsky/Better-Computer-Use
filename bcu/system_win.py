"""Private Windows worker for bcu.system. Only accept validated internal requests."""

from __future__ import annotations

from contextlib import contextmanager, ExitStack
import ctypes as c
from ctypes import wintypes as w
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time
import uuid


class NativeError(Exception):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def bind(dll, name, returns, *args):
    fn = getattr(dll, name)
    fn.restype = returns
    fn.argtypes = args
    return fn


def check(status, api):
    if status:
        raise NativeError("windows_api_error", f"{api} returned 0x{status & 0xffffffff:08x}.")


def verified(condition, **result):
    if not condition:
        return {"ok": False, "verified": False, "error": "not_verified",
                "message": "Readback did not confirm the change. Re-read before retrying.",
                "outcome_unknown": True, **result}
    return {"ok": True, "verified": True, **result}


GUID = c.c_ubyte * 16
PTR = c.c_void_p
UINT = w.DWORD
U32P = c.POINTER(UINT)
HP = c.POINTER(PTR)


def guid(value):
    return GUID.from_buffer_copy(uuid.UUID(value).bytes_le)


def _invoke_com(obj, slot, *argtypes):
    # COM IUnknown slots 0..2 precede interface-specific members.
    address = c.cast(obj, c.POINTER(c.POINTER(PTR)))[0][slot]
    function = c.WINFUNCTYPE(c.c_long, PTR, *argtypes)(address)
    return lambda *args: function(obj, *args)


def _com(obj, slot, *argtypes):
    call = _invoke_com(obj, slot, *argtypes)
    return lambda *args: check(call(*args), f"CoreAudio COM slot {slot}")


def _release(obj):
    if obj.value:
        table = c.cast(obj, c.POINTER(c.POINTER(PTR)))[0]
        c.WINFUNCTYPE(UINT, PTR)(table[2])(obj)


@contextmanager
def _endpoint():
    ole = c.WinDLL("ole32")
    init = bind(ole, "CoInitializeEx", c.c_long, PTR, UINT)
    status = init(None, 0)
    if status not in (0, 1):
        check(status, "CoInitializeEx")
    enumerator, device, endpoint = PTR(), PTR(), PTR()
    try:
        create = bind(ole, "CoCreateInstance", c.c_long, PTR, PTR, UINT, PTR, HP)
        check(create(guid("bcde0395-e52f-467c-8e3d-c4579291692e"), None, 1,
                     guid("a95664d2-9614-4f35-a746-de8db63617e6"), c.byref(enumerator)),
              "CoCreateInstance(MMDeviceEnumerator)")
        # EDataFlow.eRender and ERole.eMultimedia. Do not change the default device.
        _com(enumerator, 4, UINT, UINT, HP)(0, 1, c.byref(device))
        _com(device, 3, PTR, UINT, PTR, HP)(
            guid("5cdf2c82-841e-4546-9722-0cf74078229a"), 1, None, c.byref(endpoint))
        yield device, endpoint
    finally:
        for obj in (endpoint, device, enumerator):
            _release(obj)
        bind(ole, "CoUninitialize", None)()


def _levels(interface, *, endpoint=False):
    # IAudioEndpointVolume and ISimpleAudioVolume have different vtable layouts.
    value, mute = c.c_float(), w.BOOL()
    _com(interface, 9 if endpoint else 4, c.POINTER(c.c_float))(c.byref(value))
    _com(interface, 15 if endpoint else 6, c.POINTER(w.BOOL))(c.byref(mute))
    return {"percent": round(value.value * 100, 2), "muted": bool(mute.value)}


def volume(op, params):
    with _endpoint() as (_, endpoint):
        before = _levels(endpoint, endpoint=True)
        if op == "get":
            return {"ok": True, **before}
        if op == "set":
            _com(endpoint, 7, c.c_float, PTR)(params["percent"] / 100, None)
        elif op == "mute":
            _com(endpoint, 14, w.BOOL, PTR)(params["muted"], None)
        else:
            raise NativeError("invalid_action", "Unsupported audio operation.")
        after = _levels(endpoint, endpoint=True)
        matches = (abs(after["percent"] - params["percent"]) <= 0.5
                   and after["muted"] == before["muted"]) if op == "set" else (
                      after["muted"] == params["muted"])
        return verified(matches, before=before, **after)


def _com_id(obj, slot):
    value = PTR()
    _com(obj, slot, HP)(c.byref(value))
    if not value.value:
        raise NativeError("missing_identity", "Missing Core Audio identifier.")
    try:
        return c.wstring_at(value.value)
    finally:
        bind(c.WinDLL("ole32"), "CoTaskMemFree", None, PTR)(value)


def _app_name(pid):
    if not pid:
        return None
    kernel = c.WinDLL("kernel32")
    process = bind(kernel, "OpenProcess", PTR, UINT, w.BOOL, UINT)(0x1000, False, pid)
    if not process:
        return None
    try:
        size = UINT(32768)
        filename = c.create_unicode_buffer(size.value)
        query = bind(kernel, "QueryFullProcessImageNameW", w.BOOL, PTR, UINT, w.LPWSTR, U32P)
        if query(process, 0, filename, c.byref(size)):
            return Path(filename.value).name
        return None
    finally:
        bind(kernel, "CloseHandle", w.BOOL, PTR)(process)


def _session_key(device_id, instance_id):
    # The raw instance id can contain a full executable path. Never expose it.
    token = json.dumps([device_id, instance_id]).encode("ascii")
    return "audio:" + hashlib.sha256(token).hexdigest()[:32]


@contextmanager
def _sessions(device, device_id):
    """Keep exact COM interfaces alive for this action; never reopen by process ID."""
    with ExitStack() as stack:
        def new_interface():
            ptr = PTR()
            stack.callback(_release, ptr)
            return ptr

        # IMMDevice.Activate(IAudioSessionManager2) and GetSessionEnumerator.
        manager, enumerator = new_interface(), new_interface()
        _com(device, 3, PTR, UINT, PTR, HP)(
            guid("77aa99a0-1bd6-484f-8bc7-2c654c9a9b6f"), 1, None, c.byref(manager))
        _com(manager, 5, HP)(c.byref(enumerator))
        count = c.c_int()
        _com(enumerator, 3, c.POINTER(c.c_int))(c.byref(count))
        rows, skipped = [], 0
        for i in range(count.value):
            base, ctl, simple = new_interface(), new_interface(), new_interface()
            try:
                _com(enumerator, 4, c.c_int, HP)(i, c.byref(base))
                _com(base, 0, PTR, HP)(guid("bfb7ff88-7239-4fc9-8fa2-07c950be9c6d"), c.byref(ctl))
                _com(base, 0, PTR, HP)(guid("87ce5498-68d6-44e5-9215-6da47ef883d8"), c.byref(simple))
                pid, state = UINT(), UINT()
                _com(ctl, 3, U32P)(c.byref(state))
                pid_status = _invoke_com(ctl, 14, U32P)(c.byref(pid))
                if pid_status < 0:
                    check(pid_status, "GetProcessId")
                system_status = _invoke_com(ctl, 15)()
                if system_status not in (0, 1):
                    check(system_status, "IsSystemSoundsSession")
                key = _session_key(device_id, _com_id(ctl, 13))
                info = {"session": key, "pid": pid.value,
                        "app": _app_name(pid.value) if system_status else None,
                        "state": {0: "inactive", 1: "active", 2: "expired"}.get(state.value, "unknown"),
                        "system_sounds": system_status == 0,
                        "multi_process": pid_status != 0,
                        "writable": bool(system_status and pid.value and state.value in (0, 1)),
                        **_levels(simple)}
                rows.append((info, simple))
            except NativeError:
                # Sessions can disappear during enumeration. Do not mark them writable.
                skipped += 1
        yield rows, skipped


def _write_session(simple, op, params):
    if op == "set":
        _com(simple, 3, c.c_float, PTR)(params["percent"] / 100, None)
    elif op == "mute":
        _com(simple, 5, w.BOOL, PTR)(params["muted"], None)
    else:
        raise NativeError("invalid_action", "Unknown session control.")


def _adjust_session(op, params, rows, endpoint):
    matches = [(info, ptr) for info, ptr in rows if info["session"] == params["session"]]
    if len(matches) != 1:
        raise NativeError("unknown_session", "Refresh audio.sessions and select one current instance.")
    info, target = matches[0]
    if not info["writable"]:
        raise NativeError("protected_session", "System sounds and unavailable sessions are read-only.")
    master = _levels(endpoint, endpoint=True)
    others = [(ptr, _levels(ptr)) for _, ptr in rows if ptr is not target]
    before = _levels(target)
    requested = {**before, **{k: params[k] for k in before if k in params}}
    if before != requested:
        _write_session(target, op, params)
    after = _levels(target)
    unchanged = all(_levels(ptr) == previous for ptr, previous in others)
    endpoint_same = _levels(endpoint, endpoint=True) == master
    return verified(after == requested and endpoint_same and unchanged, session=info["session"],
                    before=before, **after, endpoint_unchanged=endpoint_same,
                    other_sessions_unchanged=unchanged, checked_other_sessions=len(others))


def audio(op, params):
    with _endpoint() as (device, endpoint):
        device_id = _com_id(device, 5)
        with _sessions(device, device_id) as (rows, skipped):
            if op == "sessions":
                return {"ok": True, "sessions": [info for info, _ in rows], "skipped": skipped}
            if skipped:
                raise NativeError("partial_audio_snapshot",
                                  "Some sessions disappeared or are inaccessible. Re-read before changing audio.")
            return _adjust_session(op, params, rows, endpoint)


def _ps(script, params):
    # Windows PowerShell 5.1 has the WinRT projection and the built-in CIM cmdlets.
    kernel = c.WinDLL("kernel32", use_last_error=True)
    folder = c.create_unicode_buffer(32768)
    if not bind(kernel, "GetSystemDirectoryW", UINT, w.LPWSTR, UINT)(folder, len(folder)):
        raise c.WinError(c.get_last_error())
    exe = Path(folder.value) / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    header = """
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$WarningPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$p = [Console]::In.ReadToEnd() | ConvertFrom-Json
"""
    result = subprocess.run(
        [str(exe), "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", header + script],
        input=json.dumps(params).encode("ascii"), capture_output=True, timeout=12,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    if result.returncode:
        raise NativeError("powershell_unavailable", "The Windows PowerShell API request failed.")
    return json.loads(result.stdout.decode("utf-8-sig"))


_MEDIA = """
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager,Windows.Media.Control,ContentType=WindowsRuntime]
$method = [System.WindowsRuntimeSystemExtensions].GetMethods() |
    Where-Object {
        $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and
        $_.GetParameters().Count -eq 1 -and
        $_.GetParameters()[0].ParameterType.Name -like 'IAsyncOperation?1'
    } | Select-Object -First 1
function Resolve-Operation($operation, $type) {
    $task = $method.MakeGenericMethod($type).Invoke($null, @($operation))
    if (-not $task.Wait(3000)) { throw 'WinRT timeout' }
    $task.Result
}
$manager = Resolve-Operation ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager]::RequestAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager])
$all = @($manager.GetSessions())
$session = $manager.GetCurrentSession()
if ($p.app) {
    $selected = @($all | Where-Object { $_.SourceAppUserModelId -ceq $p.app })
    if ($selected.Count -gt 1) {
        [Console]::Write('{"ok":false,"error":"ambiguous_session","message":"Multiple sessions have this source ID."}')
        return
    }
    $session = $selected | Select-Object -First 1
}
$info = $null
if ($null -ne $session) { $info = $session.GetPlaybackInfo() }
if ($p.op -eq 'status') {
    $report = @{
        ok = $true
        current = if ($null -ne $session) { $session.SourceAppUserModelId } else { $null }
        state = if ($info) { $info.PlaybackStatus.ToString() } else { $null }
        apps = @($all | ForEach-Object { $_.SourceAppUserModelId })
    }
    [Console]::Write(($report | ConvertTo-Json -Compress))
    return
}
if (-not $info) {
    [Console]::Write('{"ok":false,"error":"no_session","message":"No matching media session."}')
    return
}
$before = $info.PlaybackStatus.ToString()
$controls = $info.Controls
$operation = switch ($p.op) {
    'play'     { if ($controls.IsPlayEnabled) { $session.TryPlayAsync() } }
    'pause'    { if ($controls.IsPauseEnabled) { $session.TryPauseAsync() } }
    'toggle'   { if ($controls.IsPlayPauseToggleEnabled) { $session.TryTogglePlayPauseAsync() } }
    'next'     { if ($controls.IsNextEnabled) { $session.TrySkipNextAsync() } }
    'previous' { if ($controls.IsPreviousEnabled) { $session.TrySkipPreviousAsync() } }
}
if ($null -eq $operation) {
    [Console]::Write('{"ok":false,"error":"unsupported_control","message":"Player does not expose this control."}')
    return
}
$accepted = Resolve-Operation $operation ([bool])
$state = $session.GetPlaybackInfo().PlaybackStatus.ToString()
$report = @{ok = $accepted; accepted = $accepted; current = $session.SourceAppUserModelId; state = $state; before = $before; verified = $false}
if (-not $accepted) {
    $report.error = 'player_rejected'
    $report.message = 'Media command was declined.'
} elseif ($p.op -in @('play','pause','toggle')) {
    $expected = if ($p.op -eq 'pause' -or ($p.op -eq 'toggle' -and $before -eq 'Playing')) { 'Paused' } else { 'Playing' }
    for ($i = 0; $i -lt 10 -and $state -ne $expected; $i++) {
        Start-Sleep -Milliseconds 100
        $state = $session.GetPlaybackInfo().PlaybackStatus.ToString()
    }
    $report.state = $state
    $report.verified = $state -eq $expected
}
[Console]::Write(($report | ConvertTo-Json -Compress))
"""


def media(op, params):
    return _ps(_MEDIA, {"op": op, "app": params.get("app")})


class _Interface(c.Structure):
    _fields_ = [("guid", GUID), ("name", c.c_wchar * 256), ("state", UINT)]


class _Profile(c.Structure):
    _fields_ = [("name", c.c_wchar * 256), ("flags", UINT)]


class _Connect(c.Structure):
    _fields_ = [("mode", UINT), ("profile", w.LPCWSTR), ("ssid", PTR),
                ("bssid", PTR), ("bss_type", UINT), ("flags", UINT)]


class _Notification(c.Structure):
    _fields_ = [("source", UINT), ("code", UINT), ("guid", GUID),
                ("size", UINT), ("data", PTR)]


class _ConnectionResult(c.Structure):
    # Prefix through wlanReasonCode of WLAN_CONNECTION_NOTIFICATION_DATA.
    _fields_ = [("mode", UINT), ("profile", c.c_wchar * 256), ("ssid_size", UINT),
                ("ssid", c.c_ubyte * 32), ("bss_type", UINT), ("security", w.BOOL),
                ("reason", UINT)]


def wifi(op, params):
    api = c.WinDLL("wlanapi")
    client = PTR()
    opening = bind(api, "WlanOpenHandle", UINT, UINT, PTR, U32P, HP)
    close = bind(api, "WlanCloseHandle", UINT, PTR, PTR)
    freeing = bind(api, "WlanFreeMemory", None, PTR)
    interfaces = bind(api, "WlanEnumInterfaces", UINT, PTR, PTR, HP)
    profiles = bind(api, "WlanGetProfileList", UINT, PTR, PTR, PTR, HP)

    def read_list(func, structure, *args):
        data = PTR()
        check(func(client, *args, None, c.byref(data)), func.__name__)
        try:
            count = UINT.from_address(data.value).value
            # Both WLAN_*_LIST layouts start with dwNumberOfItems and dwIndex.
            items = (structure * count).from_address(data.value + 2 * c.sizeof(UINT))
            return [structure.from_buffer_copy(item) for item in items]
        finally:
            freeing(data)

    check(opening(2, None, c.byref(UINT()), c.byref(client)), "WlanOpenHandle")
    try:
        items = []
        for interface in read_list(interfaces, _Interface):
            key = str(uuid.UUID(bytes_le=bytes(interface.guid)))
            if op == "connect" and key != params["interface"].lower():
                continue
            names = [p.name for p in read_list(profiles, _Profile, interface.guid)]
            items.append({"interface": key, "adapter": interface.name,
                          "connected": interface.state == 1, "profiles": names})
            if op == "connect":
                if not params.get("allow_disconnect"):
                    raise NativeError("disconnect_risk", "Remote access may be interrupted.")
                if params["profile"] not in names:
                    raise NativeError("unknown_profile", "No exact saved profile on this adapter.")
                return _connect_wifi(api, client, interface.guid, params["profile"])
        if op == "list":
            return {"ok": True, "interfaces": items}
        raise NativeError("unknown_interface", "No matching Wi-Fi adapter.")
    finally:
        close(client, None)


def _connect_wifi(api, client, interface_guid, profile):
    from threading import Event

    done = Event()
    reasons = []
    acm, connection_complete = 8, 10
    callback = c.WINFUNCTYPE(None, c.POINTER(_Notification), PTR)
    register = bind(api, "WlanRegisterNotification", UINT, PTR, UINT, w.BOOL,
                    PTR, PTR, PTR, U32P)
    connect = bind(api, "WlanConnect", UINT, PTR, PTR, c.POINTER(_Connect), PTR)

    @callback
    def observe(notification, unused):
        n = notification.contents
        if (n.source == acm and n.code == connection_complete and n.data
                and n.size >= c.sizeof(_ConnectionResult)
                and bytes(n.guid) == bytes(interface_guid)):
            result = _ConnectionResult.from_address(n.data)
            if result.profile == profile:
                reasons.append(result.reason)
                done.set()

    check(register(client, acm, False, observe, None, None, None), "WlanRegisterNotification")
    try:
        request = _Connect(0, profile, None, None, 1, 0)  # saved infrastructure profile
        check(connect(client, interface_guid, c.byref(request), None), "WlanConnect")
        if not done.wait(12):
            return verified(False, accepted=True)
        if reasons[0]:
            raise NativeError("connection_failed", f"WLAN reason code {reasons[0]}.")
        return verified(True, accepted=True)
    finally:
        register(client, 0, False, None, None, None, None)


def _per_app():
    return _ps("[Console]::Write(((Get-WinLanguageBarOption).IsLegacySwitchingMode "
               "| ConvertTo-Json -Compress))", {}) is True


def input_layout(op, params):
    user = c.WinDLL("user32", use_last_error=True)
    enumerate_layouts = bind(user, "GetKeyboardLayoutList", c.c_int, c.c_int, HP)
    get_layout = bind(user, "GetKeyboardLayout", PTR, UINT)
    thread = bind(user, "GetWindowThreadProcessId", UINT, PTR, U32P)
    foreground = bind(user, "GetForegroundWindow", PTR)
    current = foreground()
    available = (PTR * enumerate_layouts(0, None))()
    count = enumerate_layouts(len(available), available)
    if count <= 0 or count > len(available):
        raise NativeError("no_layouts", "No stable list of keyboard layouts available.")

    def key(handle):
        return f"{handle & 0xffffffff:08X}" if handle else None

    choices = {key(handle): handle for handle in available[:count] if handle}
    per_app = _per_app()
    if op == "list":
        pid = UINT()
        tid = thread(current, c.byref(pid)) if current else None
        return {"ok": True, "layouts": list(choices), "per_app": per_app,
                "foreground": {"hwnd": current, "pid": pid.value,
                               "layout": key(get_layout(tid)) if tid else None}}
    if not per_app:
        raise NativeError("global_layout_mode",
                          "Per-app switching is disabled. No global setting was changed.")
    hwnd, pid, layout = params["hwnd"], UINT(), params["layout"].upper()
    tid = thread(hwnd, c.byref(pid))
    if not tid or pid.value != params["pid"]:
        raise NativeError("window_mismatch", "Window no longer belongs to this process.")
    if layout not in choices:
        raise NativeError("unknown_layout", "Select an installed keyboard layout.")
    if key(get_layout(tid)) == layout:
        return verified(True, layout=layout, changed=False)
    post = bind(user, "PostMessageW", w.BOOL, PTR, UINT, w.WPARAM, w.LPARAM)
    if thread(hwnd, c.byref(pid)) != tid or pid.value != params["pid"]:
        raise NativeError("window_mismatch", "Window changed before the request.")
    # WM_INPUTLANGCHANGEREQUEST is explicitly posted to the target window.
    if not post(hwnd, 0x0050, 0, choices[layout]):
        raise c.WinError(c.get_last_error())
    for _ in range(20):
        time.sleep(0.05)
        if thread(hwnd, c.byref(pid)) != tid or pid.value != params["pid"]:
            break
        if key(get_layout(tid)) == layout:
            return verified(True, layout=layout, changed=True)
    return verified(False, accepted=True)


class _Physical(c.Structure):
    _fields_ = [("handle", PTR), ("description", c.c_wchar * 128)]


class _Logical(c.Structure):
    _fields_ = [("size", UINT), ("screen", w.RECT), ("work", w.RECT),
                ("flags", UINT), ("name", c.c_wchar * 32)]


class _Display(c.Structure):
    _fields_ = [("size", UINT), ("name", c.c_wchar * 32),
                ("description", c.c_wchar * 128), ("flags", UINT),
                ("device_id", c.c_wchar * 128), ("registry", c.c_wchar * 128)]


def _monitor_id(proto, *parts):
    key = json.dumps(parts, ensure_ascii=True).encode("ascii")
    return proto + ":" + hashlib.sha256(key).hexdigest()[:24]


_WMI = r"""
$namespace = 'root/wmi'
function Get-Screens {
    Get-CimInstance -Namespace $namespace -ClassName WmiMonitorBrightness |
        Where-Object { $_.Active }
}
if ($null -ne $p.target) {
    $methods = @(Get-CimInstance -Namespace $namespace -ClassName WmiMonitorBrightnessMethods |
        Where-Object { $_.Active -and $_.InstanceName -ceq $p.target })
    if ($methods.Count -ne 1) { throw 'Monitor not available' }
    $result = Invoke-CimMethod -InputObject $methods[0] -MethodName WmiSetBrightness -Arguments @{
        Timeout = [uint32]0
        Brightness = [byte]$p.percent
    }
    if ($result.ReturnValue -ne 0) { throw 'Brightness command rejected' }
    Start-Sleep -Milliseconds 250
}
try {
    $screens = @(Get-Screens | ForEach-Object {
        @{ instance = $_.InstanceName; percent = [int]$_.CurrentBrightness; levels = @($_.Level) }
    })
} catch {
    $status = if ($null -ne $_.Exception.StatusCode) { $_.Exception.StatusCode.ToString() } else { 'Unavailable' }
    [Console]::Write((@{error=$status} | ConvertTo-Json -Compress))
    return
}
[Console]::Write((ConvertTo-Json -InputObject $screens -Depth 4 -Compress))
"""


def _wmi_screens(params):
    def read(settings):
        screens = _ps(_WMI, settings)
        if isinstance(screens, dict) and "error" in screens:
            status = {"2": "access_denied", "6": "not_found", "7": "not_supported"}.get(
                screens["error"], screens["error"])
            raise NativeError(f"wmi_{status}", "Windows WMI monitor query failed.")
        return {_monitor_id("wmi", s["instance"]): s for s in screens}

    screens = read({})
    if not params:
        return [{"monitor": k, "method": "WMI", "percent": s["percent"],
                 "levels": s["levels"]} for k, s in screens.items()]
    target = params["monitor"]
    if target not in screens:
        raise NativeError("unknown_monitor", "Refresh brightness.list to select a current display.")
    item = screens[target]
    percent = params["percent"]
    if item["levels"] and percent not in item["levels"]:
        raise NativeError("unsupported_level", "Use a supported entry from levels.")
    after = read({"target": item["instance"], "percent": percent}).get(target, {})
    return verified(after.get("percent") == percent, before=item["percent"],
                    percent=after.get("percent"), monitor=target)


def _read_ddc(handle, read, read_vcp, method):
    """Read luminance through one API. Never change methods during verification."""
    def failure(api):
        code = c.get_last_error()
        reason = {5: "access denied", 50: "not supported"}.get(code, "API error")
        return None, f"{api}: {reason} (0x{code:08x})"

    lo, now, hi = UINT(), UINT(), UINT()
    if method == "ddc":
        if not read(handle, c.byref(lo), c.byref(now), c.byref(hi)):
            return failure("GetMonitorBrightness")
    else:
        kind = UINT()
        if not read_vcp(handle, 0x10, c.byref(kind), c.byref(now), c.byref(hi)):
            return failure("GetVCPFeatureAndVCPFeatureReply(0x10)")
        if kind.value != 1:  # MC_SET_PARAMETER only
            return None, "VCP 0x10 is not a settable parameter"
    if not (lo.value <= now.value <= hi.value and lo.value < hi.value <= 65535):
        return None, "invalid brightness range"
    return (lo.value, now.value, hi.value), None


def _ddc_screens(params, diagnostics=None):
    if diagnostics is None:
        diagnostics = []
    api = c.WinDLL("dxva2", use_last_error=True)
    user = c.WinDLL("user32", use_last_error=True)
    handles = []
    callback = c.WINFUNCTYPE(w.BOOL, PTR, PTR, c.POINTER(w.RECT), w.LPARAM)

    @callback
    def add_monitor(handle, unused_hdc, unused_rect, unused_data):
        handles.append(handle)
        return True

    enumerate_monitors = bind(user, "EnumDisplayMonitors", w.BOOL, PTR, PTR, callback, w.LPARAM)
    get_info = bind(user, "GetMonitorInfoW", w.BOOL, PTR, c.POINTER(_Logical))
    get_display = bind(user, "EnumDisplayDevicesW", w.BOOL, w.LPCWSTR, UINT,
                       c.POINTER(_Display), UINT)
    count_of = bind(api, "GetNumberOfPhysicalMonitorsFromHMONITOR", w.BOOL, PTR, U32P)
    get_physical = bind(api, "GetPhysicalMonitorsFromHMONITOR", w.BOOL, PTR, UINT,
                        c.POINTER(_Physical))
    release = bind(api, "DestroyPhysicalMonitors", w.BOOL, UINT, c.POINTER(_Physical))
    read = bind(api, "GetMonitorBrightness", w.BOOL, PTR, U32P, U32P, U32P)
    write = bind(api, "SetMonitorBrightness", w.BOOL, PTR, UINT)
    read_vcp = bind(api, "GetVCPFeatureAndVCPFeatureReply", w.BOOL, PTR,
                    c.c_ubyte, U32P, U32P, U32P)
    write_vcp = bind(api, "SetVCPFeature", w.BOOL, PTR, c.c_ubyte, UINT)
    if not enumerate_monitors(None, None, add_monitor, 0):
        raise c.WinError(c.get_last_error())

    screens = []
    for logical in handles:
        info = _Logical(c.sizeof(_Logical))
        display = _Display(c.sizeof(_Display))
        count = UINT()
        # Ignore mirrored/ambiguous adapters rather than guessing a physical target.
        if (not get_info(logical, c.byref(info)) or not get_display(info.name, 0, c.byref(display), 1)
                or not display.device_id):
            diagnostics.append({"reason": "missing_display_identity"})
            continue
        if not count_of(logical, c.byref(count)) or count.value != 1:
            diagnostics.append({"display": info.name, "reason": "ambiguous_or_no_physical_monitor"})
            continue
        ids = {m: _monitor_id(m, info.name, display.device_id) for m in ("ddc", "vcp")}
        if params and params["monitor"] not in ids.values():
            continue
        monitors = (_Physical * 1)()
        if not get_physical(logical, 1, monitors):
            diagnostics.append({"display": info.name, "reason": "no_physical_handle"})
            continue
        try:
            handle = monitors[0].handle
            methods = (params["monitor"].split(":")[0],) if params else ("ddc", "vcp")
            failures = {}
            for method in methods:
                sample, reason = _read_ddc(handle, read, read_vcp, method)
                if sample:
                    break
                failures[method] = reason
            else:
                diagnostics.append({"display": info.name, **failures})
                continue
            monitor = ids[method]
            lo, now, hi = sample
            span = hi - lo
            percent = round((now - lo) * 100 / span, 2)
            if not params:
                label = "DDC/CI" if method == "ddc" else "DDC/CI VCP 0x10"
                screens.append({"monitor": monitor, "display": info.name, "method": label,
                                "description": monitors[0].description, "percent": percent})
                continue
            raw = lo + round(params["percent"] * span / 100)
            if not (write(handle, raw) if method == "ddc" else write_vcp(handle, 0x10, raw)):
                raise c.WinError(c.get_last_error())
            time.sleep(0.15)
            after, _ = _read_ddc(handle, read, read_vcp, method)
            if not after or (after[0], after[2]) != (lo, hi):
                return verified(False, before=percent, monitor=monitor)
            return verified(after[1] == raw, before=percent, monitor=monitor,
                            percent=round((after[1] - lo) * 100 / span, 2))
        finally:
            release(1, monitors)
    if params:
        raise NativeError("unknown_monitor", "No matching DDC/CI brightness endpoint.")
    return screens


def brightness(op, params):
    if op == "set":
        return (_wmi_screens if params["monitor"].startswith("wmi:") else _ddc_screens)(params)
    screens, errors, diagnostics = [], {}, []
    backends = {"wmi": _wmi_screens, "ddc": lambda p: _ddc_screens(p, diagnostics)}
    for proto, read in backends.items():
        try:
            screens.extend(read({}))
        except (NativeError, OSError, subprocess.SubprocessError, ValueError) as exc:
            errors[proto] = getattr(exc, "code", type(exc).__name__)
    return {"ok": True, "monitors": screens, "unavailable": errors,
            "display_diagnostics": diagnostics}


def _handle(action, params):
    section, operation = action.split(".")
    return {"volume": volume, "audio": audio, "media": media, "brightness": brightness,
            "input": input_layout, "wifi": wifi}[section](operation, params)


if __name__ == "__main__":
    # Private subprocess boundary. Revalidate any requests before touching native APIs.
    import runpy
    protocol = runpy.run_path(str(Path(__file__).with_name("system.py")))
    action, params, apply = json.load(sys.stdin)
    try:
        protocol["_validate"](action, params, apply)
        if action not in protocol["READ_ONLY"] and not apply:
            raise NativeError("preview_only", "No explicit apply flag.")
        result = _handle(action, params)
    except (NativeError, OSError, ValueError, subprocess.SubprocessError) as failure:
        result = {"ok": False, "error": getattr(failure, "code", "native_error"),
                  "message": str(failure) if isinstance(failure, NativeError) else type(failure).__name__,
                  "outcome_unknown": action not in protocol["READ_ONLY"]}
    print(json.dumps(result))
