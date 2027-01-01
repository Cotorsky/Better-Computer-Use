"""Catalog recognition and privacy checks. No live programs required."""
from __future__ import annotations

import json
import os
import sys
import unittest
from unittest.mock import patch

from bcu import catalog, desktop, diagnostics, inventory, live, server, strategy
from bcu.apps import app_route


class DiscoveryTests(unittest.TestCase):
    def test_unavailable_product_is_read_only_and_checks_all_languages(self):
        from unittest.mock import Mock
        w=desktop._Window(110,20,1,"birth","Chrome_WidgetWin_1","ChatGPT.exe")
        api=Mock()
        with patch.dict(sys.modules,win32api=api),patch("bcu.control_native._image",return_value=r"C:\Test\ChatGPT.exe"):
            api.GetFileVersionInfo.side_effect=[[(1,2),(3,4)],OSError("missing"),"OpenAI Codex"]
            self.assertEqual(strategy.family(w),"codex")
            api.GetFileVersionInfo.side_effect=OSError()
            self.assertEqual(strategy.family(w),"unverified_host")
            with patch.object(live,"_background",return_value=True):
                self.assertEqual(live._dispatch_locked(w,"viewport.scroll",{})["error"],"HOST_WINDOW_READ_ONLY")
            api.GetFileVersionInfo.side_effect=[[(1,2)],"ChatGPT"]
            self.assertEqual(strategy.family(w),"chatgpt")

    def test_shared_image_name_is_not_proof_of_chatgpt(self):
        with patch.object(catalog,"_codex_product",return_value=True):
            w=desktop._Window(110,20,1,"birth","Chrome_WidgetWin_1","ChatGPT.exe")
            self.assertEqual(strategy.family(w),"codex")
            self.assertEqual(catalog.backend(w,"codex"),"inspect_only")
            data={"processes":["ChatGPT","codex"],"shortcuts":["ChatGPT"]}
            out=inventory._summarize(data,[vars(w)],True)
            apps={a["app"]:a for a in out["apps"]}
            self.assertEqual(apps["codex"]["window_candidates"],1)
            self.assertFalse(apps["chatgpt"]["running"])
            with patch.object(live,"_background",return_value=True):
                self.assertEqual(live._dispatch_locked(w,"widget.invoke",{})["error"],"HOST_WINDOW_READ_ONLY")

    def test_image_and_human_aliases_are_different(self):
        self.assertEqual(catalog.from_image("QQ.exe").key,"qq")
        self.assertEqual(app_route("腾讯QQ")["app"],"qq")
        self.assertIsNone(catalog.from_image("腾讯QQ.exe"))
        self.assertIsNone(catalog.from_image("prefix-QQ.exe"))
        self.assertIsNone(catalog.from_image("QQ.exe.bak"))
        for p in catalog.PROFILES:
            for image in p.images:
                self.assertEqual(catalog.from_image(image+".exe").key,p.key)
            self.assertEqual(app_route(p.label)["app"],p.key)

    def test_inventory_drops_unknown_names_and_private_metadata(self):
        data={"processes":["unknown-sensitive-process","QQ","clash-verge","explorer"],
              "registry":["LM Studio 0.4.30+2","Adobe Photoshop 2027","QQ",
                          "QQ login helper","sensitive-unknown"],
              "packages":["OpenAI.Codex"],"shortcuts":["Word","Visual Studio Code","UninstallWeChat"]}
        windows=[dict(executable="QQ.exe",class_name="Chrome_WidgetWin_1",title="private-title",hwnd=105),
                 dict(executable="clash-verge.exe",class_name="Tao Thread Event Target"),
                 dict(executable="explorer.exe",class_name="DummyDWMListenerWindow")]
        out=inventory._summarize(data,windows,True)
        self.assertTrue(out["read_only"])
        self.assertFalse(out["grants_permissions"])
        rows={p["app"]:p for p in out["apps"]}
        self.assertEqual(set(rows),{"lmstudio","photoshop","qq","clashverge","explorer","codex","word","vscode"})
        self.assertEqual(rows["clashverge"]["window_candidates"],0)
        self.assertEqual(rows["explorer"]["window_candidates"],0)
        self.assertEqual(rows["qq"]["window_candidates"],1)
        for field in ("sensitive","private-title","hwnd","QQ login helper","2027","0.4.30"):
            self.assertNotIn(field,json.dumps(out))
        known={p["app"] for p in inventory._summarize(data,windows,False)["apps"]}
        self.assertNotIn("word",known)
        self.assertIn("qq",known)

    def test_caps_for_incomplete_or_corrupt_sources(self):
        self.assertFalse(inventory._summarize(None,[],True)["ok"])
        self.assertFalse(inventory._summarize({"processes":[1]*4097},[],True)["ok"])
        self.assertFalse(inventory.inventory(1)["ok"])
        out=inventory._summarize({"processes":[]},[],True)
        self.assertIn("packages",out["unavailable_sources"])

    def test_role_counts_never_return_identifiers_or_text(self):
        node=dict(enabled=True,offscreen=False,role="Edit",framework="Chrome",
                  name="private-name",value="private-value",automation_id="private-id",
                  can_value=True,can_invoke=True,can_scroll=True)
        out=diagnostics.summarize(dict(ok=True,nodes=[node,dict(node,offscreen=True),dict(node,enabled=False)],
                                         truncated=True,skipped=1))
        self.assertEqual(out["visible_patterns"],{"edit_value":1,"scroll":1,"invoke":1})
        self.assertEqual(out["total"],3)
        self.assertEqual(out["visible_enabled"],1)
        self.assertTrue(out["truncated"])
        self.assertNotIn("private",str(out))
        self.assertFalse(server.bcu_window_diagnose("expired",161)["ok"])


