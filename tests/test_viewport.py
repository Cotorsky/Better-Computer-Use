"""Only opt-in, non-input desktop fixtures can run integration tests."""

from copy import deepcopy
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from bcu import viewport as vp, viewport_rules as policy
from bcu.scroll import _Stop


ROOT = dict(hwnd=10,pid=19,birth="100",window_class="Chrome_WidgetWin_1",
            image=r"C:\Examples\OfflineReader.exe")
PARAMS = {"rule":"feed","lines":1}


def rule(**changes):
    return {**dict(rule="feed",action="viewport.scroll",executable=ROOT["image"],
                   exe_sha256="a"*64,window_class=ROOT["window_class"],client="CUIAutomation8",
                   framework="Chrome",role="Group",selector="b"*64),**changes}


def parse(*entries):
    return policy.parse_rules(json.dumps({"version":1,"rules":list(entries)}).encode())


def reply(phase,**changes):
    out = dict(ok=True,auto_focus=False,initially_active=False,foreground_changed=False,checks=4,
               activation_changed=False,keyboard_focus_changed=False,document_marker=True,
               attempted=phase=="apply",foreground_events=0,focus_events=0)
    if phase=="preview":
        out.update(before=20.5,identity="d"*64)
    elif phase=="apply":
        out.update(before=20.5,after=22.5,post_identity="e"*64)
    elif phase=="verify":
        out.update(after=22.5)
    return {**out,**changes}


class Policy(unittest.TestCase):
    def test_whitelist_disabled_and_request_bounded(self):
        self.assertEqual(parse()[0],{})
        with patch.dict(os.environ,BCU_VIEWPORT_RULES=""),patch.object(vp,"_scoped") as worker:
            self.assertEqual(vp.viewport_action(None,"viewport.scroll",PARAMS)["error"],
                             "VIEWPORT_RULE_REQUIRED")
            worker.assert_not_called()
        for lines in (1,-1):
            self.assertTrue(vp.valid_viewport("viewport.scroll",dict(PARAMS,lines=lines)))
        for lines in (-2,0,2,"1",True,1.0,None):
            self.assertFalse(vp.valid_viewport("viewport.scroll",dict(PARAMS,lines=lines)))
        for change in ({"hwnd":1},{"text":"sample"},{"role":"Group"},{"percent":1},{"rule":"*"}):
            self.assertFalse(vp.valid_viewport("viewport.scroll",{**PARAMS,**change}))
        self.assertFalse(vp.valid_viewport("viewport.click",PARAMS))

    def test_browser_and_shell_rejection(self):
        for app in ("chrome.exe","brave.exe","msedge.exe","msedgewebview2.exe","OperaGX.exe",
                    "QQBrowser.exe","firefox.exe","browser.exe","electron.exe","pwsh.exe",
                    "Google Chrome Beta","Microsoft Edge Canary","360浏览器"):
            with self.subTest(app=app):
                self.assertTrue(policy.forbidden_name(app))
                with self.assertRaises(ValueError):
                    parse(rule(executable="C:\\Apps\\"+app))
        self.assertFalse(policy.forbidden_name("OfflineReader.exe"))

    def test_exact_rules_and_roles(self):
        self.assertIn("feed",parse(rule())[0])
        for key,bad in (("action","viewport.click"),("executable","Reader.exe"),
                        ("executable",r"\\network\shared\App.exe"),("exe_sha256","*"),
                        ("window_class","Chrome_WidgetWin_*"),("role","Edit"),("framework","WPF"),
                        ("selector","a"*63),("automation_id","suggested"),("client","Legacy")):
            with self.subTest(key=key), self.assertRaises(ValueError):
                parse(rule(**{key:bad}))
        with self.assertRaises(ValueError):
            parse(rule(),rule(rule="another"))
        with self.assertRaises(ValueError):
            policy.parse_rules(b'{"version":1,"rules":[],"rules":[]}')

    def test_script_and_com_surface_do_not_expose_other_actions(self):
        script=vp._script()
        self.assertIn("client.SetAutoFocus(0)",script)
        self.assertIn("p.Step(2,direction>0 ? 4 : 1)",script)
        self.assertIn("p.Height()==bound.height",script)
        self.assertIn("client.Same(bound.node,fresh.node)!=0",script)
        for disallowed in ("ValuePattern", "Select()", ".Invoke(", "SetValue(", "SetScrollPercent(",
                           ".Name()", "SendInput", "SetForegroundWindow", "Clipboard",
                           "app.asar", "DocumentRange", "DebuggingPort"):
            self.assertNotIn(disallowed,script)

    def test_redacted_inventory_fails_on_collision(self):
        node=dict(role="Group",framework="Chrome",selector="a"*64,anchor="structure",eligible=True,
                  unique=True,percent=20.5,view_percent=30.0,label="private",url="private",body="private")
        report=dict(providers=1,skipped=0,truncated=False,nodes=[node])
        visible=vp._inventory(report,"Chrome",160)
        self.assertNotIn("private",str(visible))
        self.assertTrue(visible["nodes"][0]["can_up"])
        with self.assertRaises(_Stop):
            vp._inventory(dict(report,nodes=[node,node],providers=2),"Chrome",160)
        for changes in ({"percent":float("nan")},{"percent":-1},{"percent":101},
                        {"unique":False},{"anchor":"none"},{"view_percent":100}):
            with self.assertRaises(_Stop):
                vp._inventory(dict(report,nodes=[{**node,**changes}]),"Chrome",160)


