"""Exercise a withdrawn Tk board on a private, non-input desktop only."""
import os
from contextlib import contextmanager
from pathlib import Path
import runpy
import secrets
import subprocess
import sys
import sysconfig
import unittest

UI=Path(__file__).absolute().parents[1]/"scripts"/"workbench_ui.pyw"


@contextmanager
def _no_private_activation(name,isolated):
    """Tk can try to activate its invisible wrapper on first layout.

    Veto activation and focus **only** on this disposable Tk thread, on
    a non-input desktop. No global hook or keyboard/mouse event handling.
    """
    import ctypes as ct
    from bcu.scroll import _bind
    user=ct.WinDLL("user32")
    thread=ct.WinDLL("kernel32").GetCurrentThreadId()
    if not thread or not isolated(name):
        raise RuntimeError("Private thread required")
    proc=ct.WINFUNCTYPE(ct.c_ssize_t,ct.c_int,ct.c_size_t,ct.c_ssize_t)
    forward=_bind(user,"CallNextHookEx",ct.c_ssize_t,ct.c_void_p,ct.c_int,ct.c_size_t,ct.c_ssize_t)

    @proc
    def reject_own_activation(code,wparam,lparam):
        if code in (5,9):  # HCBT_ACTIVATE, HCBT_SETFOCUS
            return 1
        return forward(None,code,wparam,lparam)

    install=_bind(user,"SetWindowsHookExW",ct.c_void_p,ct.c_int,proc,ct.c_void_p,ct.c_ulong)
    token=install(5,reject_own_activation,None,thread)  # WH_CBT on current thread only
    if not token:
        raise RuntimeError("Private activation guard unavailable")
    try:
        yield
    finally:
        if not _bind(user,"UnhookWindowsHookEx",ct.c_int,ct.c_void_p)(token):
            raise RuntimeError("Private activation guard release failed")


class Fake:
    def __init__(self):
        self.jobs=[]

    def workbench_submit(self,kind,params):
        entry={"ok":True,"job_id":"test"+str(len(self.jobs)),"state":"queued","kind":kind,"elapsed_ms":0}
        self.jobs.append(entry)
        return entry

    def workbench_status(self,key=""):
        if key:
            return next(x for x in self.jobs if x["job_id"]==key)
        return {"ok":True,"jobs":self.jobs}

    def workbench_cancel(self,key):
        record=self.workbench_status(key)
        record.update(state="cancelled")
        return record


@unittest.skipUnless(os.getenv("BCU_TEST_PANEL")=="1","Explicitly request withdrawn Tk test")
class PanelTests(unittest.TestCase):
    def test_withdrawn(self):
        import win32con,win32event,win32process,win32service
        name="BCU-test-"+secrets.token_hex(16)
        rights=(win32con.DESKTOP_CREATEWINDOW | win32con.DESKTOP_CREATEMENU |
                win32con.DESKTOP_READOBJECTS | win32con.DESKTOP_WRITEOBJECTS | win32con.DESKTOP_ENUMERATE)
        private=win32service.CreateDesktop(name,0,rights,None)
        try:
            startup=win32process.STARTUPINFO()
            startup.lpDesktop="WinSta0\\"+name
            startup.dwFlags=win32con.STARTF_USESHOWWINDOW
            startup.wShowWindow=win32con.SW_HIDE
            args=[sys._base_executable,"-I","-S","-B",str(Path(__file__).resolve()),
                  name,sysconfig.get_path("purelib")]
            child,thread,_,_=win32process.CreateProcess(
                sys._base_executable,subprocess.list2cmdline(args),None,None,False,
                subprocess.CREATE_NO_WINDOW,None,None,startup)
            thread.Close()
            try:
                if win32event.WaitForSingleObject(child,15000)!=win32event.WAIT_OBJECT_0:
                    win32process.TerminateProcess(child,9)
                    win32event.WaitForSingleObject(child,2000)
                    self.fail("Private workbench timeout")
                rc=win32process.GetExitCodeProcess(child)
                self.assertEqual(rc,0,"Private workbench failed at line "+str(rc-100)
                                 if rc>=100 else "Private workbench guard or layout")
            finally:
                child.Close()
        finally:
            private.CloseDesktop()

    def _exercise(self,name,isolated):
        # The origin and focus of unrelated applications on the input
        # desktop cannot be used as a signal about this private fixture.
        from bcu.scroll import _Desktop
        import ctypes as ct
        import win32gui
        # NULL is expected for both values on this inactive thread. Use
        # nullable HWNDs instead of wrappers that can throw on a NULL HWND.
        user=ct.WinDLL("user32")
        user.GetActiveWindow.restype=user.GetFocus.restype=ct.c_void_p
        notices=[]
        with _no_private_activation(name,isolated),_Desktop().hooks(lambda event,*_:notices.append(event)) as pump:
            def verify():
                pump()
                self.assertTrue(isolated(name))
                self.assertFalse(win32gui.GetForegroundWindow())
                self.assertIsNone(user.GetActiveWindow())
                self.assertIsNone(user.GetFocus())
                self.assertFalse(notices,"Workbench received activation or focus")
            verify()
            self._layout(verify)
            verify()

    def _layout(self,verify):
        import tkinter as tk
        import win32gui
        module=runpy.run_path(str(UI))
        initial=win32gui.GetForegroundWindow()
        root=tk.Tk()
        root.withdraw()
        try:
            verify()
            api=Fake()
            board=module["Board"](root,api)
            root.update_idletasks()
            verify()
            self.assertFalse(root.winfo_ismapped())
            self.assertEqual([],api.jobs)
            board.code.insert("1.0","{}")
            board.diagnose()
            board.name.insert(0,"test.blend")
            board.inspect()
            self.assertEqual(2,len(api.jobs))
            board.cancel_selected()
            self.assertEqual("cancelled",api.jobs[1]["state"])
            api.jobs[0].update(state="succeeded",result={"ok":True,"counts":{
                 "error":1,"warning":0,"information":0,"hint":0},
                 "issues":[dict(line=3,column=1,severity="error",code=2322)]})
            board.jobs.selection_set("test0")
            board.draw()
            self.assertIn("2322",board.report.get("1.0","end"))
            self.assertEqual(str(board.cancel["state"]),"disabled")
            self.assertEqual(initial,win32gui.GetForegroundWindow())
            verify()
        finally:
            root.destroy()


if __name__=="__main__":
    if len(sys.argv)!=3 or os.getenv("BCU_TEST_PANEL")!="1":
        sys.exit(8)
    folder=Path(__file__).resolve().parent
    sys.path.insert(0,str(folder))
    from _isolated_shell_fixture import _isolated
    if not _isolated(sys.argv[1]):
        sys.exit(10)
    import site
    site.addsitedir(sys.argv[2])
    sys.path.insert(0,str(folder.parent))
    try:
        PanelTests()._exercise(sys.argv[1],_isolated)
    except Exception as exc:
        import traceback
        # Non-console test host. Report the last fixture line, never app data.
        at=[f.lineno for f in traceback.extract_tb(exc.__traceback__) if Path(f.filename)==Path(__file__)]
        sys.exit(100+at[-1] if at else 99)
