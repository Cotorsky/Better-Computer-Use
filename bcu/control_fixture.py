"""Independent, off-screen standard Windows controls for explicit integration tests only."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
from unittest.mock import patch


def _sample():
    import win32api as api
    import win32con as con
    import win32gui as gui

    def handle(window, message, wp, lp):
        if message == con.WM_COMMAND and wp == 103 and lp == gui.GetDlgItem(window, 103):
            counter = gui.GetDlgItem(window, 104)
            gui.SetWindowText(counter, str(int(gui.GetWindowText(counter)) + 1))
            return 0
        if message == con.WM_MOUSEACTIVATE:
            return con.MA_NOACTIVATE
        return gui.DefWindowProc(window, message, wp, lp)

    instance = api.GetModuleHandle(None)
    wc = gui.WNDCLASS()
    wc.hInstance = instance
    wc.lpszClassName = "BcuControlsTestWindow"
    wc.lpfnWndProc = handle
    gui.RegisterClass(wc)
    root = gui.CreateWindowEx(
        con.WS_EX_NOACTIVATE | con.WS_EX_TOOLWINDOW, wc.lpszClassName, "BCU control fixture",
        con.WS_CAPTION | con.WS_POPUP, api.GetSystemMetrics(con.SM_XVIRTUALSCREEN) - 1600,
        api.GetSystemMetrics(con.SM_YVIRTUALSCREEN), 400, 450, 0, 0, instance, None)
    try:
        ids = {}
        for cid, cls, caption, style in [
            (101, "Button", "Show preview", con.BS_AUTOCHECKBOX),
            (102, "ComboBox", "", con.CBS_DROPDOWNLIST),
            (103, "Button", "Refresh", con.BS_PUSHBUTTON),
            (104, "Static", "0", con.SS_LEFT),
            (105, "Button", "Delete", con.BS_PUSHBUTTON),
            (106, "Button", "Refresh", con.BS_DEFPUSHBUTTON),
            (107, "Button", "Indeterminate", con.BS_AUTO3STATE),
            (108, "ComboBox", "", con.CBS_DROPDOWN),
        ]:
            ids[cid] = gui.CreateWindowEx(
                0, cls, caption, con.WS_CHILD | con.WS_VISIBLE | style,
                12, 10 + (cid - 101) * 46, 260, 120 if cls == "ComboBox" else 32,
                root, cid, instance, None)
        for value in ("Small", "Large", "Duplicate", "Duplicate"):
            gui.SendMessage(ids[102], con.CB_ADDSTRING, 0, value)
        gui.SendMessage(ids[102], con.CB_SETCURSEL, 0, 0)
        gui.ShowWindow(root, con.SW_SHOWNOACTIVATE)
        print(json.dumps({"hwnd": root, "pid": os.getpid(), "ids": ids,
                          "executable": sys.executable, "window_class": wc.lpszClassName}), flush=True)
        stop = threading.Event()

        def wait_owner():
            try:
                os.read(sys.stdin.fileno(), 1)
            finally:
                stop.set()

        threading.Thread(target=wait_owner, daemon=True).start()
        end = time.monotonic() + 105
        while not stop.is_set() and time.monotonic() < end:
            gui.PumpWaitingMessages()
            stop.wait(.005)
    finally:
        gui.DestroyWindow(root)


def rules_for(sample):
    common = dict(executable=sample["executable"], window_class=sample["window_class"])
    return {"version": 1, "rules": [
        dict(**common, action="control.check", control_id=101, caption="Show preview"),
        dict(**common, action="control.select", control_id=102,
             items={"0": "Small", "1": "Large", "2": "Duplicate"}),
        dict(**common, action="control.invoke", control_id=103, caption="Refresh",
             result_id=104, result={"kind": "counter_increment"}),
    ]}


@contextmanager
def fixture():
    with subprocess.Popen([sys.executable, "-I", str(Path(__file__).resolve()), "--fixture"],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          creationflags=subprocess.CREATE_NO_WINDOW) as child:
        try:
            sample = json.loads(child.stdout.readline())
            # A venv launcher may delegate to its base interpreter. Read the OS identity
            # for the new fixture only, never arbitrary application data.
            import win32api as api
            import win32con as con
            import ctypes as ct
            from ctypes import wintypes as wt
            process = api.OpenProcess(con.PROCESS_QUERY_LIMITED_INFORMATION, False, sample["pid"])
            try:
                buf = ct.create_unicode_buffer(32768)
                n = wt.DWORD(len(buf))
                query = ct.windll.kernel32.QueryFullProcessImageNameW
                query.argtypes = [wt.HANDLE, wt.DWORD, wt.LPWSTR, ct.POINTER(wt.DWORD)]
                if not query(int(process), 0, buf, ct.byref(n)):
                    raise RuntimeError("Cannot verify fixture path")
                sample["executable"] = buf.value
            finally:
                process.Close()
            sample["ids"] = {int(key): value for key, value in sample["ids"].items()}
            with tempfile.TemporaryDirectory(prefix="bcu-controls-") as tmp:
                sample["rules_file"] = Path(tmp) / "controls.json"
                sample["rules_file"].write_text(json.dumps(rules_for(sample)), encoding="utf-8")
                with patch.dict(os.environ, BCU_CONTROL_RULES=str(sample["rules_file"])):
                    yield sample
        finally:
            child.stdin.close()
            try:
                child.wait(timeout=3)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(timeout=3)


if __name__ == "__main__" and sys.argv[1:] == ["--fixture"]:
    _sample()
