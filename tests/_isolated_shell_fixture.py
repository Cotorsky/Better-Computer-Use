"""Test-only Shell host. A worker on the input desktop cannot pass the first gate."""

import ctypes as ct
from ctypes import wintypes as wt
import os
from pathlib import Path
import secrets
import subprocess
import sys
import sysconfig
import tempfile
import time


def _isolated(expected):
    user = ct.WinDLL("user32")
    user.GetThreadDesktop.restype = user.OpenInputDesktop.restype = wt.HANDLE
    user.GetUserObjectInformationW.argtypes = [
        wt.HANDLE, ct.c_int, ct.c_void_p, wt.DWORD, ct.POINTER(wt.DWORD)
    ]
    user.CloseDesktop.argtypes = [wt.HANDLE]

    def name(handle):
        buf = ct.create_unicode_buffer(256)
        size = wt.DWORD(0)
        if not user.GetUserObjectInformationW(handle, 2, buf, ct.sizeof(buf), ct.byref(size)):
            return ""
        return buf.value

    current = user.GetThreadDesktop(ct.WinDLL("kernel32").GetCurrentThreadId())
    active = user.OpenInputDesktop(0, False, 1)  # DESKTOP_READOBJECTS only
    if not current or not active:
        return False
    try:
        return (expected.startswith("BCU-test-") and name(current) == expected
                and name(active) not in ("", expected))
    finally:
        user.CloseDesktop(active)


def _child(desktop, purelib):
    if not _isolated(desktop):
        return 10
    import site
    site.addsitedir(purelib)
    import pythoncom
    import win32con
    import win32gui as gui
    import win32process
    from win32com.client.dynamic import Dispatch
    from win32com.shell import shell, shellcon
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from bcu import explorer

    def wait_for(condition):
        until = time.monotonic() + 3
        while time.monotonic() < until:
            gui.PumpWaitingMessages()
            try:
                if condition():
                    return True
            except pythoncom.com_error:
                pass
            time.sleep(0.025)
        return False

    stage = 11
    with tempfile.TemporaryDirectory(prefix="bcu-test-view-") as tmp:
        folder = Path(tmp)
        (folder / "one.txt").write_bytes(b"1")
        host, browser = None, None
        try:
            # Hidden private host, in-process implementation. No Shell.Application,
            # no navigation of existing windows and no ShowWindow call.
            host = gui.CreateWindowEx(
                win32con.WS_EX_NOACTIVATE | win32con.WS_EX_TOOLWINDOW,
                "Static", "BCU private view", win32con.WS_POPUP,
                -2000, -2000, 600, 380, 0, 0, 0, None,
            )
            stage = 12
            browser = pythoncom.CoCreateInstance(
                "{71F96385-DDD6-48D3-A0C1-AE06E8B055FB}", None,
                pythoncom.CLSCTX_INPROC_SERVER, shell.IID_IExplorerBrowser,
            )
            stage = 13
            # EBO_NOPERSISTVIEWSTATE prevents saving layout preferences.
            browser.SetOptions(shellcon.EBO_NAVIGATEONCE | shellcon.EBO_NOTRAVELLOG | 0x80)
            browser.Initialize(host, (0, 0, 600, 380), (shellcon.FVM_DETAILS, shellcon.FWF_NOWEBVIEW))
            stage = 14
            pidl, _ = shell.SHILCreateFromPath(str(folder), 0)
            browser.BrowseToIDList(
                pidl, shellcon.SBSP_SAMEBROWSER | shellcon.SBSP_WRITENOHISTORY
            )
            stage = 15
            if not wait_for(lambda: browser.GetCurrentView(shell.IID_IShellView)):
                return stage
            view = browser.GetCurrentView(shell.IID_IShellView)
            listing = view.QueryInterface(shell.IID_IFolderView)
            hwnd = view.GetWindow()

            def safe():
                return (_isolated(desktop) and gui.IsChild(host, hwnd)
                        and win32process.GetWindowThreadProcessId(hwnd)[1] == os.getpid()
                        and not gui.IsWindowVisible(host)
                        and view.GetWindow() == hwnd)

            stage = 16
            if not safe() or not wait_for(lambda: listing.ItemCount(shellcon.SVGIO_ALLVIEW) == 1):
                return stage
            if listing.ItemCount(shellcon.SVGIO_SELECTION):
                return 17
            (folder / "two.txt").write_bytes(b"2")
            stage = 18
            if not safe():
                return stage
            view.Refresh()
            if not wait_for(lambda: listing.ItemCount(shellcon.SVGIO_ALLVIEW) == 2):
                return stage
            stage = 19
            if listing.ItemCount(shellcon.SVGIO_SELECTION):
                return stage
            wanted = folder / "two.txt"
            document = Dispatch(view.GetItemObject(shellcon.SVGIO_BACKGROUND, pythoncom.IID_IDispatch))
            native = (host, os.getpid(), "fixture", host, hwnd, False)

            class FixtureGuard:
                def check(self):
                    if not safe():
                        raise explorer._Refused("ISOLATION_LOST")

            def observe():
                return explorer._view_state(native, view, document, wanted.name)

            args = {"action": "select", "apply": False, "key": secrets.token_hex(32)}
            guard = FixtureGuard()
            stage = 22
            preview = explorer._execute(args, observe, guard)
            if not preview["ok"] or preview["no_change"]:
                return stage
            stage = 20
            if not safe():
                return stage
            args.update(apply=True, digest=preview["_digest"])
            outcome = explorer._execute(args, observe, guard)
            if not outcome["ok"]:
                return 23 if outcome["outcome"] == "unknown" else 24
            if not wait_for(lambda: listing.ItemCount(shellcon.SVGIO_SELECTION) == 1):
                return stage
            stage = 21
            selected = view.GetItemObject(shellcon.SVGIO_SELECTION, shell.IID_IShellItemArray)
            if (selected.GetCount() != 1 or not safe()
                    or Path(selected.GetItemAt(0).GetDisplayName(shellcon.SIGDN_FILESYSPATH)) != wanted):
                return stage
            return 0
        except Exception:
            return stage
        finally:
            if browser:
                browser.Destroy()
            if host:
                gui.DestroyWindow(host)


