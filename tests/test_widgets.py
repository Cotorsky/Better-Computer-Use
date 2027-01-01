"""Opt-in, real stock Qt and Electron apps with their own explicitly registered controls."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from bcu import desktop, live, widgets

ROOT = Path(__file__).absolute().parents[1]
EXE = ROOT / "build/electron-lab/runtime/electron.exe"


@contextmanager
def electron():
    import win32gui, win32process
    initial = win32gui.GetForegroundWindow()
    token = secrets.token_hex(32)
    with tempfile.TemporaryDirectory(prefix="bcu-electron-") as folder:
        temp = Path(folder)
        env = {k:v for k,v in os.environ.items() if k.upper() in
               {"SYSTEMROOT","WINDIR","COMSPEC","OS","NUMBER_OF_PROCESSORS","PROCESSOR_ARCHITECTURE","PROGRAMFILES"}}
        env.update(BCU_TEST_DIR=folder, BCU_TEST_TOKEN=token,USERPROFILE=folder,TEMP=folder,TMP=folder,
                   APPDATA=folder,LOCALAPPDATA=folder,PATH=os.path.join(os.environ["SystemRoot"],"System32"))
        with subprocess.Popen([str(EXE),str(ROOT/"tests/electron-fixture/main.cjs")],
                              env=env, cwd=folder, creationflags=subprocess.CREATE_NO_WINDOW,
                              stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL) as p:
            try:
                ready = temp/"ready.json"
                for _ in range(120):
                    if ready.exists() or p.poll() is not None: break
                    time.sleep(.1)
                info=json.loads(ready.read_bytes())
                assert p.pid == info["pid"] == win32process.GetWindowThreadProcessId(info["hwnd"])[1]
                assert initial and initial == win32gui.GetForegroundWindow()
                yield info,None,token
                assert initial == win32gui.GetForegroundWindow()
            finally:
                (temp/"stop").touch()
                try: p.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait(timeout=2)


class Widgets(unittest.TestCase):
    def test_bad_arguments(self):
        for action,p in [
            ("widget.append",{"widget":"edit","text":"bad\\\n"}),
            ("widget.check",{"widget":"check","checked":"no"}),
            ("widget.invoke",{"widget":"button","command":"refresh"}),
            ("widget.select",{"widget":"list","index":True}),
            ("widget.scroll",{"widget":"scroll","lines":11}),
            ("widget.scroll",{"widget":"scroll","lines":0}),
            ("widget.invoke",{"widget":"#id"})]:
            self.assertFalse(widgets.valid(action,p))

    def run_sample(self, provider, exe, qt=False):
        actions = [
            ("widget.append",{"widget":"edit","text":"你好，爱弥斯！"}),
            ("widget.check",{"widget":"check","checked":True}),
            ("widget.invoke",{"widget":"button"}),
            ("widget.select",{"widget":"list","index":2}),
            ("widget.scroll",{"widget":"list" if qt else "scroll","lines":3}),
        ]
        with tempfile.TemporaryDirectory() as tmp, provider() as (app, status, token):
            pid, hwnd=app["pid"],app["hwnd"]
            attach=desktop.bind_window(hwnd,pid)
            self.assertTrue(attach["ok"],attach)
            key=attach["binding"]
            try:
                rule_file=Path(tmp)/"rules.json"
                allowed={}
                for action,p in actions: allowed.setdefault(p["widget"],[]).append(action)
                rules={"apps":[{"exe":str(exe),"class":attach["window"]["class_name"],
                                "token":token,"widgets":allowed}]}
                rule_file.write_text(json.dumps(rules),encoding="utf8")
                plans=live.WindowPlans()
                with patch.dict(os.environ,BCU_WINDOW_ACTIONS=",".join(sorted(widgets.ACTIONS)),
                                BCU_WIDGET_RULES=str(rule_file)):
                    for action,p in actions:
                        preview=plans.preview(key,action,p)
                        self.assertIn("plan",preview,(action,preview))
                        result=plans.apply(preview["plan"])
                        self.assertTrue(result.get("verified"),(action,result))
                        self.assertEqual(result["focus_changes_seen"],0)
                        self.assertEqual(result["foreground_changes_seen"],0)
                        self.assertFalse(plans.apply(preview["plan"])["ok"])
                    if qt:
                        final=status()
                        self.assertEqual(final["text"],"sample你好，爱弥斯！")
                        self.assertEqual(final["selected"],2)
                        self.assertEqual(final["count"],1)
                        self.assertTrue(final["checked"])
                        self.assertGreater(final["position"],0)
            finally:
                desktop.release_window(key)

    @unittest.skipUnless(os.getenv("BCU_TEST_QT")=="1","Local Qt 6 test runtime")
    def test_qt(self):
        if __package__:
            from ._qt_host import sample
        else:
            from _qt_host import sample
        self.run_sample(sample,sys._base_executable,True)

    @unittest.skipUnless(os.getenv("BCU_TEST_ELECTRON")=="1","Local Electron runtime")
    def test_electron(self):
        self.run_sample(electron,EXE)
