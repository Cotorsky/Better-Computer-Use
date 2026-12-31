"""Exercise the installed VSIX on an isolated Windows desktop and synthetic project."""

import json
import shutil
import subprocess
import time
import uuid
from pathlib import Path

import win32api
import win32con
import win32event
import win32job
import win32process
import win32service


def _input_desktop():
    handle = win32service.OpenInputDesktop(0, False, win32con.DESKTOP_READOBJECTS)
    try:
        return win32service.GetUserObjectInformation(handle, win32con.UOI_NAME)
    finally:
        handle.CloseDesktop()


def _launch(exe, args, root, env):
    # No fallback to the input desktop. A private name is mandatory at process creation.
    name = "BcuTest" + uuid.uuid4().hex
    original = _input_desktop()
    desk = win32service.CreateDesktop(name, 0, win32con.GENERIC_ALL, None)
    job = win32job.CreateJobObject(None, name + "Job")
    try:
        limits = win32job.QueryInformationJobObject(job, win32job.JobObjectExtendedLimitInformation)
        limits["BasicLimitInformation"]["LimitFlags"] = win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        win32job.SetInformationJobObject(job, win32job.JobObjectExtendedLimitInformation, limits)
        start = win32process.STARTUPINFO()
        start.lpDesktop = "WinSta0\\" + name
        process, thread, pid, _ = win32process.CreateProcess(
            str(exe), subprocess.list2cmdline([str(exe), *args]), None, None, False,
            win32con.CREATE_SUSPENDED, env, str(root), start)
        try:
            try:
                win32job.AssignProcessToJobObject(job, process)
            except Exception:
                win32process.TerminateProcess(process, 1)
                raise
            if _input_desktop() != original or original == name:
                raise RuntimeError("Unexpected input desktop")
            observed_windows = set()

            win32process.ResumeThread(thread)
            deadline = time.monotonic() + 45
            while win32event.WaitForSingleObject(process, 100) != win32con.WAIT_OBJECT_0:
                if _input_desktop() != original:
                    raise RuntimeError("Input desktop changed during test")
                if not observed_windows:
                    for hwnd in desk.EnumDesktopWindows():
                        try:
                            if win32process.GetWindowThreadProcessId(hwnd)[1] == pid:
                                observed_windows.add(hwnd)
                        except win32api.error:
                            pass  # Race with a closing test window.
                if time.monotonic() >= deadline:
                    raise TimeoutError("Isolated test host timed out")
            if not observed_windows or _input_desktop() != original:
                raise RuntimeError("Could not verify desktop isolation")
            print("Verified test window on private desktop, input desktop unchanged at checks")
            return win32process.GetExitCodeProcess(process)
        finally:
            win32api.CloseHandle(thread)
            win32api.CloseHandle(process)
    finally:
        try:
            win32job.TerminateJobObject(job, 0)
            for _ in range(50):
                if not win32job.QueryInformationJobObject(
                    job, win32job.JobObjectBasicAccountingInformation
                )["ActiveProcesses"]:
                    break
                time.sleep(0.05)
        finally:
            win32api.CloseHandle(job)
            desk.CloseDesktop()


def test_in_private_desktop(exe, root, env):
    env = dict(env)
    env.pop("ELECTRON_RUN_AS_NODE", None)  # CLI only. The isolated test uses the real editor.
    workspace = root / "test-workspace"
    harness = root / "test-runner"
    workspace.mkdir()
    harness.mkdir()
    (workspace / "sample.txt").write_text("BCU synthetic fixture\n", encoding="utf-8")
    (harness / "package.json").write_text(json.dumps({
        "name": "bcu-integration-test", "publisher": "better-computer-use",
        "version": "0.0.1", "engines": {"vscode": "^1.85.0"},
    }), encoding="utf-8")
    script = harness / "runner.js"
    shutil.copyfile(Path(__file__).with_name("vscode_host_test.js"), script)
    args = [
        "--user-data-dir=" + str(root / "profile"),
        "--extensions-dir=" + str(root / "extensions"),
        "--extensionDevelopmentPath=" + str(harness),
        "--extensionTestsPath=" + str(script),
        # Only our synthetic one-file folder and disposable profile can reach this launch.
        "--new-window", "--skip-welcome", "--skip-release-notes", "--disable-workspace-trust",
        "--disable-telemetry", "--disable-updates", "--disable-gpu", str(workspace),
    ]
    result = root / "test-result.json"
    try:
        code = _launch(exe, args, root, env)
    finally:
        if result.exists():
            print("Host test:", result.read_text(encoding="utf-8")[:512])
    if code != 0 or not result.exists() or not json.loads(result.read_bytes()).get("ok"):
        raise RuntimeError(f"Isolated extension host test failed (exit {code})")
