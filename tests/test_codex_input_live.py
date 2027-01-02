"""UIA transaction tests on a synthetic application and non-input desktop only."""
from __future__ import annotations

import os
from pathlib import Path
import unittest
from bcu import codex_input as adapter
from bcu.scroll import _Stop
from scripts import probe_electron_stock as stock

_SAMPLE="BCU Composer Sample"
_ID="11111111-1111-1111-1111-111111111111"


def _script():
    raw=Path(stock.__file__).with_suffix(".ps1").read_text("ascii")
    private=raw.split("Add-Type -TypeDefinition @'\n",1)[1].split("\n'@",1)[0]
    guard=private+r"""
public static class DraftGuard {
    public static int Checks {get{return PrivateStockGuard.Checks;}}
    public static int FocusEvents {get{return PrivateStockGuard.FocusEvents;}}
    public static int ForegroundEvents {get{return PrivateStockGuard.ForegroundEvents;}}
    public static bool Foreground=false;
    public static bool Changed {get{return PrivateStockGuard.ActiveChanged||PrivateStockGuard.FocusChanged;}}
    public static void Start(IntPtr hwnd,uint owner,IntPtr expected,string lane){
        if(hwnd.ToInt64().ToString()!=Environment.GetEnvironmentVariable("STOCK_HWND") ||
           owner.ToString()!=Environment.GetEnvironmentVariable("STOCK_PID") || lane!="background")
            throw new Exception("WRONG_PRIVATE_TARGET");
        PrivateStockGuard.Start(hwnd,owner,Environment.GetEnvironmentVariable("STOCK_DESKTOP"));
        Check();
    }
    public static void Check(){ if(!PrivateStockGuard.Check()) throw new Exception("FOCUS_CHANGED"); }
    public static void BeforeWrite(bool focused){ Check(); }
    public static void Close(){PrivateStockGuard.Stop();}
}
"""
    return (adapter._script().replace("$nativeGuard=Read-Source 'codex_guard.cs'","$nativeGuard=@'\n"+guard+"\n'@")
            .replace("[Console]::In.ReadToEnd()","[IO.File]::ReadAllText($env:STOCK_REQUEST)")
            .replace("$origin='app://-/index.html'","$origin=([Uri]::new($req.file)).AbsoluteUri")
            .replace("[Console]::Write($out)","[IO.File]::WriteAllText($env:STOCK_RESULT,$out,[Text.UTF8Encoding]::new($false))"))


def _cached_reader_script():
    # Fault injection in this private fixture only. The first client keeps
    # observing the original string after one genuine UIA write. The editor
    # model and independent reader are never modified by the test transport.
    code=_script()
    marker="(Read-Source 'codex_editor.cs')"
    assert code.count(marker)==1
    return code.replace(marker,"(Read-Source 'codex_editor.cs').Replace("+
        "'if(source!=original)onlyOriginal=false;', 'source=original; Length=source.Length;')"+
        ".Replace('ulong until=GetTickCount64()+2800;',"+
        "'source=String.Empty; ulong until=GetTickCount64()+2800;')")


def _discovery_timeout_script(permanent):
    code=_script()
    marker="(Read-Source 'codex_editor.cs')"
    # Keep subsequent code reachable to the .NET Framework compiler.
    condition="client!=null" if permanent else "!Reconnected"
    return code.replace(marker,"(Read-Source 'codex_editor.cs').Replace('observedRoot=actualRoot;',"+
        "'observedRoot=actualRoot; if("+condition+")throw new TimeoutException();')")


