"""Anonymous, read-only window and panel checks. Only synthetic fixtures can opt in to GUI tests."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch,Mock

from bcu import panels, desktop, viewport as vp, viewport_rules as policy


def window(exe="QQ.exe",cls="Chrome_WidgetWin_1"):
    return desktop._Window(201,802,15,"start",cls,exe)


def node(role="Window",parent=-1,**flags):
    row=dict(parent=parent,role=role,framework="Chrome",visible=True,
             **{k:False for k in panels._PATTERNS})
    row.update(flags)
    return row


def tree(*rows,**flags):
    report=dict(ok=True,rows=list(rows),foreign=0,inaccessible=0,truncated=False)
    report.update(flags)
    return report


ROOT=dict(hwnd=201,pid=802,birth="111",window_class="Chrome_WidgetWin_1",image=r"C:\Demo\QQ.exe")
RULE=dict(rule="notes",action="viewport.scroll",client="CUIAutomation8",executable=ROOT["image"],
          exe_sha256="a"*64,window_class=ROOT["window_class"],framework="Chrome",role="Group",selector="b"*64)
VIEW=dict(ok=True,auto_focus=False,write_attempted=False,exe_sha256="a"*64,window_class=ROOT["window_class"],
          skipped=0,truncated=False,nodes=[dict(role="Group",framework="Chrome",selector="b"*64,
                                              unique=True,eligible=True,percent=10,view_percent=18)])


class MockDesktop:
    def __init__(self):
        self.foreground_changes=0
        self.concurrency={}
        self.root=Mock(return_value=ROOT)

    @contextmanager
    def watch(self,pid,hwnd):
        yield lambda:None


class Maps(unittest.TestCase):
    def setUp(self):
        self.w=window()
        self.d=MockDesktop()
        self.read=Mock(return_value=tree(node(),node("Document",0),node("Group",1,scroll=True),
                                         node("Edit",2,edit=True),node("Button",1,invoke=True)))
        self.inspect=Mock(return_value=VIEW)
        self.slot=Mock(return_value="background")
        def apply(key,fn):
            if key!="bound": return {"ok":False,"error":"BINDING_UNKNOWN_OR_EXPIRED"}
            return fn(self.w)
        for p in (patch.object(desktop,"_with_binding",side_effect=apply),patch.object(panels,"_read",self.read),
                  patch.object(panels,"_slot",self.slot),patch.object(panels,"NativeControls",return_value=self.d),
                  patch.object(vp,"inspect_viewport",self.inspect),patch.dict(os.environ,BCU_VIEWPORT_RULES="",
                     BCU_WINDOW_ACTIONS=""),patch.object(vp,"viewport_action")):
            result=p.start()
            self.addCleanup(p.stop)
        self.addCleanup(result.assert_not_called)

    def run_map(self):
        return panels.inspect_panels("bound")

    def test_region_and_nearest_parent_counts(self):
        out=self.run_map()
        self.assertTrue(out["inspected"] and out["candidate_only"] and out["read_only"])
        self.assertEqual(out["visible_patterns"],dict(edit=1,scroll=1,invoke=1))
        self.assertEqual(out["panels"],[dict(kind="document",patterns={"invoke":1}),
                                        dict(kind="scroll_area",patterns={"scroll":1,"edit":1})])
        self.assertEqual(out["viewport"]["eligible"],1)
        self.assertEqual(out["viewport"]["reason"],"VIEWPORT_RULE_REQUIRED")
        self.assertFalse(out["grants_permissions"] or out["write_attempted"])
        self.assertNotIn("plan",out)
        self.inspect.assert_called_once_with(201,802,160)
        for private in ("window_class","exe_sha256","selector","percent","C:","QQ.exe","rule\":","notes","pid","hwnd"):
            self.assertNotIn(private,json.dumps(out))

    def test_non_background_never_touches_uia(self):
        for state in ("foreground","same_app_foreground","minimized","helper","cloaked","disabled","owned_popup",
                      "small_surface","hidden","display_unknown","no_foreground","unknown_owner"):
            with self.subTest(state=state):
                self.slot.return_value=state
                report=self.run_map()
                self.assertEqual(report["window_state"],state)
                self.assertFalse(report["inspected"])
                self.assertNotIn("panels",report)
        self.read.assert_not_called()
        self.inspect.assert_not_called()
        self.d.root.assert_not_called()

    def test_browser_unknown_and_host_are_not_panel_targets(self):
        for exe in ("ChatGPT.exe","Codex.exe","msedge.exe","chrome.exe","Eagle.exe","afterfx.exe","Reader.exe",
                    "QQBrowser.exe","ps.exe","WINWORD.exe","custom-qq.exe"):
            self.w=window(exe)
            self.assertEqual(self.run_map()["error"],"USE_APP_SPECIFIC_ROUTE")
        self.w=window("QQ.exe","#32770")
        self.assertEqual(self.run_map()["error"],"SENSITIVE_WINDOW")
        self.slot.assert_not_called()
        self.read.assert_not_called()

    def test_custom_cef_hosts_do_not_inherit_chromium_scroll(self):
        for image,cls in (("BaiduNetdisk.exe","DuiHostWnd"),("cloudmusic.exe","CustomCefFrame"),
                          ("MiPcContinuity.exe","MiPcContinuity")):
            self.w=window(image,cls)
            report=self.run_map()
            self.assertEqual(report["viewport"],dict(checked=False,reason="UNSUPPORTED_VIEWPORT_ROOT"))
        self.inspect.assert_not_called()

    def test_opaque_provider_keeps_no_contents_or_hints(self):
        self.w=window("BaiduNetdisk.exe","DuiHostWnd")
        self.read.return_value=tree(node(),node("private-widget",0,name="secret",text="secret",title="secret",
                                               framework="private-widget",edit=True),
                                    node("Edit",0,visible=False,edit=True))
        report=self.run_map()
        self.assertNotIn("private",str(report))
        self.assertNotIn("secret",str(report))
        self.assertEqual(report["visible_patterns"],{})
        self.assertEqual(report["viewport"]["reason"],"NO_SCROLL_HINT")
        self.inspect.assert_not_called()

    def test_chromium_scroll_provider_checked_before_role_traversal(self):
        order=Mock()
        order.attach_mock(self.inspect,"inspect")
        order.attach_mock(self.read,"read")
        self.read.return_value=tree(node(),node("Pane",0))
        report=self.run_map()
        self.assertEqual([name for name,_,_ in order.mock_calls],["inspect","read"])
        self.assertEqual(report["viewport"],dict(checked=True,reason="INCONSISTENT_PANEL_MAP"))

    def test_rule_and_identity_exact_match_required(self):
        for delta,wanted in (({},1),({"exe_sha256":"c"*64},0),({"executable":r"C:\Else\QQ.exe"},0),
                             ({"selector":"c"*64},0),({"role":"Pane"},0)):
            with patch.object(policy,"load_rules",return_value=({"notes":dict(RULE,**delta)},"stamp")):
                report=self.run_map()
                self.assertEqual(report["viewport"]["matching_rules"],wanted)
                if wanted:
                    self.assertEqual(report["viewport"]["reason"],"VIEWPORT_ACTION_DISABLED")
                    with patch.dict(os.environ,BCU_WINDOW_ACTIONS="viewport.scroll"):
                        enabled=self.run_map()
                        self.assertEqual(enabled["viewport"]["reason"],"PREVIEW_REQUIRED")
                        self.assertFalse(enabled["grants_permissions"])
                        self.assertNotIn("plan",enabled)

    def test_foreground_changed_drops_partial_results(self):
        self.slot.side_effect=["background","background","foreground"]
        result=self.run_map()
        self.assertEqual(result["error"],"WINDOW_STATE_CHANGED")
        self.assertNotIn("panels",result)
        self.read.assert_not_called()

    def test_late_focus_change_discards_results(self):
        def observe(*_):
            self.d.concurrency["external_foreground_switches"]=1
            return VIEW
        self.inspect.side_effect=observe
        report=self.run_map()
        self.assertEqual(report["error"],"FOREGROUND_CHANGED")
        self.assertNotIn("panels",report)

    def test_unknown_sensitive_or_ambiguous_views(self):
        for reason in ("SENSITIVE_WINDOW","FOCUSED_ELEMENT"):
            self.inspect.return_value=dict(ok=False,error=reason)
            report=self.run_map()
            self.assertEqual(report["error"],reason)
            self.assertNotIn("panels",report)
        self.inspect.return_value=dict(VIEW,nodes=[dict(eligible=False,unique=False,reason="AMBIGUOUS_VIEWPORT")])
        self.assertEqual(self.run_map()["viewport"]["blocked"],{"AMBIGUOUS_VIEWPORT":1})
        self.inspect.return_value=dict(VIEW,truncated=True)
        self.assertEqual(self.run_map()["viewport"]["reason"],"INCOMPLETE_OR_UNSAFE_VIEWPORT_MAP")

    def test_invalid_limit_stale_binding_and_tree_guard(self):
        self.assertFalse(panels.inspect_panels("expired")["ok"])
        for limit in (0,True,-1,161,None,"1"):
            self.assertFalse(panels.inspect_panels("bound",limit)["ok"])
        self.read.assert_not_called()
        malformed_trees=(tree(node(parent=0)),tree(node(),node("Edit",1)),tree(node(invoke=None)),
                         tree(node(),foreign="1"))
        for malformed in malformed_trees:
            self.read.return_value=malformed
            self.assertEqual(self.run_map()["error"],"PANEL_TREE_INVALID")
        self.assertEqual(self.inspect.call_count,len(malformed_trees))

    def test_malformed_metadata_or_provider_error_does_not_escape(self):
        self.inspect.return_value=dict(VIEW,skipped="private-message")
        r=self.run_map()
        self.assertNotIn("private-message",str(r))
        self.assertEqual(r["viewport"]["reason"],"INCOMPLETE_OR_UNSAFE_VIEWPORT_MAP")
        self.inspect.return_value={"ok":False,"error":"private-message"}
        self.read.return_value=tree(node(),node("List",0,scroll=True),foreign=1,truncated=True)
        r=self.run_map()
        self.assertNotIn("private-message",str(r))
        self.assertTrue(r["partial"])
        self.assertEqual(r["viewport"]["reason"],"VIEWPORT_UNAVAILABLE")

    def test_named_product_eligibility_is_exact(self):
        for app in ("QQ.exe","cloudmusic.exe","BaiduNetdisk.exe","Weixin.exe","WeChat.exe"):
            self.assertTrue(panels.supports_image(app))
        for name in ("qq","QQBrowser.exe","ChatGPT.exe","Codex.exe","chrome.exe","网易云音乐",None):
            self.assertFalse(panels.supports_image(name))

    def test_worker_is_passive(self):
        source=Path(panels.__file__).with_suffix(".ps1").read_text("ascii")
        for name in ("Current.Name","Current.AutomationId","Clipboard","SetFocus(",".SetValue(",".Invoke(",
                     "AppActivate","SetForegroundWindow","SendKeys","DocumentRange","GetText(",".Scroll("):
            self.assertNotIn(name,source)
        self.assertIn("IsPassword",source)
        self.assertIn("ProcessId",source)


class Classify(unittest.TestCase):
    def test_classification_precedes_tree_walk(self):
        g=Mock()
        g.IsWindowVisible.return_value=True
        g.IsWindowEnabled.return_value=True
        g.GetForegroundWindow.return_value=999
        g.GetAncestor.side_effect=lambda h,_:h
        g.GetWindow.return_value=0
        g.GetWindowLong.return_value=0
        g.IsIconic.return_value=True
        p=Mock()
        p.GetWindowThreadProcessId.return_value=(12,990)
        with patch.dict(sys.modules,win32gui=g,win32process=p),patch.object(panels,"_display_state",return_value="background") as dwm:
            self.assertEqual(panels._slot(window()),"minimized")
            g.GetWindowRect.assert_not_called()
            self.assertEqual(panels._slot(window(cls="Tao Thread Event Target")),"helper")
            g.IsIconic.return_value=False
            g.GetWindowRect.return_value=(0,0,8,8)
            self.assertEqual(panels._slot(window()),"small_surface")
            g.GetWindowRect.return_value=(10,10,600,450)
            g.GetWindowLong.return_value=0x80
            self.assertEqual(panels._slot(window()),"helper")
            g.GetWindowLong.return_value=0
            g.GetWindow.return_value=222
            self.assertEqual(panels._slot(window()),"owned_popup")
            g.GetWindow.return_value=0
            p.GetWindowThreadProcessId.return_value=(12,802)
            self.assertEqual(panels._slot(window()),"same_app_foreground")
            g.GetForegroundWindow.return_value=201
            self.assertEqual(panels._slot(window()),"foreground")
            dwm.assert_not_called()
            p.GetWindowThreadProcessId.return_value=(12,990)
            g.GetForegroundWindow.return_value=999
            self.assertEqual(panels._slot(window()),"background")
            dwm.assert_called_once_with(201)


@unittest.skipUnless(os.name=="nt" and os.getenv("BCU_TEST_PANELS")=="1","Test-only private desktops")
class PrivateSamples(unittest.TestCase):
    def test_standard_transport_only_on_own_offscreen_controls(self):
        # Exercise the actual production stdin/stdout framing with a private
        # sample. Normal discovery classifies this nonactivating tool window
        # as a helper, so only the test calls the low-level reader directly.
        from bcu import scroll
        import win32gui
        for mode in ("fixture","text-fixture"):
            with self.subTest(mode=mode),scroll._fixture(mode) as sample:
                w=desktop._identity(sample["hwnd"])
                self.assertEqual(w.pid,sample["pid"])
                self.assertEqual(panels._slot(w),"helper")
                # A password beyond the first node must block even a one-node report.
                report=panels._read(w,1 if mode=="text-fixture" else 160)
                self.assertNotEqual(win32gui.GetForegroundWindow(),w.hwnd)
                if mode=="text-fixture":
                    self.assertEqual(report,{"ok":False,"error":"SENSITIVE_WINDOW"})
                else:
                    self.assertTrue(report["ok"])
                    self.assertNotIn("entry",str(report))
                    self.assertTrue(panels._summarize(report,160)["frameworks"] or
                                    all(not row["visible"] for row in report["rows"]))

    def read(self,root,invoke):
        # The disposable worker lives on the non-input desktop. Its transport
        # accepts a fixed fixture only and is absent from production code.
        guard=vp._script().split("\nAdd-Type -TypeDefinition @'\n// The UIAutomationCore COM ABI.",1)[0]
        self.assertNotIn("interface VerticalScroll",guard)
        script=Path(panels.__file__).with_suffix(".ps1").read_text("ascii")
        transport="""
