"""No live target addresses or user documents. Optional native samples live on private desktops."""

from contextlib import nullcontext
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from bcu import richtext as rich
from bcu.rich_lab import sample


def example_rules():
    return {"version":1, "rules":[
        dict(rule=action.split(".")[1],action=action,executable=r"C:\Apps\Draft.exe",
             window_class="Demo",control_class="RICHEDIT50W",control_id=731)
        for action in ("rich.append","rich.select","rich.find")
    ]}


def parsed(doc):
    return rich._parse(json.dumps(doc).encode())


def identity():
    return {"pid":11,"chain":[[43,27,"RICHEDIT50W",731,0x50000004],[42,27,"Demo"]],
            "class_name":"RICHEDIT50W","rect":[0,0,100,20]}


def report():
    return dict(ok=True,stage="verified",attempted=False,checks=3,initially_active=False,
                activation_changed=False,foreground_changed=False,keyboard_focus_changed=False,
                focus_events=0,foreground_events=0,read_only=False,selection=[13,13],units=13)


class Rules(unittest.TestCase):
    def test_no_generic_editor_or_office_rule(self):
        self.assertEqual(parsed({"version":1,"rules":[]})[0],{})
        self.assertEqual(len(parsed(example_rules())[0]),3)
        for field,value in (
            ("executable","Draft.exe"),("executable",r"C:\Apps\*.exe"),
            ("control_class","Edit"),("control_class","_WwG"),("control_class","RichEditD2DPT"),
            ("window_class","*"),("action","rich.replace"),("control_id",True),
            ("control_id",65535),("message",0x111),
        ):
            bad=example_rules()
            bad["rules"][0][field]=value
            with self.subTest(field=field), self.assertRaises(ValueError):
                parsed(bad)
        with self.assertRaises(ValueError):
            rich._parse(b'{"version":1,"rules":[],"rules":[]}')
        duplicate=example_rules()
        duplicate["rules"].append(dict(duplicate["rules"][0],rule="again"))
        with self.assertRaises(ValueError):
            parsed(duplicate)

    def test_append_and_selection_use_strict_unicode_offsets(self):
        params={"rule":"alias","child_hwnd":42}
        for bad in ("", "pwd\n", "\0","🔹\ufffc","x"*257,"\ud800"):
            self.assertFalse(rich.valid_rich("rich.append",dict(params,text=bad)))
        for a,b in ((True,2),(-1,0),(7,6),(0,8193)):
            self.assertFalse(rich.valid_rich("rich.select",dict(params,start=a,end=b)))
        self.assertTrue(rich.valid_rich("rich.append",dict(params,text="中文")))
        self.assertTrue(rich.valid_rich("rich.select",dict(params,start=2,end=2)))
        self.assertTrue(rich.valid_rich("rich.select",dict(params,start=3,end=5,expect_text="🌙")))
        self.assertFalse(rich.valid_rich("rich.select",dict(params,start=3,end=4,expect_text="🌙")))
        self.assertFalse(rich.valid_rich("rich.select",dict(params,start=0,end=2,replace=True)))
        self.assertFalse(rich.valid_rich("rich.find",dict(params,needle="a")))
        self.assertFalse(rich.rich_find(None,42,"find","\n")["ok"])

    def test_plan_stamps_reject_changed_target_rule_or_text(self):
        target=identity()
        params=dict(rule="append",child_hwnd=43,text="中文")
        req, stamp=rich._request(target,"birth","file","rich.append",params,None)
        self.assertEqual(req["phase"],"preview")
        token={"stamp":stamp,"identity":"1"*64}
        alternate=deepcopy(target)
        alternate["rect"][1]+=1
        for state,created,digest,text in (
            (alternate,"birth","file","中文"), (target,"other","file","中文"),
            (target,"birth","modified","中文"),(target,"birth","file","变更"),
        ):
            with self.assertRaisesRegex(rich._Stop,"PREVIEW_STALE"):
                rich._request(state,created,digest,"rich.append",dict(params,text=text),token)

    def test_output_filters_original_and_requires_readback(self):
        answer=report()
        answer.update(original="not returned",font_name="not returned",digest="not returned")
        req=dict(phase="status",control_class="RICHEDIT50W",control_id=731,rules_digest="abc")
        self.assertNotIn("not returned",str(rich._response(answer,req,None)))
        with self.assertRaisesRegex(rich._Stop,"RICH_READBACK_FAILED"):
            rich._response(dict(answer,attempted=True),dict(req,phase="apply"),None)
        with self.assertRaisesRegex(rich._Stop,"RICH_FOCUS_GUARD"):
            rich._response(dict(answer,focus_events=1),req,None)
        with self.assertRaisesRegex(rich._Stop,"INVALID_RICH_RESULT"):
            rich._response(dict(answer,selection=["private","content"]),req,None)

    def test_partial_matches_must_never_publish_offsets(self):
        req = dict(phase="find", action="rich.find", needle="👍", control_class="RICHEDIT50W",
                   control_id=731, rules_digest="abc")
        for count, status in ((0,"no_match"), (1,"unsafe_boundary"), (2,"ambiguous")):
            raw = dict(report(), matches=count, range_status=status)
            result = rich._response(raw, req, None)
            self.assertEqual(status,result["range_status"])
            self.assertNotIn("start",result)
            with self.assertRaisesRegex(rich._Stop,"INVALID_RICH_RESULT"):
                rich._response(dict(raw,start=0,end=2),req,None)
        safe = dict(report(),matches=1,range_status="unique",start=5,end=7,
                    match_bold=False,match_italic=False,match_underlined=False)
        self.assertEqual(7,rich._response(safe,req,None)["end"])
        for change in ({"matches":2},{"end":8},{"start":13,"end":15}):
            with self.assertRaisesRegex(rich._Stop,"INVALID_RICH_RESULT"):
                rich._response(dict(safe,**change),req,None)

    @unittest.skipUnless(os.name=="nt", "Windows PowerShell 5.1 string-only test")
    def test_windows_powershell_legacy_grapheme_boundaries(self):
        # No UI APIs are loaded. Compile the exact class embedded in the worker.
        compiler = Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe"
        helper = Path(rich.__file__).with_name("rich_boundaries.cs").read_text("ascii")
        self.assertIn(helper, rich._script())
        cases = [
            [], ["A","🌙","中"], ["a","e\u0301","Z"], ["✈\ufe0f","漢\U000e0100","!"],
            ["👩\u200d💻","👩🏽\u200d💻"], ["🇨🇳","🇯🇵","🇨","a","🇺🇸"],
            ["👍"+chr(0x1F3FB+i) for i in range(5)],
            ["\U0001f3f4\U000e0067\U000e0062\U000e0065\U000e006e\U000e0067\U000e007f","!"],
            ["\r\n","A","1\ufe0f\u20e3"], ["🇨🇳","🇯🇵","🇩🇪","🇫🇷"],
        ]
        script = "$ErrorActionPreference='Stop'\nAdd-Type -TypeDefinition @'\n"+helper+"\n'@\n"+r"""
        $cases = [Console]::In.ReadToEnd() | ConvertFrom-Json
        $results = foreach ($case in $cases) {
            $value = [string]$case
            $legal = @(for ($i=0; $i -le $value.Length; $i++) {
                if (-not [RichBoundaries]::Check($value,$i,$i)) { $i }
            })
            @{allowed=$legal; too_long=[RichBoundaries]::Check($value,0,($value.Length+1))}
        }
        @{major=$PSVersionTable.PSVersion.Major; minor=$PSVersionTable.PSVersion.Minor;
          results=$results; negative=[RichBoundaries]::Check('a',-1,1);
          reversed=[RichBoundaries]::Check('a',1,0)} | ConvertTo-Json -Depth 5 -Compress
        """
        process = subprocess.run([str(compiler),"-NoProfile","-NonInteractive","-Command",script],
                                 input=json.dumps(["".join(parts) for parts in cases]).encode("ascii"),
                                 capture_output=True,check=True,creationflags=subprocess.CREATE_NO_WINDOW,timeout=15)
        data = json.loads(process.stdout.decode("utf-8-sig"))
        self.assertEqual((5,1),(data["major"],data["minor"]))
        self.assertEqual(len(cases),len(data["results"]))
        for parts, observed in zip(cases,data["results"]):
            with self.subTest(parts=parts):
                expected = [0]
                for item in parts:
                    expected.append(expected[-1] + len(item.encode("utf-16-le"))//2)
                self.assertEqual(observed["allowed"],expected)
                self.assertEqual(observed["too_long"],"INVALID_RANGE")
        self.assertEqual(data["negative"],"INVALID_RANGE")
        self.assertEqual(data["reversed"],"INVALID_RANGE")

    def test_no_document_lookup_or_keyboard_api(self):
        code=rich._script()
        for forbidden in ("GetActiveObject","Word.Application","$doc.Selection","SetForegroundWindow",
                          "SendInput","Clipboard","WM_SETTEXT","GetWindowText"):
            self.assertNotIn(forbidden,code)
        self.assertIn("$doc.Range($state.count,$state.count)",code)
        self.assertIn("$current.Font.IsEqual",code)
        self.assertIn("$current.Para.IsEqual",code)

    def test_real_worker_routing_is_bound_to_rule_and_control_id(self):
        window=SimpleNamespace(hwnd=42,pid=11,class_name="Demo")
        d=Mock()
        d.foreground_changes=0
        d.focus_changes=1
        d.concurrency={"external_focus_events":2,"external_foreground_switches":0}
        d.background_only.return_value=100
        d.watch.side_effect=lambda *args:nullcontext(lambda:None)
        d.fingerprint.return_value=identity()
        data=dict(rule="append",child_hwnd=43,text="中文")
        with (patch.object(rich,"_rules",return_value=parsed(example_rules())) as rules,
              patch.object(rich,"_image",return_value=r"C:\Apps\Draft.exe"),
              patch.object(rich.scroll,"_process_birth",return_value="123"),
              patch.object(rich,"_run") as run):
            run.return_value=dict(report(),identity="b"*64)
            preview=rich._execute(d,window,data,"rich.append",None)
            self.assertTrue(preview["ok"],preview)
            run.return_value=dict(report(),attempted=True,after_units=15,after_selection=[13,13],
                                  prefix_preserved=True,format_preserved=True,verified=True)
            applied=rich._execute(d,window,data,"rich.append",preview["guard"])
            self.assertTrue(applied["verified"])
            self.assertNotIn("中文",str(applied))
            rules.return_value=({}, "")
            revoked=rich._execute(d,window,data,"rich.append",preview["guard"])
            self.assertEqual(revoked["error"],"RICH_RULE_REQUIRED")
            self.assertFalse(revoked["outcome_unknown"])
            self.assertEqual(run.call_count,2)
            run.return_value=report()
            self.assertEqual(rich._execute(d,window,{"child_hwnd":43},None,None)["mode"],"metadata")


@unittest.skipUnless(os.name=="nt" and os.getenv("BCU_TEST_RICH")=="1",
                     "Opt-in disposable native RichEdit samples on private desktops only")
class NativeRichEdit(unittest.TestCase):
    def test_both_controls_preserve_original_runs_and_support_second_append(self):
        result=rich.rich_probe()
        self.assertTrue(result["ok"],result)
        self.assertEqual(set(result["controls"]),{"RichEdit20W","RICHEDIT50W"})
        for values in result["controls"].values():
            self.assertEqual(values["lengths"],[13,17,19])
            self.assertEqual(values["selected"],[3,7])
            self.assertEqual(values["positioned"],[17,17])
            self.assertGreaterEqual(values["original_runs"],5)
            self.assertEqual(values["events"],{"foreground":0,"focus":0})
            self.assertTrue(values["independent_after_second_append"]["distinct_colors"])
            self.assertTrue(values["independent_after_select"]["plain_exact"])

    def test_negative_cases_never_write(self):
        for initial, error in (("middle","CARET_NOT_AT_END"),("selection","CARET_NOT_AT_END"),
                               ("protected","PROTECTED_CONTENT"),("readonly","READ_ONLY_EDIT")):
            with self.subTest(initial=initial),sample(initial=initial) as lab:
                result=lab["probe"](dict(phase="preview",action="rich.append",text="中文"))
                self.assertEqual(result.get("error"),error,result)
                self.assertFalse(result["attempted"])

    def test_empty_unicode_and_ambiguous_selection(self):
        with sample(initial="empty") as lab:
            probe=lab["probe"]
            op=dict(action="rich.append",text="中文🌙中文")
            guard=probe(dict(op,phase="preview"))["identity"]
            result=probe(dict(op,phase="apply",identity=guard))
            self.assertTrue(result["verified"])
            self.assertEqual(result["after_units"],6)
            repeated=probe(dict(action="rich.find",phase="find",needle="中文"))
            self.assertEqual(repeated["matches"],2)
            self.assertEqual(repeated["range_status"],"ambiguous")
            self.assertNotIn("start",repeated)
            denied=probe(dict(action="rich.select",phase="preview",start=0,end=2,expect_text="中文"))
            self.assertEqual(denied["error"],"EXPECTED_TEXT_NOT_UNIQUE_AT_RANGE")
            self.assertFalse(denied["attempted"])
            split=probe(dict(action="rich.select",phase="preview",start=3,end=4))
            self.assertEqual(split["error"],"INVALID_CHARACTER_BOUNDARY")
            self.assertFalse(split["attempted"])

    def test_flag_and_skin_tone_ranges_in_native_richedit(self):
        with sample(initial="empty") as lab:
            probe=lab["probe"]
            op=dict(action="rich.append",text="👍🏻🇨🇳🇯🇵")
            ticket=probe(dict(op,phase="preview"))["identity"]
            self.assertTrue(probe(dict(op,phase="apply",identity=ticket))["verified"])
            for part in ("👍","🏻","🇨"):
                result=probe(dict(phase="find",action="rich.find",needle=part))
                self.assertEqual((result["matches"],result["range_status"]),(1,"unsafe_boundary"))
                self.assertTrue({"start","end","match_bold"}.isdisjoint(result))
            for start,end,error in ((0,2,"INVALID_CHARACTER_BOUNDARY"),(2,2,"INVALID_CHARACTER_BOUNDARY"),
                                    (4,6,"INVALID_CHARACTER_BOUNDARY"),(0,13,"INVALID_RANGE"),
                                    (7,15,"INVALID_RANGE"),(5,4,"INVALID_RANGE")):
                denied=probe(dict(action="rich.select",phase="preview",start=start,end=end))
                self.assertEqual(denied.get("error"),error,denied)
                self.assertFalse(denied["attempted"])
            match=probe(dict(phase="find",action="rich.find",needle="🇨🇳"))
            self.assertEqual((match["range_status"],match["start"],match["end"]),("unique",4,8))
            command=dict(action="rich.select",start=4,end=8,expect_text="🇨🇳")
            ticket=probe(dict(command,phase="preview"))["identity"]
            self.assertEqual(probe(dict(command,phase="apply",identity=ticket))["after_selection"],[4,8])

    def test_different_contents_behind_same_expected_text_invalidate_guard(self):
        with sample() as lab:
            probe=lab["probe"]
            select=dict(action="rich.select",start=3,end=7,expect_text="Bold")
            old=probe(dict(select,phase="preview"))["identity"]
            append=dict(action="rich.append",text="新增")
            ticket=probe(dict(append,phase="preview"))["identity"]
            self.assertTrue(probe(dict(append,phase="apply",identity=ticket))["ok"])
            stale=probe(dict(select,phase="apply",identity=old))
            self.assertEqual(stale["error"],"PREVIEW_STALE")
            self.assertFalse(stale["attempted"])