def run(focus="none",layout="codex",busy=False,job="flow"):
    from tests.test_composer_lab import run_isolated
    def exercise(f):
        root={name:f[name] for name in ("hwnd","pid","birth")}
        root["image"]=f["exe"]
        reports=[]
        def invoke(req):
            if req.get("pending_readback"):
                assert req["phase"]=="verify" and req["operation"]=="status"
                assert "text" not in req and "find" not in req
                if job=="mismatched-reader":
                    req=dict(req,expected="0"*64)
            report=f["phase"](req["phase"],dict(req,file=f["file"]))
            reports.append({k:report[k] for k in ("stage","error","attempted","auto_focus","before","after",
                            "focus_events","foreground_events","changed_focus","checks","selection_count","busy",
                            "can_submit","selection","verified","submitted","stable_pair","pending_readback",
                            "discovery_reconnected","text_event") if k in report})
            return report
        def perform(op="status",text="",find="",guard=None,caption=_SAMPLE):
            params=adapter.parameters(_ID,caption,"background",text,find,op=="submit")
            return adapter._transaction(root,"codex."+op,params,"background",0,guard,invoke,
                                        adapter.tick_ms()+(0 if job=="expired" else 30000))
        def action(op,text="",find=""):
            p=perform(op,text,find)
            return perform(op,text,find,p["guard"])
        errors=[]
        receipt={}
        try:
            if job=="wrong-title":perform(caption="Different title")
            elif job in ("cached-reader","mismatched-reader"):
                receipt=action("fill","正文核对")
            elif job=="selected":
                receipt=perform(text="Keep Bold here")
                perform("append","拒绝")
            elif job=="expired":action("fill","Expired")
            elif job=="busy":
                action("fill","忙碌草稿")
                perform("submit","忙碌草稿")
            elif job=="stale":
                preview=perform("fill","先前")
                action("fill","改动")
                perform("fill","先前",guard=preview["guard"])
            elif job=="submit":
                action("fill","发送测试")
                receipt=perform(text="发送测试")
                receipt=action("submit","发送测试")
            elif job=="compare":
                action("fill","核对内容🌟")
                receipt={"exact":perform(text="核对内容🌟")["matches_expected"],
                         "prefix":perform(text="核对")["matches_expected"]}
            elif job=="same-length":
                action("fill","起点")
                p=perform("submit","起点")
                action("edit","终点","起点")
                perform("submit","起点",guard=p["guard"])
            elif job=="unicode":
                action("fill","你好👋🏽")
                perform("delete",find="👋")
            elif job=="whitespace":
                perform("fill",text="前  后")
            elif job=="mismatch":
                action("fill","当前")
                perform("submit","其他")
            elif job=="delete":
                action("fill","删除草稿")
                action("delete","","删除草稿")
            elif job=="repeat":
                action("fill","重复 重复")
                perform("edit","替换","重复")
            elif job=="flow":
                perform()
                action("fill","中文🌟")
                action("append","，补充")
                action("edit","说明","补充")
                action("delete","","，说明")
                action("edit","多行\n两个段落","中文🌟")
            else:perform()
        except _Stop as exc:
            errors.append(str(exc))
        logged=f["log"]()
        # Multi-editor controls can log after the principal editor. Inspect
        # the actual fixture model, and check page-wide submit signals too.
        last=[item for item in logged if item.get("id")=="pm"][-1]
        return dict(ok=True,reports=reports,receipt=receipt,error=errors[-1] if errors else None,
            model=last.get("model"),submissions=last.get("submissions"),transactions=last.get("transactions"),
            logical_focus=last.get("logical_focus"),events=[r.get("type") for r in logged if r["type"] in
            ("submit","paste","keydown","focusout")])
    script=_cached_reader_script if job in ("cached-reader","mismatched-reader") else _script
    if job in ("connection-timeout","persistent-timeout"):
        script=lambda:_discovery_timeout_script(job=="persistent-timeout")
    return run_isolated(focus,exercise,script,layout=layout,busy=busy)


