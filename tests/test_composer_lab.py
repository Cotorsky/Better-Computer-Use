"""Opt-in isolated Electron composer experiments. Only synthetic offline documents."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from scripts import probe_electron_stock as lab

_FIXTURE=Path(__file__).resolve().parent/"composer-lab"
_CONTROLS=("short","box","editable","bare","pm")
_LAYOUTS=("codex","plain","ambiguous","attached","prewrap","marked","selected",
          "question","unknown","other-stop","context","transition","queue","steer",
          "working","toolbar","bad-meter","two-meters")
_SEQUENCE=("中文🌟","中文🌟续写","中文🌟草稿","中文🌟","中文\n第二行","")
_START="strict-empty"
_DEPS=lab._ROOT/"build/composer-pm"
_VERSIONS={"prosemirror-model":"1.26.0","prosemirror-state":"1.4.4","prosemirror-schema-basic":"1.2.5",
           "prosemirror-view":"1.46.0","@esbuild/win32-x64":"0.28.2"}


def _template(focus,layout,busy):
    if (layout not in _LAYOUTS or type(busy) is not bool
            or focus not in (("none",*_CONTROLS) if layout=="plain" else ("none","pm"))):
        raise ValueError("Use fixed offline samples only")
    html=(_FIXTURE/("index.html" if layout=="plain" else "codex.html")).read_text("utf8")
    html=html.replace('<html lang="en"',f'<html lang="en" data-initial-focus="{focus}"')
    if busy:
        html=html.replace('aria-label="Send" disabled>Send','aria-label="Stop">Stop')
    if layout=="prewrap":
        html=html.replace('.ProseMirror {','.ProseMirror { white-space:pre-wrap;')
    if layout in ("marked","selected"):
        html=html.replace('data-layout="codex"',f'data-layout="codex" data-seed="{layout}"')
    if layout=="attached":
        html=html.replace('<div id="pm"></div>','<div id="pm"></div>'
                          '<button type="button" aria-label="Remove attachment">Remove attachment</button>')
    if layout=="ambiguous":
        first=html.index('<div role="group">')
        end=html.index("</form>",first)
        duplicate=html[first:end].replace('id="pm"','id="pm-duplicate"').replace('id="send"','id="send-duplicate"')
        html=html[:end]+duplicate+html[end:]
    if layout=="question":
        html=html.replace('<div id="pm"></div>', '<div role="group"><input aria-label="Question answer">'
                          '<button type="button" aria-label="Send">Send</button></div><div id="pm"></div>')
    if layout=="other-stop":
        html=html.replace('<form>', '<button type="button" aria-label="Stop">Stop</button><form>')
    if layout=="working":
        html=html.replace('<div id="pm"></div>', '<div class="select-none" role="region" aria-label="Status">'
                          '<span>Working</span></div><div id="pm"></div>')
    if layout in ("toolbar","bad-meter","two-meters"):
        icon=('<div role="img" class="inline-flex items-center justify-center text-codex-description" '
              'aria-label="Context usage: 26%" style="display:inline-block;width:20px;height:20px"></div>')
        if layout=="bad-meter":
            icon=icon.replace("Context usage: 26%","Image attachment")
        more=('<button type="button" class="h-token-button-composer" aria-label="Change permissions">Mode</button>'
              +icon*(2 if layout=="two-meters" else 1)+
              '<button type="button" class="h-token-button-composer" aria-label="GPT-5 Test">Model</button>')
        html=html.replace('<div id="pm"></div>', '<div id="pm"></div>'+more)
    if layout=="context":
        html=html.replace('<div id="pm"></div>', '<span>Additional context</span><div id="pm"></div>')
    if layout=="transition":
        html=html.replace('data-layout="codex"', 'data-layout="codex" data-transition="busy"')
    if layout=="steer":
        html=html.replace('data-layout="codex"', 'data-layout="codex" data-transition="steer"')
    if layout in ("unknown","queue"):
        label="Queue message" if layout=="queue" else "Review and continue"
        html=html.replace('aria-label="Send" disabled>',f'aria-label="{label}" disabled>')
    return html


def _prepare(directory,html):
    for name,version in _VERSIONS.items():
        package=_DEPS/"node_modules"/name/"package.json"
        if (not package.is_file() or json.loads(package.read_bytes()).get("version")!=version):
            raise RuntimeError("Prepare the pinned offline development packages in tests/composer-lab/README.md")
    program=directory/"main.cjs"
    for name in ("main.cjs","model.js","pm.js"):
        shutil.copy2(_FIXTURE/name,directory/name)
    (directory/"index.html").write_text(html,encoding="utf8")
    env=dict(os.environ,NODE_PATH=str(_DEPS/"node_modules"))
    esbuild=_DEPS/"node_modules/@esbuild/win32-x64/esbuild.exe"
    subprocess.run([str(esbuild),"pm.js","--bundle","--platform=browser","--format=iife",
                    "--outfile=pm.bundle.js","--log-level=error"],cwd=directory,
                   env=env,check=True,timeout=30,creationflags=subprocess.CREATE_NO_WINDOW)
    return program


def _script():
    guard=(Path(lab.__file__).with_suffix(".ps1")).read_text("ascii").split("# Windows UIAutomationCore.dll",1)[0]
    abi=(lab._ROOT/"bcu/electron_native.cs").read_text("ascii").split("    public sealed class Descriptor",1)[0]
    probe=(_FIXTURE/"session.cs").read_text("ascii")
    body=(_FIXTURE/"worker.ps1").read_text("ascii")
    return guard+"\nAdd-Type -TypeDefinition @'\n"+abi+probe+"\n'@\n"+body


def _log(folder):
    path=folder/"signals.jsonl"
    if not path.is_file() or path.stat().st_size>4*1024*1024:
        raise RuntimeError("NO_SIGNAL_FILE")
    lines=path.read_bytes().split(b"\n")
    return [json.loads(line) for line in lines[:-1] if line]


def _interact(folder, pid, phase, controls, sequence):
    from bcu.scroll import _process_birth
    rows=[]
    for uid in controls:
        previous=""
        for n,change in enumerate(sequence,1):
            messages=_log(folder)
            before=[e for e in messages if e["id"]==uid][-1]
            if n==1: previous=before["dom"]
            req=dict(file=str(lab._FIXTURE.with_name("index.html")),birth=_process_birth(pid),exe=str(lab._RUNTIME),
                     id=uid,phase="apply",old=previous,change=change)
            answer=phase("apply",req)
            delta=_log(folder)[len(messages):]
            after=[e for e in delta if e["id"]==uid]
            final=after[-1] if after else before
            events=[e["type"] for e in delta if e["type"]!="sample"]
            normalized=("\n" if uid=="pm" and not change else change)
            row=dict(target=uid,step=n,raw=answer,before=before,final=final,events=events,
                     input=[(e["type"],e["inputType"],e["trusted"]) for e in delta if e["type"] in ("beforeinput","input")],
                     dom_matches=final["dom"]==normalized,model_matches=final["model"]==change,
                     active_changed=before["focus"]!=final["focus"])
            rows.append(row)
            if not answer["ok"] or not row["dom_matches"]: break
            previous=normalized
    return dict(ok=True, rows=rows)


def run_isolated(focus,exercise,script_factory=None,*,layout="codex",busy=False):
    """Call a Python test harness on a fresh non-input desktop with this fixture only."""
    html=_template(focus,layout,busy)
    from bcu.scroll import _process_birth
    env=lab._environment
    def setup(folder):
        (folder/"fixture.json").write_text(json.dumps({"focus":focus}),encoding="ascii")
        return env(folder)
    def test(action,hwnd,pid,folder,phase):
        fixture=dict(hwnd=hwnd,pid=pid,folder=folder,birth=_process_birth(pid),exe=str(lab._RUNTIME),
                     file=str(lab._FIXTURE.with_name("index.html")),phase=phase,log=lambda:_log(folder))
        return exercise(fixture)
    with (tempfile.TemporaryDirectory(prefix="composer-source-") as tmp,
          patch.object(lab,"_environment",setup),patch.object(lab,"_test_script",script_factory or _script),
          patch.object(lab,"_policy_case",test),patch.object(lab,"_FIXTURE",_prepare(Path(tmp),html))):
        return lab.probe(_START)["operations"][0]


def probe(focus="none",controls=_CONTROLS,sequence=_SEQUENCE[:1],layout="plain",busy=False):
    if not controls or not set(controls)<=set(_CONTROLS) or not sequence or sequence!=_SEQUENCE[:len(sequence)]:
        raise ValueError("Only use fixed offline test values")
    def exercise(fixture):
        return _interact(fixture["folder"],fixture["pid"],fixture["phase"],controls,sequence)
    return run_isolated(focus,exercise,layout=layout,busy=busy)


class LayoutChecks(unittest.TestCase):
    def test_unsupported_paths_and_values_are_rejected(self):
        for values in ({"layout":"browser"},{"focus":"user-window"},{"controls":("send",)},
                       {"sequence":("unreviewed",)},{"busy":"yes"}):
            with self.subTest(**values),self.assertRaises(ValueError):
                probe(**values)

    def test_bound_local_layouts(self):
        normal=_template("none","codex",False)
        self.assertEqual(normal.count('role="group"'),1)
        self.assertEqual(normal.count('aria-label="Send"'),1)
        self.assertNotIn("Remove attachment",normal)
        self.assertIn("Remove attachment",_template("none","attached",False))
        self.assertIn('aria-label="Stop"',_template("none","codex",True))
        self.assertEqual(_template("pm","ambiguous",False).count('role="group"'),2)
        self.assertIn("form-action 'none'",normal)


@unittest.skipUnless(sys.platform=="win32" and os.getenv("BCU_TEST_COMPOSER_LAB")=="1",
                     "Requires the offline Electron and ProseMirror fixtures")
class DraftLab(unittest.TestCase):
    def check_native(self,raw):
        self.assertFalse(raw["auto_focus"])
        self.assertFalse(raw["native_focus"] or raw["activation"])
        self.assertEqual((raw["focus_events"],raw["foreground_events"]),(0,0))
        self.assertGreaterEqual(raw["checks"],2)

    def inspect_sample(self,focus,layout):
        def examine(fixture):
            req={k:fixture[k] for k in ("exe","birth","file")}
            raw=fixture["phase"]("inspect",dict(req,phase="inspect",id="pm"))
            self.check_native(raw)
            self.assertFalse(raw["attempted"])
            self.assertTrue(raw["ok"],raw)
            model=[row for row in fixture["log"]() if row["id"]=="pm"][-1]
            return {"ok":True,"provider":raw["after"],"model":model}
        return run_isolated(focus,examine,layout=layout)

    def check_sequence(self,focus):
        result=probe(focus,("pm",),_SEQUENCE,layout="plain" if focus=="short" else "codex")
        self.assertEqual(len(result["rows"]),len(_SEQUENCE),result)
        self.assertGreater(result["input_desktop_checks"],5)
        for index,(row,expected) in enumerate(zip(result["rows"],_SEQUENCE),1):
            native=row["raw"]
            final=row["final"]
            self.check_native(native)
            self.assertTrue(native["ok"] and native["attempted"],native)
            self.assertTrue(row["model_matches"] and row["dom_matches"],row)
            self.assertEqual(native["role"],50004)
            self.assertIn("ProseMirror",native["class"])
            for prop in ("value","legacy","content"):
                self.assertEqual(native["after"][prop],expected or "\n")
            self.assertEqual(final["document"],expected.replace("\n",""))
            self.assertEqual(final["paragraphs"],["P"])
            self.assertEqual(final["blocks"],1)
            self.assertEqual(final["transactions"],index)
            self.assertEqual(final["submissions"],0)
            self.assertEqual(final["send_enabled"],bool(expected))
            self.assertEqual(final["focus"],focus)
            self.assertFalse(row["active_changed"])
            self.assertEqual(native["before"]["focused"],focus=="pm")
            self.assertEqual(native["after"]["focused"],focus=="pm")
            self.assertEqual(row["events"].count("transaction"),1)
            self.assertFalse(set(row["events"])&{"submit","keydown","paste","focusin","focusout","compositionstart"})

    def test_background_no_editor_focus(self):
        self.check_sequence("none")

    def test_composer_retains_logical_focus(self):
        self.check_sequence("pm")

    def test_other_field_retains_logical_focus(self):
        self.check_sequence("short")

    def test_hidden_selection_does_not_prove_a_collapsed_model_cursor(self):
        for focus in ("none","pm"):
            row=self.inspect_sample(focus,"selected")
            self.assertEqual((row["model"]["from"],row["model"]["to"]),(6,10))
            self.assertEqual(row["provider"]["selection"],int(focus=="pm"))
            self.assertFalse(row["provider"]["collapsed"])

    def test_mixed_weight_reveals_a_mark_that_plain_roles_cannot_verify(self):
        row=self.inspect_sample("none","marked")
        self.assertEqual(row["model"]["styled"],[[6,10,"strong"]])
        self.assertEqual(row["provider"]["weight"],"unknown")
        self.assertEqual(set(row["provider"]["child_roles"].split(",")),{"50020:description"})

    def test_whitespace_reads_depend_on_the_editor_stylesheet(self):
        def write_diagnostic(fixture):
            req={k:fixture[k] for k in ("exe","birth","file")}
            raw=fixture["phase"]("apply",dict(req,phase="apply",id="pm",old="\n",change="  A  B "))
            self.check_native(raw)
            self.assertTrue(raw["ok"],raw)
            final=[row for row in fixture["log"]() if row["id"]=="pm"][-1]
            self.assertEqual(final["model"],"  A  B ")
            self.assertEqual(final["submissions"],0)
            return {"ok":True,"observed":raw["after"]["value"]}
        normal=run_isolated("none",write_diagnostic)
        wrapped=run_isolated("none",write_diagnostic,layout="prewrap")
        self.assertEqual(normal["observed"],"A B")
        self.assertEqual(wrapped["observed"],"  A  B ")

    def test_accessibility_success_is_not_always_model_success(self):
        result=probe()
        data={row["target"]:row for row in result["rows"]}
        for row in data.values():
            self.check_native(row["raw"])
            self.assertFalse(row["active_changed"])
        for name in ("short","box"):
            self.assertTrue(data[name]["model_matches"])
            self.assertIn("input",data[name]["events"])
        simple=data["editable"]
        self.assertTrue(simple["dom_matches"])
        self.assertFalse(simple["model_matches"])
        self.assertNotIn("input",simple["events"])
        self.assertFalse(data["bare"]["raw"]["attempted"])
        self.assertTrue(data["pm"]["model_matches"])
        self.assertIn("transaction",data["pm"]["events"])
