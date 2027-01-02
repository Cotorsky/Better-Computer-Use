"""Portable tests of the Codex route, identity proof and single-use commit protocol."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch, Mock

from bcu import codex_input as adapter, codex_context as context, desktop, live, server
from bcu.scroll import _Stop

ID="11111111-1111-1111-1111-111111111111"
TITLE="An example chat"
TEXT="示例🌟"
ROOT=dict(hwnd=100,pid=10,birth="synthetic",image="test.exe")
W=desktop._Window(100,10,3,"birth","Chrome_WidgetWin_1","Codex.exe")


def submit(text=TEXT,mode="auto"):
    return adapter.parameters(ID,TITLE,mode,text,explicit_send=True)


def report(req):
    phase=req["phase"]
    posting=req["operation"]=="submit"
    before=4 if posting else 0
    after=0 if posting else 4
    if phase=="verify":before=after=0
    return dict(ok=True,auto_focus=False,stage="verified",foreground=req["lane"]=="foreground",
                before=before,after=after,requested=after,attempted=phase=="apply",focused=False,
                selection="not_exposed",selection_after="not_exposed",
                busy=phase=="verify",can_submit=posting,checks=3,changed_focus=False,focus_events=0,
                foreground_events=0,identity="1"*64,verified=True,submitted=posting,busy_after=posting,
                post_identity="2"*64)


class Arguments(unittest.TestCase):
    def test_draft_verbs_cannot_authorize_submit(self):
        for action in adapter.DRAFTS:
            self.assertFalse(adapter.valid(action,submit()))
        for label in ("send","submit","codex.submit","append_and_submit",""):
            self.assertEqual(server.bcu_codex_draft_preview("b",ID,TITLE,label,TEXT)["error"],
                             "INVALID_DRAFT_OPERATION")
        for flag in (False,0,1,"true",None):
            self.assertEqual(server.bcu_codex_submit_preview("b",ID,TITLE,TEXT,flag)["error"],
                             "EXPLICIT_SEND_REQUIRED")
        self.assertEqual(server.bcu_window_preview("b","codex.submit",submit())["error"],
                         "USE_DEDICATED_CODEX_PREVIEW")

    def test_exact_operations(self):
        for operation,text,find in (("fill",TEXT,""),("append",TEXT,""),
                                    ("edit","新词","旧词"),("delete","","删减")):
            for mode in ("foreground","auto","background"):
                args=adapter.parameters(ID,TITLE,mode,text,find)
                self.assertTrue(live._validate("codex."+operation,args))
                self.assertFalse(live._validate("codex.submit",args))
        self.assertTrue(live._validate("codex.submit",submit()))
        for key,value in (("thread_id","current"),("title","Codex"),("title","新对话"),("title",""),
                          ("title","name\nmore"),("title"," "+TITLE),("mode","activate"),
                          ("text",""),("text"," "),("text","\u202e"),("text","\ufffc"),
                          ("text","x\x00y"),("text","\ud800"),("text","🌟"*4097),
                          ("find","term"),("explicit_send",1),("send_keys",True)):
            self.assertFalse(live._validate("codex.submit",{**submit(),key:value}),key)

    def test_require_unique_non_archived_identity(self):
        row={"name":TITLE,"id":ID}
        current={"data":[row]}
        none={"data":[]}
        context.require_unique(current,ID,TITLE,none)
        for a,b in ((none,none),(current,current),({"data":[row,row]},none),
                    (dict(current,nextCursor="more"),none),(current,dict(none,nextCursor="more")),
                    (current,{"data":[{"id":ID}]}),({"data":[dict(row,id="another")]},none),
                    ({"data":[dict(row,name=TITLE.lower())]},none),({"data":[row]*13},none)):
            with self.assertRaises(_Stop):context.require_unique(a,ID,TITLE,b)

    def test_dedicated_routes_only(self):
        for goal in ("fill","append","delete","edit","draft","submit","send"):
            self.assertEqual(server.bcu_route("codex",goal)["inspect"],"bcu_codex_status")
            with patch.object(desktop,"_with_binding",side_effect=lambda key,fn:fn(W)):
                r=server.bcu_route("codex",goal,"bind")
            self.assertEqual(r["next"],"bcu_codex_status")
            self.assertEqual(r.get("explicit_send_required",False),goal in ("submit","send"))
        self.assertFalse(server.bcu_route("codex")["generic_writes"])
        with patch.object(live,"_background",return_value=True):
            for action in ("control.invoke","text.append","chromium.append","widget.invoke","viewport.scroll"):
                self.assertEqual(live._dispatch_locked(W,action,{})["error"],"HOST_WINDOW_READ_ONLY")
        self.assertEqual(server.bcu_route("Spotify","media")["player_preview"],"bcu_media_preview")

    def test_no_keyboard_clipboard_post_turn_or_selection_apis(self):
        folder=Path(adapter.__file__).resolve().parent
        src=adapter._script()+"".join((folder/name).read_text("utf-8")
                        for name in ("codex_context.py","codex_editor.cs","codex_guard.cs"))
        for token in ("SendInput(","keybd_event(","SetForegroundWindow(","AttachThreadInput(",
                      "SendKeys","SetClipboard","SetFocus(","turn/start","turn/steer",
                      "thread/start","thread/resume","thread/read","Invoke-Expression","SwitchDesktop("):
            self.assertNotIn(token,src)
        self.assertEqual(src.count("click.Invoke();"),1)
        self.assertEqual(src.count("value.Set(proposed);"),1)


class Transaction(unittest.TestCase):
    def run_tx(self,guard=None,lane="background",fg=23,params=None,worker=report,root=None):
        return adapter._transaction(root or ROOT,"codex.submit",params or submit(),lane,fg,guard,worker,1000)

    def test_guards_pin_params_foreground_thread_and_process(self):
        guard=self.run_tx()["guard"]
        invoker=Mock()
        for kwargs in (dict(lane="foreground"),dict(fg=24),dict(root=dict(ROOT,birth="new")),
                       dict(params=submit("更改🌟")),dict(params=dict(submit(),title="Another"))):
            with self.assertRaisesRegex(_Stop,"COMPOSER_PREVIEW_STALE"):
                self.run_tx(guard,worker=invoker,**kwargs)
        invoker.assert_not_called()

    def test_submit_is_one_invocation_and_one_independent_read(self):
        for lane,fg in (("foreground",100),("background",200)):
            calls=[]
            def worker(req):
                calls.append(req)
                return report(req)
            p=self.run_tx(lane=lane,fg=fg,worker=worker)
            self.assertTrue(p["will_submit"])
            r=self.run_tx(p["guard"],lane=lane,fg=fg,worker=worker)
            self.assertEqual([q["phase"] for q in calls],["preview","apply","verify"])
            self.assertEqual(calls[1]["expected"],"1"*64)
            self.assertEqual(calls[2]["expected"],"2"*64)
            self.assertEqual(calls[2]["operation"],"status")
            self.assertNotIn("text",calls[2])
            self.assertTrue(r["submitted"] and r["independent_readback"])
            self.assertFalse(r["delivery_verified"] or r["retry"])
            self.assertNotIn(TEXT,str(r))

    def test_bad_reports_never_get_a_guard(self):
        for item in ({"busy":True},{"focused":True},{"can_submit":False},{"before":3},
                     {"requested":1},{"attempted":True},{"auto_focus":True},{"focus_events":1},
                     {"identity":"invalid"},{"foreground_events":1},{"changed_focus":True},
                     {"foreground":True},{"checks":1},{"busy":1},{"requested":False},
                     {"selection":"unverified"},{"selection":"range"},{"selection":"unknown"}):
            with self.subTest(item=item),self.assertRaises(_Stop):
                self.run_tx(worker=lambda req:dict(report(req),**item))
        with self.assertRaisesRegex(_Stop,"^COMPOSER_REFUSED$"):
            self.run_tx(worker=lambda req:dict(ok=False,error="unexpected private content"))

    def test_no_false_success_on_independent_mismatch(self):
        guard=self.run_tx()["guard"]
        for item in ({"after":1},{"verified":False},{"attempted":True},{"foreground_events":1}):
            with self.assertRaises(_Stop):
                self.run_tx(guard,worker=lambda req:dict(report(req),**item) if req["phase"]=="verify" else report(req))

    def test_pending_draft_readback_cannot_recover_a_send(self):
        guard=self.run_tx()["guard"]
        calls=[]
        def worker(req):
            calls.append(req["phase"])
            return dict(report(req),pending_readback=True,verified=False,after=4,stage="readback_required")
        with self.assertRaisesRegex(_Stop,"COMPOSER_VERIFY_FAILED"):
            self.run_tx(guard,worker=worker)
        self.assertEqual(calls,["apply"])

    def test_anomalous_post_write_selection_preserves_readback_only(self):
        # The editor can return a correct literal and an inverted range
        # together. Verify the readback, never infer a new write permission.
        params=adapter.parameters(ID,TITLE,"auto",text=TEXT)
        def fixed(req):
            r=report(req)
            if req["phase"]=="apply":
                r.update(selection_after="unverified")
            if req["phase"]=="verify":
                r.update(selection="unverified",before=4,after=4,busy=False)
            return r
        def draft(guard=None):
            return adapter._transaction(ROOT,"codex.fill",params,"foreground",100,guard,fixed,1000)
        result=draft(draft()["guard"])
        self.assertTrue(result["independent_readback"])
        self.assertTrue(result["selection_blocks_next_write"])
        self.assertFalse(result["submitted"])
        for state in ("range","unverified"):
            def protected(req):
                return dict(report(req),selection=state,matches_expected=True,before=4,requested=4)
            status=adapter._transaction(ROOT,"codex.status",params,"foreground",100,None,protected)
            self.assertTrue(status["matches_expected"] and status["selection_blocks_write"])
            self.assertFalse(status["can_submit"])
            with self.assertRaises(_Stop):
                adapter._transaction(ROOT,"codex.edit",params,"foreground",100,None,protected)

    def test_timeout_after_attempt_never_retries(self):
        gui=Mock()
        gui.GetForegroundWindow.return_value=200
        with (patch.dict(sys.modules,win32gui=gui),patch.object(adapter.os,"name","nt"),
              patch.object(context,"packaged_host",return_value=(ROOT,"cli")),
              patch.object(context,"check_thread"),patch.object(adapter,"tick_ms",return_value=42),
              patch.object(adapter,"_worker",side_effect=report) as worker):
            guard=adapter.transact(W,adapter.SUBMIT,submit())["guard"]
            guard.update(deadline=1200)
            for reason in ("USER_INPUT_ACTIVE","FOCUS_CHANGED","COMPOSER_CONNECTION_UNAVAILABLE"):
                worker.side_effect=lambda req:dict(ok=False,error=reason,attempted=False)
                r=adapter.transact(W,adapter.SUBMIT,submit(),guard)
                self.assertEqual(r["error"],reason)
                self.assertFalse(r["outcome_unknown"] or r["retry"])
            # A failed connection on the independent read happens *after*
            # the one possible invocation. It must not invite a second one.
            worker.reset_mock()
            worker.side_effect=lambda req: (report(req) if req["phase"]=="apply" else
                dict(ok=False,error="COMPOSER_CONNECTION_UNAVAILABLE",attempted=False))
            r=adapter.transact(W,adapter.SUBMIT,submit(),guard)
            self.assertEqual(r["error"],"COMPOSER_CONNECTION_UNAVAILABLE")
            self.assertTrue(r["write_attempted"] and r["outcome_unknown"])
            self.assertFalse(r["retry"])
            self.assertEqual([c.args[0]["phase"] for c in worker.call_args_list],["apply","verify"])
            worker.reset_mock()
            worker.side_effect=subprocess.TimeoutExpired("private",1)
            r=adapter.transact(W,adapter.SUBMIT,submit(),guard)
            self.assertTrue(r["write_attempted"] and r["outcome_unknown"])
            self.assertFalse(r["retry"])
            self.assertNotIn("private",str(r))
            self.assertEqual(worker.call_count,1)


class Plans(unittest.TestCase):
    def setUp(self):
        self.now=0
        self.calls=[]
        self.plans=live.WindowPlans(lambda:self.now)
        def dispatch(w,action,params,guard=None):
            self.calls.append((action,guard))
            return adapter._transaction(ROOT,action,params,"background",23,
                    {k:v for k,v in guard.items() if k!="deadline"} if guard else None,report)
        for p in (patch.object(desktop,"_with_binding",side_effect=lambda k,fn:fn(W)),
                  patch.object(desktop,"_remaining",return_value=8),
                  patch.object(adapter,"tick_ms",return_value=1000),
                  patch.object(live,"_dispatch",side_effect=dispatch),
                  patch.object(server,"window_plans",self.plans),
                  patch.dict(os.environ,BCU_WINDOW_ACTIONS="codex.fill,codex.submit")):
            p.start()
            self.addCleanup(p.stop)

    def preview(self):
        return server.bcu_codex_submit_preview("target",ID,TITLE,TEXT,True)

    def test_credential_is_single_use_even_when_concurrent(self):
        p=self.preview()
        self.assertEqual(p["expires_in"],30)
        self.assertTrue(p["preview"]["will_submit"])
        for field in (TEXT,TITLE,ID,"nonce","stamp","1"*64):
            self.assertNotIn(field,json.dumps(p,ensure_ascii=False))
        with ThreadPoolExecutor(5) as pool:
            result=list(pool.map(server.bcu_window_apply,[p["plan"]]*8))
        self.assertEqual(sum(r["ok"] for r in result),1)
        self.assertEqual(len(self.calls),2)
        self.assertLessEqual(self.calls[1][1]["deadline"],9000)

    def test_grants_remain_separate(self):
        with patch.dict(os.environ,BCU_WINDOW_ACTIONS="codex.fill"):
            self.assertEqual(self.preview()["error"],"ACTION_DISABLED")
            self.assertFalse(self.calls)
            p=server.bcu_codex_draft_preview("target",ID,TITLE,"fill",TEXT)
            self.assertFalse(p["preview"]["will_submit"])
            self.assertEqual(p["preview"]["after_units"],4)
            self.assertFalse(server.bcu_capabilities()["codex_composer"]["submit_enabled"])
        with patch.dict(os.environ,BCU_WINDOW_ACTIONS=""):
            self.assertEqual(server.bcu_window_apply(p["plan"])["error"],"ACTION_DISABLED")
        self.assertNotIn(p["plan"],self.plans.pending)

    def test_superseded_expired_and_released_plans(self):
        a=self.preview()["plan"]
        b=self.preview()["plan"]
        self.assertFalse(server.bcu_window_apply(a)["ok"])
        self.now=31
        self.assertFalse(server.bcu_window_apply(b)["ok"])
        c=self.preview()["plan"]
        self.plans.release("target")
        self.assertFalse(server.bcu_window_apply(c)["ok"])
        d=self.preview()["plan"]
        with patch.object(desktop,"_remaining",return_value=0):
            self.assertFalse(server.bcu_window_apply(d)["ok"])
        self.assertTrue(all(not guard for _,guard in self.calls))

    def test_new_draft_intent_revokes_send_even_on_new_window_binding(self):
        key=self.preview()["plan"]
        with patch.object(live,"_dispatch",return_value={"ok":False,"error":"DRAFT_NOT_EMPTY"}):
            r=server.bcu_codex_draft_preview("different",ID,TITLE,"fill",TEXT)
        self.assertFalse(r["ok"])
        self.assertFalse(server.bcu_window_apply(key)["ok"])
        self.assertEqual(len(self.calls),1)
