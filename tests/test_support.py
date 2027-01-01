"""Triage is structural evidence, never an application permission."""
import os
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from bcu import desktop, live, scroll, server, support, strategy


class WindowTriage(TestCase):
    def setUp(self):
        self.window=desktop._Window(101,22,8,"stamp","sample","sample.exe")
        for p in (patch.object(live,"_background",return_value=True),
                  patch.object(desktop,"_with_binding",side_effect=lambda key,fn:fn(self.window)),
                  patch.object(server,"_rule_counts",return_value=dict(qt=0,wpf=0,widget=0,electron=0,control=0))):
            p.start()
            self.addCleanup(p.stop)

    def app(self, exe, cls="Example"):
        self.window=desktop._Window(101,22,8,"stamp",cls,exe)

    def test_connector_precedence_and_no_direct_writes(self):
        with patch.object(desktop,"_children") as children:
            for exe,kind in (("msedge.exe","browser"),("Chrome.exe","browser"),("AfterFX.exe","after_effects"),
                             ("Photoshop.exe","photoshop"),("Code.exe","vscode"),("blender.exe","blender")):
                self.app(exe)
                s=server.bcu_window_support("sample")
                self.assertEqual(s["app"],kind)
                self.assertEqual(s["next"],"bcu_route")
                self.assertFalse(s["foreground_fallback"])
                self.assertFalse(s["verified_actions"])
                self.assertNotIn("plan",s)
                r=live._dispatch_locked(self.window,"text.append",{"child_hwnd":303,"text":"x"})
                self.assertEqual(r["error"],"USE_APP_SPECIFIC_ROUTE")
            children.assert_not_called()

    def test_unidentified_browser_never_triggers_generic_edit(self):
        self.app("test.exe","Chrome_WidgetWin_1")
        s=server.bcu_window_support("sample")
        self.assertEqual(s["reason"],"NO_GENERIC_CHROMIUM_WRITE")
        self.assertTrue(s["requires_matching_rule"])
        self.assertEqual(live._dispatch_locked(self.window,"scroll.up",{})["error"],"USE_APP_SPECIFIC_ROUTE")

    def test_matching_framework_is_not_authority(self):
        with patch.dict(os.environ,BCU_WPF_RULES="empty",BCU_QT_RULES="empty",BCU_ELECTRON_RULES="empty"):
            for exe,cls,kind in (("unlisted.exe","Qt6QWindowIcon","qt"),
                      ("unlisted.exe","HwndWrapper[app.exe;;00000000-0000-0000-0000-000000000000]","wpf"),
                      ("electron.exe","Chrome_WidgetWin_1","electron")):
                self.app(exe,cls)
                s=server.bcu_window_support("sample")
                self.assertEqual(s["app"],kind)
                self.assertTrue(s["requires_matching_rule"])
                self.assertEqual(s["rules_declared"],0)
                route=strategy.recommend("all","append","sample")
                self.assertEqual(route["preview"],"bcu_text_preview")
                self.assertEqual(route["action"],kind+".append")
                self.assertNotIn("plan",route)
                with patch.object(server.window_plans,"preview",return_value={"ok":False}) as preview:
                    out=server.bcu_text_preview("sample","中文",**{kind+"_rule":"sample"})
                    preview.assert_called_once_with("sample",kind+".append",{"rule":"sample","text":"中文"})
                    self.assertFalse(out["uses_ime"] or out["simulated_keystrokes"] or out["clipboard"])

    def test_uninstalled_and_sensitive(self):
        with patch.dict(os.environ,BCU_EDITOR_EXE=""):
            self.app("notepad++.exe")
            self.assertEqual(server.bcu_window_support("sample")["reason"],"EDITOR_NOT_CONFIGURED")
        self.app("CredentialUIBroker.exe")
        self.assertEqual(server.bcu_window_support("sample")["error"],"SENSITIVE_TARGET")
        self.assertFalse(server.bcu_window_support("sample",201)["ok"])

    def test_no_contents_or_actions_during_triage(self):
        with patch.object(desktop,"_children",return_value=dict(ok=True,truncated=False,controls=[
              dict(hwnd=400,class_name="Edit",text="hidden",name="hidden",visible=True,enabled=True,width=40,height=40)])), \
              patch.object(scroll,"_Desktop"), patch.object(support,"_candidate",return_value=["text.append"]), \
              patch.object(server.window_plans,"preview") as preview, patch.object(desktop,"snapshot") as shot:
            s=server.bcu_window_support("sample")
            self.assertNotIn("hidden",str(s))
            self.assertTrue(s["candidate_only"] and s["read_only"])
            self.assertEqual(s["controls"][0]["actions"],["text.append"])
            preview.assert_not_called()
            shot.assert_not_called()

    def test_verified_real_class_required_for_wrapped_control(self):
        raw="WindowsForms10.EDIT.app.0.4dd5c5_r8_ad1"
        row=dict(hwnd=302,class_name=raw,visible=True,enabled=True,width=90,height=40)
        d=SimpleNamespace(_class=lambda c,buf,n:setattr(buf,"value",raw) or 1,
             _real=lambda c,buf,n:setattr(buf,"value","Custom") or 1,
             _child=lambda p,c:True,_ancestor=lambda c,a:101,owner=lambda c:(8,22),
             _style=lambda c,idx:0x40000004)
        self.assertEqual(support._candidate(d,self.window,row),[])
        d._real=lambda c,buf,n:setattr(buf,"value","Edit") or 1
        self.assertIn("text.append",support._candidate(d,self.window,row))
        d._style=lambda c,idx:0x40000024
        self.assertEqual(support._candidate(d,self.window,row),[])