$r=[IO.File]::ReadAllText($env:VIEWPORT_LAB_REQUEST)|ConvertFrom-Json
try {
    [ViewportGuard]::Start([IntPtr][long]$r.hwnd,[uint32]$r.pid,$env:VIEWPORT_LAB_DESKTOP,[IntPtr]::Zero)
    if (-not [ViewportGuard]::Check()) { throw 'initial' }
    $result=Get-PanelMap $r.hwnd $r.pid $r.limit
    if (-not [ViewportGuard]::Check()) { throw 'final' }
    $result.checks=[ViewportGuard]::Checks
    $result.attempted=$false
    $result.focus_events=[ViewportGuard]::FocusEvents
    $result.foreground_events=[ViewportGuard]::ForegroundEvents
    [IO.File]::WriteAllText($env:VIEWPORT_LAB_RESULT,($result|ConvertTo-Json -Depth 7 -Compress),[Text.UTF8Encoding]::new($false))
} finally { [ViewportGuard]::Stop() }
"""
        with patch.object(vp,"_script",return_value=guard+"\n"+script+"\n"+transport):
            return invoke(dict(hwnd=root["hwnd"],pid=root["pid"],limit=160,phase="inspect"))

    def test_private_electron_and_wpf_maps(self):
        from bcu.viewport_lab import sample
        for kind in ("electron","wpf"):
            with self.subTest(kind=kind),sample(kind) as (root,invoke,_,stats,phases):
                inventory=vp._perform(root,None,None,160,invoke)
                tree_data=self.read(root,invoke)
                self.assertTrue(tree_data["ok"],tree_data)
                info=panels._summarize(tree_data,160)
                self.assertTrue(info["panels"],info)
                self.assertGreater(info["visible_patterns"].get("scroll",0),0,info)
                result=panels._scroll_report(root,inventory)
                self.assertGreater(result["eligible"],0,result)
                self.assertNotIn("Reading pane",str(info))
                self.assertGreater(stats["input_desktop_checks"],0)
                self.assertTrue(all(not row["attempted"] and not row["foreground_events"]
                                    and not row["focus_events"] for row in phases),phases)

    def test_private_password_window_is_refused(self):
        from bcu.viewport_lab import sample
        with sample("wpf","password") as (root,invoke,_,stats,phases):
            data=self.read(root,invoke)
            self.assertFalse(data["ok"])
            self.assertEqual(data["error"],"SENSITIVE_WINDOW")
            self.assertFalse(phases[0]["attempted"])
            self.assertNotIn("rows",data)