@unittest.skipUnless(os.getenv("BCU_TEST_CODEX_INPUT")=="1","Only the non-input composer fixture")
class LiveComposer(unittest.TestCase):
    def test_only_passive_discovery_can_reconnect_once(self):
        for job in ("connection-timeout","persistent-timeout"):
            with self.subTest(job=job):
                result=run(job=job)
                self.assertEqual(result["error"],"COMPOSER_CONNECTION_UNAVAILABLE"
                                 if job=="persistent-timeout" else None,result)
                self.assertEqual(len(result["reports"]),1)
                self.assertTrue(result["reports"][0]["discovery_reconnected"])
                self.assertFalse(result["reports"][0]["attempted"])
                self.assertEqual((result["transactions"],result["submissions"]),(0,0))

    def test_first_provider_holds_old_snapshot_never_replay_write(self):
        for job in ("cached-reader","mismatched-reader"):
            with self.subTest(job=job):
                result=run(job=job)
                self.assertEqual(result["transactions"],1,result)
                self.assertEqual(result["model"],"正文核对")
                self.assertEqual(sum(x["attempted"] for x in result["reports"]),1)
                self.assertEqual(result["submissions"],0)
                self.assertEqual(result["reports"][-2]["stage"],"readback_required")
                if job=="mismatched-reader":
                    self.assertEqual(result["error"],"INDEPENDENT_READBACK_MISMATCH")
                    self.assertFalse(result["receipt"])
                else:
                    self.assertIsNone(result["error"],result)
                    self.assertTrue(result["receipt"]["initial_readback_stale"])
                    self.assertTrue(result["reports"][-1]["stable_pair"])
                    self.assertGreaterEqual(result["reports"][-1]["checks"],7)
                    self.assertEqual(result["receipt"]["after_units"],4)

    def test_preserve_keyboard_focus_before_submit_and_selection(self):
        focused=run(focus="pm",job="submit")
        self.assertEqual(focused["error"],"FOCUSED_SUBMIT_UNSAFE",focused)
        self.assertEqual(focused["model"],"发送测试")
        self.assertTrue(focused["logical_focus"])
        self.assertEqual(focused["submissions"],0)
        self.assertFalse(focused["reports"][-1]["attempted"])
        selected=run(focus="pm",layout="selected",job="selected")
        self.assertEqual(selected["error"],"COMPOSER_HAS_SELECTION",selected)
        self.assertTrue(selected["receipt"]["matches_expected"])
        self.assertTrue(selected["receipt"]["selection_blocks_write"])
        self.assertFalse(selected["receipt"]["can_submit"])
        self.assertFalse(selected["reports"][-1]["attempted"])

    def test_submit_only_once_and_delete_never_submits(self):
        sent=run(job="submit")
        self.assertIsNone(sent["error"],sent)
        self.assertEqual(sent["submissions"],1)
        self.assertEqual(sent["model"],"")
        self.assertTrue(sent["reports"][-2]["submitted"])
        self.assertTrue(sent["receipt"]["send_invoked"])
        self.assertTrue(sent["receipt"]["outcome_unknown"])
        self.assertFalse(sent["receipt"]["submitted"])
        self.assertFalse(sent["receipt"]["delivery_verified"])
        self.assertFalse(sent["receipt"]["retry"])
        self.assertEqual(sent["events"],["submit"])
        deleted=run(job="delete")
        self.assertIsNone(deleted["error"],deleted)
        self.assertEqual(deleted["submissions"],0)
        self.assertEqual(deleted["model"],"")

    def test_submit_starts_work_but_never_reports_server_delivery(self):
        result=run(layout="transition",job="submit")
        self.assertIsNone(result["error"],result)
        self.assertEqual(result["submissions"],1)
        self.assertTrue(result["receipt"]["busy_after"])
        self.assertTrue(result["receipt"]["submitted"])
        self.assertFalse(result["receipt"]["delivery_verified"])
        self.assertFalse(result["receipt"]["retry"])

    def test_reviewed_idle_toolbar_accepts_only_its_passive_context_meter(self):
        result=run(layout="toolbar",job="submit")
        self.assertIsNone(result["error"],result)
        self.assertEqual(result["submissions"],1)
        for variant in ("bad-meter","two-meters"):
            r=run(layout=variant,job="submit")
            self.assertEqual(r["error"],"ATTACHMENT_OR_CONTEXT",r)
            self.assertFalse(r["receipt"]["can_submit"])
            self.assertTrue(r["receipt"]["matches_expected"])
            self.assertEqual(r["submissions"],0)

    def test_status_only_compares_the_whole_known_message(self):
        result=run(job="compare")
        self.assertIsNone(result["error"],result)
        self.assertEqual(result["receipt"],{"exact":True,"prefix":False})
        self.assertEqual(result["transactions"],1)
        self.assertEqual(result["submissions"],0)

    def test_edit_operations_and_no_auto_send(self):
        for focus in ("none","pm"):
            r=run(focus=focus)
            self.assertIsNone(r["error"],r)
            self.assertEqual(r["model"],"多行\n两个段落")
            self.assertEqual(r["submissions"],0)
            self.assertEqual(r["transactions"],5)
            self.assertEqual(r["logical_focus"],focus=="pm")
            self.assertTrue(all(not x["changed_focus"] and not x["auto_focus"] for x in r["reports"]))
            self.assertTrue(any(x.get("text_event") for x in r["reports"]))
            self.assertNotIn("keydown",r["events"])
            self.assertNotIn("paste",r["events"])

    def test_denied_states_never_issue_a_submit(self):
        for variant,job,error in (("codex","busy","THREAD_BUSY"),("codex","mismatch","DRAFT_MISMATCH"),
                ("codex","wrong-title","THREAD_NOT_VISIBLE"),("codex","repeat","PHRASE_NOT_UNIQUE"),
                ("codex","expired","INVALID_OR_EXPIRED_PLAN"),
                ("codex","stale","DRAFT_NOT_EMPTY"),("ambiguous","inspect","AMBIGUOUS_COMPOSER"),
                ("attached","inspect","ATTACHMENT_OR_CONTEXT"),("marked","inspect","MIXED_OR_HIDDEN_DRAFT"),
                ("question","inspect","AMBIGUOUS_COMPOSER"),("unknown","inspect","UNKNOWN_PRIMARY_BUTTON"),
                ("queue","submit","THREAD_BUSY"),("other-stop","submit","THREAD_BUSY"),
                ("steer","busy","THREAD_BUSY"),("working","submit","THREAD_BUSY"),
                ("context","submit","ATTACHMENT_OR_CONTEXT"),("codex","same-length","DRAFT_MISMATCH"),
                ("codex","unicode","INVALID_CHARACTER_BOUNDARY"),("codex","whitespace","UNSUPPORTED_TEXT")):
            with self.subTest(variant=variant,job=job):
                r=run(layout=variant,job=job,busy=job=="busy")
                self.assertEqual(r["error"],error,r)
                self.assertEqual(r["submissions"],0)
                self.assertNotIn("submit",r["events"])
                self.assertIs(r["reports"][-1]["attempted"],False)
