"""Developer-only UIA experiment. No MCP hooks or user-supplied window handles."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import uuid

_ROOT = Path(__file__).resolve().parents[1]
_FIXTURE = _ROOT / "tests" / "electron-stock" / "main.cjs"
_RUNTIME = _ROOT / "build" / "electron-lab" / "runtime" / "electron.exe"
_HASH = "456cb634c74c746e6b9672ce691a91b7d4a7d6342083a4dfabe155f61d83f061"
_OPERATIONS = ("value", "toggle", "select", "range", "scroll")
_STRICT = ("strict-empty", "strict-existing", "strict-scroll")


class _Stop(Exception):
    pass


def _environment(directory):
    env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "COMSPEC", "ProgramFiles",
                                       "ProgramFiles(x86)", "ProgramW6432", "OS", "PATHEXT",
                                       "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE")
           if k in os.environ}
    env.update({k: str(directory) for k in ("TEMP", "TMP", "HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA")})
    env["PATH"] = str(Path(env["SystemRoot"]) / "System32")
    return env


def _phase_ready(result, phase):
    return (result.get("ok") is True and result.get("stage") == "verified"
            and result.get("attempted") is (phase == "apply")
            and result.get("initially_active") is False
            and result.get("activation_changed") is False
            and result.get("keyboard_focus_changed") is False
            and result.get("focus_events") == result.get("foreground_events") == 0
            and result.get("checks", 0) >= 3
            and result.get("auto_focus") is False
            and result.get("focus_before") is result.get("focus_after") is False
            and result.get("after") == result.get("desired"))


def _test_script():
    """Use production COM and action code with only the private desktop guard and file transport."""
    local = Path(__file__).with_suffix(".ps1").read_text("ascii")
    check = local.split("# Windows UIAutomationCore.dll", 1)[0]
    check = check.replace("PrivateStockGuard", "ElectronGuard")
    com = (_ROOT / "bcu" / "electron_native.cs").read_text("ascii")
    code = (_ROOT / "bcu" / "electron_native.ps1").read_text("ascii")
    body = code.split("# BEGIN STRICT COM WORKER", 1)[1]
    body = body.replace("[Console]::In.ReadToEnd()", "[IO.File]::ReadAllText($env:STOCK_REQUEST)")
    body = body.replace("::Start($target,$owner)", "::Start($target,$owner,$env:STOCK_DESKTOP)")
    body = body.replace("[Console]::Write((", "[IO.File]::WriteAllText($env:STOCK_RESULT,(")
    return check + "\nAdd-Type -TypeDefinition @'\n" + com + "\n'@\n" + body


def _policy_case(action, hwnd, pid, folder, call):
    from unittest.mock import patch
    sys.path.insert(0, str(_ROOT))
    from bcu import electron_native as native, scroll
    root = {"hwnd": hwnd, "pid": pid, "birth": scroll._process_birth(pid),
            "window_class": "Chrome_WidgetWin_1", "image": str(_RUNTIME)}
    native._runtime(root)
    phases = []

    def invoke(request):
        report = call(request["phase"], request)
        phases.append({k: report.get(k) for k in (
            "ok", "stage", "error", "attempted", "auto_focus", "checks", "keyboard_focus_changed",
            "activation_changed", "focus_events", "foreground_events", "before", "after"
        )})
        return report

    try:
        inventory = native._perform(root, None, None, None, 80, invoke)
        expected = {"strict-empty": "sample-empty", "strict-existing": "sample-input",
                    "strict-scroll": "sample-scroll"}[action]
        id_hash = hashlib.sha256(expected.encode()).hexdigest()
        matches = [row for row in inventory["nodes"] if row["id_hash"] == id_hash]
        if len(matches) != 1:
            return {"ok": False, "error": "MISSING_SAMPLE_CONTROL", "phases": phases}
        doc = _FIXTURE.with_name("index.html")
        operation = "electron.scroll" if action == "strict-scroll" else "electron.append"
        rule = dict(rule="sample", action=operation, executable=root["image"],
                    window_class=root["window_class"], document=str(doc),
                    document_sha256=hashlib.sha256(doc.read_bytes()).hexdigest(),
                    automation_id=expected, role=matches[0]["role"], selector=matches[0]["selector"])
        params = {"rule": "sample", **({"lines": 1} if action == "strict-scroll"
                                        else {"text": "中文验证🌟"})}
        rule_file = folder / "rules.json"
        rule_file.write_text(json.dumps({"version": 1, "rules": [rule]}), encoding="ascii")
        with patch.dict(os.environ, BCU_ELECTRON_RULES=str(rule_file)):
            preview = native._perform(root, operation, params, None, 80, invoke)
            if action == "strict-existing":
                return {"ok": False, "error": "NONEMPTY_PREVIEW_UNEXPECTED", "phases": phases}
            applied = native._perform(root, operation, params, preview["guard"], 80, invoke)
            return {"ok": True, "operation": action, "result": applied, "phases": phases}
    except native._Stop as exc:
        refused = (action == "strict-existing" and str(exc) == "END_POSITION_UNAVAILABLE"
                   and all(row["attempted"] is False for row in phases))
        return {"ok": refused, "operation": action, "error": str(exc), "phases": phases}


def _isolated(runtime, action, folder, passive=False, force_accessibility=False):
    import win32api
    import win32con
    import win32event
    import win32gui
    import win32job
    import win32process
    import win32service

    def active():
        value = win32service.OpenInputDesktop(0, False, win32con.DESKTOP_READOBJECTS)
        try:
            return win32service.GetUserObjectInformation(value, win32con.UOI_NAME)
        finally:
            value.CloseDesktop()

    station = win32service.GetProcessWindowStation()
    if win32service.GetUserObjectInformation(station, win32con.UOI_NAME).lower() != "winsta0":
        raise _Stop("INTERACTIVE_SESSION_REQUIRED")
    original = active()
    name = "StockElectron" + uuid.uuid4().hex
    flags = (win32con.DESKTOP_ENUMERATE | win32con.DESKTOP_READOBJECTS |
             win32con.DESKTOP_CREATEWINDOW | win32con.DESKTOP_WRITEOBJECTS |
             win32con.DESKTOP_CREATEMENU)
    desk = win32service.CreateDesktop(name, 0, flags, None)
    processes = []
    lab_pids = set()
    samples = 0
    env = _environment(folder)

    def verify():
        nonlocal samples
        samples += 1
        if original == name or active() != original:
            raise _Stop("INPUT_DESKTOP_CHANGED")
        foreground = win32gui.GetForegroundWindow()
        if foreground and win32process.GetWindowThreadProcessId(foreground)[1] in lab_pids:
            raise _Stop("LAB_PROCESS_BECAME_FOREGROUND")

    def launch(exe, args, environment):
        verify()
        si = win32process.STARTUPINFO()
        si.lpDesktop = "WinSta0\\" + name
        child, thread, pid, _ = win32process.CreateProcess(
            str(exe), subprocess.list2cmdline([str(exe), *args]), None, None, False,
            win32con.CREATE_SUSPENDED | subprocess.CREATE_NO_WINDOW,
            environment, str(folder), si)
        processes.append(child)
        lab_pids.add(pid)
        try:
            try:
                win32job.AssignProcessToJobObject(job, child)
            except BaseException:
                win32process.TerminateProcess(child, 1)
                raise
            verify()
            win32process.ResumeThread(thread)
            return child, pid
        finally:
            win32api.CloseHandle(thread)

    def discover(pid):
        matches = []
        try:
            windows = desk.EnumDesktopWindows()
        except win32api.error:
            # An empty desktop can report a failed enumeration before the first
            # top-level window is created. Never enumerate the input desktop.
            if win32service.GetUserObjectInformation(desk, win32con.UOI_NAME) != name:
                raise _Stop("PRIVATE_DESKTOP_UNAVAILABLE")
            return []
        for hwnd in windows:
            try:
                if (win32process.GetWindowThreadProcessId(hwnd)[1] == pid and win32gui.IsWindowVisible(hwnd)
                        and not win32gui.GetWindow(hwnd, win32con.GW_OWNER)
                        and win32gui.GetClassName(hwnd) == "Chrome_WidgetWin_1"):
                    matches.append(int(hwnd))
            except win32api.error:
                pass
        return matches

    def phase(phase_name, request=None):
        verify()
        if discover(pid) != [hwnd] or win32event.WaitForSingleObject(sample, 0) == 0:
            raise _Stop("PRIVATE_TARGET_CHANGED")
        result_file = folder / "phase.json"
        result_file.unlink(missing_ok=True)
        psenv = dict(env, STOCK_PID=str(pid), STOCK_HWND=str(hwnd), STOCK_DESKTOP=name,
                     STOCK_RESULT=str(result_file),
                     STOCK_ACTION=action, STOCK_PHASE=phase_name)
        ps = Path(win32api.GetSystemDirectory()) / "WindowsPowerShell" / "v1.0" / "powershell.exe"
        if request is not None:
            job_request = folder / "request.json"
            job_request.write_text(json.dumps(request), encoding="ascii")
            psenv["STOCK_REQUEST"] = str(job_request)
            script = _test_script()
        else:
            script = Path(__file__).with_suffix(".ps1").read_text("ascii")
        worker, _ = launch(ps, ["-NoLogo", "-NoProfile", "-NonInteractive", "-MTA", "-Command", script], psenv)
        end = time.monotonic() + 12
        while win32event.WaitForSingleObject(worker, 40) != 0:
            verify()
            if time.monotonic() >= end:
                stage = json.loads(result_file.read_bytes()).get("stage", "") if result_file.is_file() else ""
                if stage not in {"isolation", "root", "tree", "roles", "pattern", "read",
                                 "action", "submitted", "verify", "verified"}:
                    stage = "startup"
                raise _Stop("PRIVATE_UIA_TIMEOUT_" + stage.upper())
        verify()
        if (win32process.GetExitCodeProcess(worker) != 0 or not result_file.is_file()
                or result_file.stat().st_size > 8192):
            raise _Stop("PRIVATE_UIA_FAILED")
        return json.loads(result_file.read_bytes())

    try:
        job = win32job.CreateJobObject(None, name + "Job")
        try:
            limits = win32job.QueryInformationJobObject(job, win32job.JobObjectExtendedLimitInformation)
            limits["BasicLimitInformation"]["LimitFlags"] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            win32job.SetInformationJobObject(job, win32job.JobObjectExtendedLimitInformation, limits)
            profile = folder / "profile"
            profile.mkdir()
            app_env = dict(env, ELECTRON_STOCK_PROFILE=str(profile), ELECTRON_STOCK_DESKTOP=name)
            args = ["--force-renderer-accessibility"] if force_accessibility else []
            sample, pid = launch(runtime, [*args, str(_FIXTURE)], app_env)
            end = time.monotonic() + 12
            while True:
                verify()
                if win32event.WaitForSingleObject(sample, 40) == 0:
                    raise _Stop("PRIVATE_SAMPLE_FAILED")
                matches = discover(pid)
                if len(matches) == 1:
                    hwnd = matches[0]
                    break
                if time.monotonic() > end:
                    raise _Stop("PRIVATE_WINDOW_NOT_FOUND")
            time.sleep(0.7)
            if action in _STRICT:
                result = _policy_case(action, hwnd, pid, folder, phase)
                return {**result, "input_desktop_checks": samples}
            first = phase("passive" if passive else "apply")
            result = {"operation": action, "ok": False, "apply": first,
                      "passive": passive, "forced_accessibility": force_accessibility,
                      "input_desktop_checks": samples}
            if passive:
                result["ok"] = _phase_ready(first, "passive")
            elif first.get("attempted") is True:
                second = phase("verify")
                result.update(readback=second, input_desktop_checks=samples,
                              ok=(_phase_ready(first, "apply") and _phase_ready(second, "verify")
                                  and second["before"] == second["after"] == first["after"]))
            return result
        finally:
            try:
                win32job.TerminateJobObject(job, 0)
                for handle in processes:
                    win32event.WaitForSingleObject(handle, 2000)
                    win32api.CloseHandle(handle)
            finally:
                win32api.CloseHandle(job)
    finally:
        desk.CloseDesktop()


def probe(action="all", *, passive=False, force_accessibility=False):
    if action in (*_STRICT, "strict") and (passive or force_accessibility):
        raise _Stop("STRICT_OPTIONS_UNSUPPORTED")
    if action not in (*_OPERATIONS, *_STRICT, "all", "strict") or sys.platform != "win32":
        raise _Stop("UNSUPPORTED_PROBE")
    if not _RUNTIME.is_file():
        raise _Stop("ELECTRON_41_LAB_UNAVAILABLE")
    with _RUNTIME.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != _HASH:
            raise _Stop("UNEXPECTED_ELECTRON_RUNTIME")
    results = []
    cases = _OPERATIONS if action == "all" else _STRICT if action == "strict" else (action,)
    for operation in cases:
        with tempfile.TemporaryDirectory(prefix="electron-stock-") as tmp:
            results.append(_isolated(_RUNTIME, operation, Path(tmp), passive, force_accessibility))
    return {"ok": all(r["ok"] for r in results), "operations": results}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--action", choices=(*_OPERATIONS, *_STRICT, "all", "strict"), default="all")
    parser.add_argument("--passive", action="store_true")
    parser.add_argument("--force-accessibility", action="store_true")
    options = parser.parse_args()
    try:
        report = probe(options.action, passive=options.passive,
                       force_accessibility=options.force_accessibility)
    except _Stop as exc:
        report = {"ok": False, "error": str(exc)}
    except Exception as exc:
        report = {"ok": False, "error": type(exc).__name__}
    print(json.dumps(report))
    sys.exit(0 if report["ok"] else 1)