class State(unittest.TestCase):
    def setUp(self):
        self.rules=patch.object(policy,"load_rules",return_value=parse(rule()))
        self.host=patch.object(policy,"host",return_value=("Chrome","a"*64))
        self.loaded=self.rules.start()
        self.executable=self.host.start()
        self.addCleanup(self.host.stop)
        self.addCleanup(self.rules.stop)
        self.calls=[]
        self.changes={}

    def run_worker(self,req):
        self.calls.append(deepcopy(req))
        return reply(req["phase"],**self.changes.get(req["phase"],{}))

    def perform(self,guard=None):
        return vp._perform(ROOT,PARAMS,guard,160,self.run_worker)

    def test_exact_command_and_independent_verification(self):
        guard=self.perform()["guard"]
        result=self.perform(guard)
        self.assertTrue(result["verified"] and result["independent_readback"])
        self.assertEqual((result["before"],result["after"]),(20.5,22.5))
        self.assertEqual([r["phase"] for r in self.calls],["preview","apply","verify"])
        self.assertEqual(self.calls[-1]["identity"],"e"*64)
        self.assertNotIn("identity",str(result))
        self.assertNotIn("OfflineReader",str(result))

    def test_host_fingerprint_and_policy_revocation(self):
        token=self.perform()["guard"]
        self.executable.return_value=("Chrome","f"*64)
        with self.assertRaisesRegex(_Stop,"EXECUTABLE_CHANGED"):
            self.perform(token)
        self.executable.return_value=("Chrome","a"*64)
        for target,params in ((dict(ROOT,pid=42),PARAMS),(dict(ROOT,birth="other"),PARAMS),
                              (ROOT,dict(PARAMS,lines=-1))):
            with self.assertRaisesRegex(_Stop,"PREVIEW_STALE"):
                vp._perform(target,params,token,160,self.run_worker)
        self.loaded.return_value=parse(rule(selector="c"*64))
        with self.assertRaisesRegex(_Stop,"PREVIEW_STALE"):
            self.perform(token)
        self.loaded.return_value=({}, "")
        with self.assertRaisesRegex(_Stop,"VIEWPORT_RULE_REQUIRED"):
            self.perform(token)
        self.assertEqual(len(self.calls),1)

    def test_no_retry_on_direction_identity_or_focus_failure(self):
        guard=self.perform()["guard"]
        for phase,field,value in (
            ("apply","after",20.5),("apply","after",10),("apply","auto_focus",True),
            ("apply","activation_changed",True),("apply","focus_events",1),
            ("apply","foreground_events",1),("apply","initially_active",True),
            ("apply","keyboard_focus_changed",True),("apply","foreground_changed",True),
            ("apply","post_identity","bad"),("verify","after",24),("verify","attempted",True),
            ("verify","document_marker",False),
        ):
            self.calls.clear()
            self.changes={phase:{field:value}}
            with self.subTest(field=field), self.assertRaises(_Stop):
                self.perform(guard)
            self.assertEqual(len([r for r in self.calls if r["phase"]=="apply"]),1)

    def test_document_itself_is_never_the_fallback_target(self):
        self.loaded.return_value=parse(rule(role="Document"))
        with self.assertRaisesRegex(_Stop,"FOCUSED_ELEMENT"):
            self.perform()
        self.assertEqual([r["phase"] for r in self.calls],["preview"])


@unittest.skipUnless(os.name=="nt" and os.getenv("BCU_TEST_VIEWPORT")=="1",
                     "Private UIA test desktops only")
class Live(unittest.TestCase):
    def test_two_platforms_and_anonymous_region(self):
        from bcu.viewport_lab import verify
        for kind,mode in (("wpf","normal"),("electron","normal"),("electron","anonymous")):
            with self.subTest(kind=kind,mode=mode):
                result=verify(kind,mode)
                self.assertTrue(result["ok"],result)
                self.assertGreater(result["positions"][1],result["positions"][0])
                self.assertEqual(result["positions"][2],result["positions"][0])
                self.assertEqual([p["attempted"] for p in result["phases"]],
                                 [False,False,True,False,False,True,False])
                self.assertTrue(all(p["focus_events"]==p["foreground_events"]==0
                                    and not p["auto_focus"] for p in result["phases"]))
                if mode=="anonymous":
                    self.assertEqual(result["anchor"],"structure")

    def test_ambiguous_and_sensitive_windows_are_not_actionable(self):
        from bcu.viewport_lab import verify
        for kind,mode,reason in (("wpf","password","SENSITIVE_WINDOW"),
                                 ("wpf","duplicate","READ_ONLY_NEGATIVE_CASE"),
                                 ("electron","multi","FOCUSED_ELEMENT")):
            with self.subTest(mode=mode):
                result=verify(kind,mode)
                self.assertEqual(result.get("error"),reason,result)
                self.assertTrue(all(p["attempted"] is False for p in result["phases"]))
                if mode=="duplicate":
                    self.assertEqual(len(result["nodes"]),2)
                    self.assertTrue(all(n["reason"]=="AMBIGUOUS_VIEWPORT" and not n["eligible"]
                                        for n in result["nodes"]))
