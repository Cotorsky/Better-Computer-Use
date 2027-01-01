"""Classic WinForms wrappers need an independent OS class check, plus a verified owner."""
import json
import os
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch
from bcu import desktop, scroll, server


class FormsMatchTests(unittest.TestCase):
    def test_windows_class_verification(self):
        for cls, canonical in (("EDIT","Edit"), ("LISTBOX","ListBox")):
            tag = "WindowsForms10."+cls+".app.0.4dd5c5_r8_ad1"
            self.assertEqual(scroll._canonical_class(tag,canonical),canonical)
            with self.assertRaisesRegex(scroll._Stop,"UNVERIFIED_FORMS_CLASS"):
                scroll._canonical_class(tag,"Custom")
            self.assertNotIn(scroll._class_hint(tag+".extra"),scroll._USER_CLASSES)
            self.assertNotIn(scroll._class_hint(tag[:-1]),scroll._USER_CLASSES)

    def test_unsupported_wrappers(self):
        for cls in ("BUTTON","RichEdit20W","SysListView32","COMBOBOX","PasswordBox","ListBox"):
            tag = "WindowsForms10."+cls+".app.0.4dd5c5_r8_ad1"
            self.assertNotIn(scroll._class_hint(tag),scroll._USER_CLASSES)


@unittest.skipUnless(os.getenv("BCU_TEST_FORMS")=="1","Off-screen synthetic WinForms")
class FormsFixtureTests(unittest.TestCase):
    def test_bound_managed_readback(self):
        import win32api
        exe=Path(win32api.GetSystemDirectory())/"WindowsPowerShell/v1.0/powershell.exe"
        fixture=Path(__file__).with_name("_forms_fixture.ps1").read_text(encoding="ascii")
        with subprocess.Popen([str(exe),"-NoProfile","-NonInteractive","-STA","-Command",fixture],
                stdin=subprocess.PIPE,stdout=subprocess.PIPE,creationflags=subprocess.CREATE_NO_WINDOW) as app:
            key=None
            try:
                raw=app.stdout.readline()
                self.assertTrue(raw,"WinForms fixture failed to start")
                hwnd,edit,items,password,ro,selected=json.loads(raw)
                binding=desktop.bind_window(hwnd,app.pid)
                self.assertTrue(binding["ok"],binding)
                key=binding["binding"]
                with patch.dict(os.environ,BCU_WINDOW_ACTIONS="text.append,list.select,scroll.down,scroll.up"):
                    summary=server.bcu_window_support(key)
                    self.assertTrue(summary["background"],summary)
                    suggested={r["child_hwnd"]:r["actions"] for r in summary["controls"]}
                    self.assertIn("text.append",suggested.get(edit,()),summary)
                    self.assertNotIn("text.append",suggested.get(password,()))
                    self.assertNotIn("text.append",suggested.get(ro,()))
                    self.assertIn("list.select",suggested.get(items,()),summary)
                    for bad in (password,ro,selected):
                        preview=server.bcu_text_preview(key,"拒绝",bad)
                        self.assertFalse(preview["ok"],preview)
                        self.assertNotIn("plan",preview)
                    jobs=[("text.append",edit,{"text":"中文🌟"}),("list.select",items,{"index":2}),
                          ("scroll.down",items,{"lines":5}),("scroll.up",items,{"lines":2})]
                    for action,child,fields in jobs:
                        if action=="text.append":
                            preview=server.bcu_text_preview(key,fields["text"],child_hwnd=child)
                            self.assertFalse(preview.get("uses_ime"))
                        else:
                            preview=server.bcu_window_preview(key,action,dict(fields,child_hwnd=child))
                        self.assertIn("plan",preview,(action,preview,binding["window"]["class_name"]))
                        result=server.bcu_window_apply(preview["plan"])
                        self.assertTrue(result.get("verified"),result)
                        self.assertFalse(result["concurrency"]["target_foreground_events"])
                        self.assertFalse(result["concurrency"]["target_focus_events"])
            finally:
                if key: server.bcu_release(key)
                if app.poll() is None:
                    app.stdin.write(b"done\n")
                    app.stdin.flush()
                try: app.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    app.kill()
                    app.wait()
            self.assertEqual(app.returncode,0)
            self.assertEqual(json.loads(app.stdout.readline()),[1,2,3,0,0,1,1])