def _launch():
    import win32con
    import win32event
    import win32process
    user = ct.WinDLL("user32")
    user.CreateDesktopW.restype = wt.HANDLE
    user.CloseDesktop.argtypes = [wt.HANDLE]
    name = "BCU-test-" + secrets.token_hex(16)
    access = (win32con.DESKTOP_CREATEWINDOW | win32con.DESKTOP_CREATEMENU
              | win32con.DESKTOP_READOBJECTS | win32con.DESKTOP_WRITEOBJECTS
              | win32con.DESKTOP_ENUMERATE)
    private = user.CreateDesktopW(name, None, None, 0, access, None)
    if not private:
        return 8
    try:
        startup = win32process.STARTUPINFO()
        startup.lpDesktop = name
        startup.dwFlags = win32con.STARTF_USESHOWWINDOW
        startup.wShowWindow = win32con.SW_HIDE
        command = subprocess.list2cmdline([
            sys._base_executable, "-I", "-S", str(Path(__file__).resolve()),
            name, sysconfig.get_path("purelib"),
        ])
        child, thread, _, _ = win32process.CreateProcess(
            sys._base_executable, command, None, None, False, win32con.CREATE_NO_WINDOW,
            None, None, startup,
        )
        thread.Close()
        try:
            if win32event.WaitForSingleObject(child, 15000) != win32event.WAIT_OBJECT_0:
                win32process.TerminateProcess(child, 9)
                win32event.WaitForSingleObject(child, 2000)
                return 9
            return win32process.GetExitCodeProcess(child)
        finally:
            child.Close()
    finally:
        user.CloseDesktop(private)


def isolated_probe():
    from concurrent.futures import ThreadPoolExecutor
    from bcu.explorer import _Guard
    guard = _Guard(0)
    try:
        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(_launch)
            while not future.done():
                guard.check()
                time.sleep(0.02)
            result = future.result()
        guard.check()
        return {"stage": result, "foreground_changes_seen": guard.changes}
    finally:
        guard.close()


if __name__ == "__main__":
    sys.exit(_child(sys.argv[1], sys.argv[2]))