class ProductRouting(unittest.TestCase):
    def setUp(self):
        self.w=desktop._Window(100,20,3,"stamp","Chrome_WidgetWin_1","QQ.exe")
        for p in (patch.object(desktop,"_with_binding",side_effect=lambda key,fn:fn(self.w)),
                  patch.object(live,"_background",return_value=True),
                  patch.dict(os.environ,BCU_WINDOW_ACTIONS="",BCU_CHROMIUM_RULES="")):
            p.start()
            self.addCleanup(p.stop)

    def route(self,goal):
        return strategy.recommend("all",goal,"bind")

    def test_packaged_match_never_authorizes_actions(self):
        self.assertEqual(self.route("inspect")["next"],"bcu_window_diagnose")
        for goal,action in (("scroll.down","chromium.scroll"),
                            ("expand","chromium.expand"),("append","chromium.append")):
            row=self.route(goal)
            self.assertEqual(row["action"],action)
            self.assertTrue(row["requires_matching_rule"])
            self.assertFalse(row["enabled"] or row["foreground_fallback"])
        self.assertFalse(self.route("click")["ok"])
        self.assertEqual(self.route("select")["error"],"AUDITED_SAMPLE_ONLY")
        self.assertFalse(server.bcu_route(app="wechat",goal="append",binding="bind")["ok"])
        self.assertEqual(live._dispatch_locked(self.w,"text.append",{})["error"],"USE_APP_SPECIFIC_ROUTE")

    def test_exact_browser_route_and_no_custom_action_bypass(self):
        self.w=desktop._Window(100,20,3,"stamp","Chrome_WidgetWin_1","msedge.exe")
        self.assertEqual(self.route("append")["next"],"host_handoff")
        for action in ("chromium.append","rich.append","owner.select","control.invoke"):
            self.assertEqual(live._dispatch_locked(self.w,action,{})["error"],"USE_APP_SPECIFIC_ROUTE")
        self.w=desktop._Window(100,20,3,"stamp","Tao Thread Event Target","clash-verge.exe")
        self.assertEqual(self.route("inspect")["error"],"HELPER_WINDOW")
        self.w=desktop._Window(100,20,3,"stamp","DuiHostWnd","BaiduNetdisk.exe")
        self.assertFalse(self.route("click")["ok"])
        self.assertTrue(self.route("scroll.down")["requires_matching_rule"])

    def test_rich_text_and_chromium_dispatch_are_explicit(self):
        self.w=desktop._Window(100,20,3,"stamp","Notepad","notepad.exe")
        self.assertEqual(self.route("rich.find")["then"],"bcu_rich_find")
        self.assertEqual(self.route("rich.select")["then"],"bcu_window_preview")
        with patch.object(desktop,"_children",return_value={"controls":[
            {"visible":True,"enabled":True,"class_name":"RICHEDIT50W","hwnd":123}]}),patch.object(
                server.window_plans,"preview",return_value={"ok":True}) as preview:
            server.bcu_text_preview("bind","中文",123,rich_rule="reviewed")
            preview.assert_called_once_with("bind","rich.append",{"child_hwnd":123,"text":"中文","rule":"reviewed"})
            self.assertFalse(server.bcu_text_preview("bind","中文",rich_rule="reviewed")["ok"])
            self.assertFalse(server.bcu_text_preview("bind","中文",123,chromium_rule="m")["ok"])
            preview.reset_mock()
            server.bcu_text_preview("bind","中文",chromium_rule="m")
            preview.assert_called_once_with("bind","chromium.append",{"rule":"m","text":"中文"})

    def test_reading_sessions_does_not_return_other_apps(self):
        def read(op,params):
            self.assertEqual(params,{})
            if op=="media.status":
                return dict(ok=True,apps=["quiet-private-session","cloudmusic.exe"])
            self.assertEqual(op,"audio.sessions")
            return dict(ok=True,sessions=[dict(session="a",app="cloudmusic.exe",writable=True),
                                         dict(session="private-session",app="other.exe",writable=True)])
        out=diagnostics.sessions("网易云音乐",read)
        self.assertEqual(out["media_source"],"cloudmusic.exe")
        self.assertEqual(out["target_session"],"a")
        self.assertNotIn("private",str(out))
        self.assertFalse(out["global_fallback"])
        self.assertEqual(server.bcu_route("PotPlayer","media")["next"],"bcu_app_sessions")

    def test_duplicates_and_missing_session_never_use_default(self):
        def read(op,_):
            if op=="media.status":
                return dict(ok=True,apps=["cloudmusic.exe","cloudmusic.exe"],current="other.exe")
            return dict(ok=True,sessions=[dict(session=str(i),app="cloudmusic.exe",writable=True) for i in range(2)])
        r=diagnostics.sessions("cloudmusic",read)
        self.assertIsNone(r["target_session"])
        self.assertIsNone(r["media_source"])
        self.assertFalse(diagnostics.sessions("browser",read)["ok"])
        self.assertFalse(diagnostics.sessions("all",read)["ok"])
        self.assertEqual(diagnostics.sessions("PotPlayer",read)["media_reason"],"NO_EXACT_MEDIA_SOURCE")

    def test_partial_snapshot_is_not_a_unique_target(self):
        s=diagnostics.sessions("qq",lambda *_:dict(ok=True,skipped=1,sessions=[
            dict(session="one",app="QQ.exe",writable=True)]))
        self.assertEqual(s["audio_error"],"INCOMPLETE_AUDIO_INVENTORY")
        self.assertIsNone(s["target_session"])

    def test_app_names_and_window_ownership_are_not_fuzzy_aliases(self):
        for alias in ("ps.exe","ae.exe","Edge.exe"):
            self.w=desktop._Window(100,20,3,"stamp","NativePanel",alias)
            self.assertEqual(strategy.family(self.w),"win32")
        for process,request in (("chrome.exe","Edge"),("msedge.exe","Chrome")):
            self.w=desktop._Window(100,20,3,"stamp","Chrome_WidgetWin_1",process)
            self.assertEqual(server.bcu_route(request,"audio","binding")["error"],"BOUND_APP_MISMATCH")
            self.assertEqual(server.bcu_route(process,"audio","binding")["lookup"],process)
        self.w=desktop._Window(101,22,1,"start","EVERYTHING","Everything.exe")
        with patch.dict(os.environ,BCU_EVERYTHING_EXE=r"C:\Test\Everything.exe"):
            self.assertEqual(self.route("search")["next"],"bcu_everything_search")

    def test_viewport_and_packaged_routes_agree_with_their_backends(self):
        self.w=desktop._Window(100,20,3,"stamp","Chrome_WidgetWin_1","ReadingPanel.exe")
        self.assertEqual(self.route("inspect")["next"],"bcu_chromium_capabilities")
        self.assertEqual(self.route("scroll.down")["scroll_probe"],"bcu_viewport_capabilities")
        self.assertTrue(self.route("select")["audited_sample_only"])
        for exe,cls in (("Notepad.exe","Notepad"),("electron.exe","Chrome_WidgetWin_1"),
                        ("Offline.exe","Qt6QWindowIcon"),("msedge.exe","Chrome_WidgetWin_1")):
            self.w=desktop._Window(100,20,3,"stamp",cls,exe)
            self.assertFalse(self.route("viewport.scroll")["ok"])
            self.assertEqual(live._dispatch_locked(self.w,"viewport.scroll",{})["error"],"USE_APP_SPECIFIC_ROUTE")

    def test_approved_component_never_overrides_read_only_product(self):
        with patch.object(live.widgets,"widget_action") as invoked:
            for exe,cls in (("WINWORD.exe","OpusApp"),("msedge.exe","Chrome_WidgetWin_1"),
                            ("Helper.exe","Tao Thread Event Target"),("Teams.exe","Host")):
                self.w=desktop._Window(100,20,3,"stamp",cls,exe)
                self.assertEqual(live._dispatch_locked(self.w,"widget.invoke",{})["error"],"USE_APP_SPECIFIC_ROUTE")
            invoked.assert_not_called()
