"""Real Tk layout and queue controls, never map a window on the interactive desktop."""
import os
from pathlib import Path
import runpy
import unittest

UI=Path(__file__).absolute().parents[1]/"scripts"/"workbench_ui.pyw"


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
        import tkinter as tk
        import win32gui
        module=runpy.run_path(str(UI))
        initial=win32gui.GetForegroundWindow()
        root=tk.Tk()
        root.withdraw()
        try:
            api=Fake()
            board=module["Board"](root,api)
            root.update_idletasks()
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
        finally:
            root.destroy()
