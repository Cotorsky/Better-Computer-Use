"""Private Excel worker. Write only a fresh testable value table. No existing workbooks."""
import ctypes as c
from ctypes import wintypes as w
import json
import sys
import time
import win32process
import win32gui
import win32com.client


def run(path, rows):
    initial = win32gui.GetForegroundWindow()
    before = set(win32process.EnumProcesses())
    if not initial:
        return {"ok": False, "error": "NO_ACTIVE_DESKTOP"}
    user = c.WinDLL("user32")
    func = c.WINFUNCTYPE(None, w.HANDLE, w.DWORD, w.HWND, w.LONG, w.LONG, w.DWORD, w.DWORD)
    changes = []

    @func
    def observe(_, event, hwnd, *rest):
        if hwnd != initial:
            changes.append(True)

    user.SetWinEventHook.argtypes = [w.DWORD, w.DWORD, w.HMODULE, func, w.DWORD, w.DWORD, w.DWORD]
    user.SetWinEventHook.restype = w.HANDLE
    user.UnhookWinEvent.argtypes = [w.HANDLE]
    hook = user.SetWinEventHook(3, 3, None, observe, 0, 0, 0)
    if not hook:
        return {"ok": False, "error": "NO_MONITOR"}
    owned = False
    app = book = area = None
    stage = "create"

    def check():
        win32gui.PumpWaitingMessages()
        if changes or win32gui.GetForegroundWindow() != initial:
            raise RuntimeError("FOREGROUND_CHANGED")

    try:
        try:
            app = win32com.client.DispatchEx("Excel.Application")
            pid = win32process.GetWindowThreadProcessId(app.Hwnd)[1]
            if not pid or pid in before or app.Visible or app.Workbooks.Count:
                raise RuntimeError("INSTANCE_NOT_ISOLATED")
            owned = True
            check()
            app.AutomationSecurity = 3
            app.EnableEvents = False
            app.DisplayAlerts = False
            app.ScreenUpdating = False
            stage = "write"
            book = app.Workbooks.Add(-4167)  # xlWBATWorksheet
            check()
            n, m = len(rows), len(rows[0])
            def region():
                sheet = book.Worksheets(1)
                return sheet.Range(sheet.Cells(1, 1), sheet.Cells(n, m))
            area = region()
            values = tuple(tuple("'" + v if isinstance(v, str) else v for v in row)
                           for row in rows)
            area.Value2 = values[0][0] if n == m == 1 else values
            if area.HasFormula is not False:
                raise RuntimeError("FORMULA_DETECTED")
            area = None
            check()
            stage = "save"
            book.SaveAs(path, FileFormat=51, AddToMru=False)
            book.Close(False)
            book = None
            check()
            stage = "verify"
            book = app.Workbooks.Open(path, UpdateLinks=0, ReadOnly=True, AddToMru=False)
            area = region()
            actual = area.Value2
            if n == m == 1:
                actual = ((actual,),)
            if (area.HasFormula is not False or [list(row) for row in actual] != rows
                    or any((type(v) is bool) != (type(w) is bool)
                           for a, b in zip(actual, rows) for v, w in zip(a, b))):
                raise RuntimeError("READBACK_MISMATCH")
            check()
        finally:
            area = None
            if owned:
                try:
                    if book is not None:
                        book.Close(False)
                finally:
                    app.Quit()
            book = app = None
        time.sleep(0.1)
        check()
        return {"ok": True, "verified": True, "foreground_changes_seen": 0}
    except Exception as exc:
        return {"ok": False, "stage": stage, "foreground_changes_seen": len(changes),
                "error": str(exc) if type(exc) is RuntimeError else type(exc).__name__}
    finally:
        user.UnhookWinEvent(hook)


if __name__ == "__main__":
    print(json.dumps(run(sys.argv[1], json.load(sys.stdin.buffer))))
