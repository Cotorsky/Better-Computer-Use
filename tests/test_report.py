from contextlib import contextmanager
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from bcu import listview as lv


class Example:
    write_attempted=False
    top=0
    selected=[1,3]

    def fingerprint(self,*args):return {"target":48}
    @contextmanager
    def watch(self,*args):
        yield lambda:None
    def state(self,*args):
        return 80,self.top,10,self.selected.copy()
    def background_only(self,*args):return 9
    def ask(self,child,msg,index,flag):
        assert (msg,index,flag)==(lv._REVEAL,45,0)
        self.top=36
        return True


class ReportTests(TestCase):
    def setUp(self):
        self.d=Example()
        self.w=SimpleNamespace(hwnd=55,pid=44,executable="test.exe")
        proc=patch.object(lv.scroll,"_process_birth",return_value="123")
        proc.start()
        self.addCleanup(proc.stop)

    def test_reveal_preserves_selection(self):
        plan=lv._transaction(self.d,self.w,7,45,None)
        self.assertFalse(self.d.write_attempted)
        r=lv._transaction(self.d,self.w,7,45,plan["guard"])
        self.assertTrue(r["verified"] and r["selection_preserved"])

    def test_stale_content(self):
        plan=lv._transaction(self.d,self.w,7,45,None)
        self.d.selected=[2,5]
        with self.assertRaisesRegex(lv._Stop,"PREVIEW_STALE"):
            lv._transaction(self.d,self.w,7,45,plan["guard"])
        self.assertFalse(self.d.write_attempted)

    def test_refuse_custom_views(self):
        for style in (0,0x40001001,0x40000401,0x40002001,0x40000002):
            with self.assertRaises(lv._Stop):
                lv._Report.validate_control("SysListView32","SysListView32",style)
        self.assertFalse(lv.valid("report.reveal",{"index":-1,"child_hwnd":22}))
        lv._Report.validate_control("SysListView32","SysListView32",0x40000001)


import os
import sys
import json
import subprocess
from pathlib import Path
import unittest


@unittest.skipUnless(os.getenv("BCU_TEST_REPORT")=="1","Explicit synthetic ListView")
class LiveReportTests(TestCase):
    def test_scroll_and_verify_no_selection_change(self):
        from bcu import live, desktop
        fixture=Path(__file__).with_name("_report_fixture.py")
        with subprocess.Popen([sys._base_executable,"-I","-S",str(fixture)],stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE,creationflags=subprocess.CREATE_NO_WINDOW) as app:
            try:
                target=json.loads(app.stdout.readline())
                self.assertEqual(target["pid"],app.pid)
                key=desktop.bind_window(target["hwnd"],target["pid"])["binding"]
                with patch.dict(os.environ,BCU_WINDOW_ACTIONS="report.reveal"):
                    plans=live.WindowPlans()
                    for index in (70,0):
                        p=plans.preview(key,"report.reveal",{"child_hwnd":target["child"],"index":index})
                        self.assertTrue("plan" in p,p)
                        result=plans.apply(p["plan"])
                        self.assertTrue(result.get("verified"),result)
                        self.assertTrue(result["selection_preserved"])
                        self.assertEqual(result["selected_count"],1)
                        self.assertTrue(result["changed"])
                        self.assertFalse(plans.apply(p["plan"])["ok"])
                desktop.release_window(key)
            finally:
                app.stdin.close()
                try:app.wait(timeout=2)
                except subprocess.TimeoutExpired:app.kill();app.wait(timeout=2)
