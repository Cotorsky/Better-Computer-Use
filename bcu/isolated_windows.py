"""One private-desktop process group. The caller provides only the fixed VS Code test host."""

import subprocess
import time
import uuid


class IsolatedHostError(RuntimeError):
    """Errors contain stable codes only. Do not expose Windows paths or host logs."""


def run_vscode(exe, root, env):
    import win32api
    import win32con
    import win32event
    import win32job
    import win32process
    import win32service

    def input_desktop():
        handle = win32service.OpenInputDesktop(0, False, win32con.DESKTOP_READOBJECTS)
        try:
            return win32service.GetUserObjectInformation(handle, win32con.UOI_NAME)
        finally:
            handle.CloseDesktop()

    station = win32service.GetProcessWindowStation()
    if win32service.GetUserObjectInformation(station, win32con.UOI_NAME).casefold() != "winsta0":
        raise IsolatedHostError("INTERACTIVE_SESSION_REQUIRED")
    original = input_desktop()
    name = "BcuDiagnostic" + uuid.uuid4().hex
    args = [
        str(exe), "--user-data-dir=" + str(root / "profile"),
        "--extensions-dir=" + str(root / "extensions"),
        "--extensionDevelopmentPath=" + str(root / "runner"),
        "--extensionTestsPath=" + str(root / "runner" / "isolated_diagnostics.js"),
        "--new-window", "--skip-welcome", "--skip-release-notes",
        "--disable-telemetry", "--disable-updates", "--disable-gpu", "--disable-extensions",
    ]
    # No workspace argument and no trust overrides. Only an undisplayed desktop is allowed.
    rights = (win32con.DESKTOP_READOBJECTS | win32con.DESKTOP_ENUMERATE
              | win32con.DESKTOP_CREATEWINDOW | win32con.DESKTOP_WRITEOBJECTS
              | win32con.DESKTOP_CREATEMENU)
    desk = win32service.CreateDesktop(name, 0, rights, None)
    try:
        job = win32job.CreateJobObject(None, name + "Job")
        try:
            limits = win32job.QueryInformationJobObject(job, win32job.JobObjectExtendedLimitInformation)
            limits["BasicLimitInformation"]["LimitFlags"] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            win32job.SetInformationJobObject(job, win32job.JobObjectExtendedLimitInformation, limits)
            startup = win32process.STARTUPINFO()
            startup.lpDesktop = "WinSta0\\" + name
            process, thread, pid, _ = win32process.CreateProcess(
                str(exe), subprocess.list2cmdline(args), None, None, False,
                win32con.CREATE_SUSPENDED, env, str(root), startup)
            try:
                try:
                    win32job.AssignProcessToJobObject(job, process)
                except BaseException:
                    win32process.TerminateProcess(process, 1)
                    raise
                if input_desktop() != original or original == name:
                    raise IsolatedHostError("INPUT_DESKTOP_CHANGED")
                window_seen = False
                checks = 1
                deadline = time.monotonic() + 35
                win32process.ResumeThread(thread)
                while win32event.WaitForSingleObject(process, 100) != win32con.WAIT_OBJECT_0:
                    if input_desktop() != original:
                        raise IsolatedHostError("INPUT_DESKTOP_CHANGED")
                    checks += 1
                    if time.monotonic() >= deadline:
                        raise IsolatedHostError("HOST_TIMEOUT")
                    if not window_seen:
                        for hwnd in desk.EnumDesktopWindows():
                            try:
                                if win32process.GetWindowThreadProcessId(hwnd)[1] == pid:
                                    window_seen = True
                                    break
                            except win32api.error:
                                pass  # The private test window closed during enumeration.
                if not window_seen or input_desktop() != original:
                    raise IsolatedHostError("ISOLATION_NOT_VERIFIED")
                return win32process.GetExitCodeProcess(process), checks + 1
            finally:
                win32api.CloseHandle(thread)
                win32api.CloseHandle(process)
        finally:
            try:
                # Only processes assigned to this fresh job are ever touched.
                win32job.TerminateJobObject(job, 0)
                for _ in range(60):
                    if not win32job.QueryInformationJobObject(
                            job, win32job.JobObjectBasicAccountingInformation)["ActiveProcesses"]:
                        break
                    time.sleep(0.05)
            finally:
                win32api.CloseHandle(job)
    finally:
        desk.CloseDesktop()
