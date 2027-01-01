import os
import unittest
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor
from bcu import desktop, live, server, strategy


class PlansTest(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.p = live.WindowPlans(lambda: self.now)
        self.w = desktop._Window(100, 20, 3, "start", "CabinetWClass", "explorer.exe")
        self.calls = []

        def dispatch(w, action, params, guard=None):
            self.calls.append((w, action, params, guard))
            if guard:
                return {"ok": True, "guard": "private"}
            return {"ok": True, "state_token": "private"}

        for p in (patch.dict(os.environ, BCU_WINDOW_ACTIONS="explorer.refresh,explorer.select"),
                  patch.object(live, "_dispatch", side_effect=dispatch),
                  patch.object(desktop, "_with_binding", side_effect=lambda key, fn: fn(self.w))):
            p.start()
            self.addCleanup(p.stop)

    def plan(self):
        return self.p.preview("key", "explorer.refresh", {})["plan"]

    def test_invalid_options(self):
        for action, params in [("explorer.select", {"item":"../bad"}), ("explorer.select", {}),
                               ("explorer.refresh", {"apply":True}), ("send_keys", {}),
                               ("scroll.up", {"child_hwnd":True}), ("scroll.down", {"child_hwnd":1,"lines":11})]:
            self.assertFalse(self.p.preview("key", action, params)["ok"])
        self.assertFalse(self.calls)

    def test_disabled_text_never_reads_control(self):
        result=self.p.preview("key","text.append",{"child_hwnd":2,"text":"中文"})
        self.assertEqual(result["error"],"ACTION_DISABLED")
        self.assertFalse(self.calls)

    def test_rule_template_never_produces_a_plan(self):
        with patch.dict(os.environ,BCU_WINDOW_ACTIONS="control.invoke"), patch.object(
                live,"_dispatch",return_value={"ok": True, "authorized":False, "guard":None}):
            r=self.p.preview("key","control.invoke",{"child_hwnd":15})
            self.assertNotIn("plan",r)
            self.assertFalse(r["enabled"])

    def test_explorer_tab_is_bound_to_preview(self):
        key=self.p.preview("key","explorer.refresh",{"tab_id":202})["plan"]
        self.assertTrue(self.p.apply(key)["ok"])
        self.assertEqual(self.calls[-1][2]["tab_id"],202)
        self.assertFalse(self.p.preview("key","explorer.refresh",{"tab_id":False})["ok"])

    def test_disabled(self):
        os.environ["BCU_WINDOW_ACTIONS"] = "*"
        response = self.p.preview("key", "explorer.refresh", {})
        self.assertFalse(response["enabled"])
        self.assertNotIn("plan", response)
        self.assertNotIn("private", str(response))

    def test_preview_replaced(self):
        key = self.plan()
        next_key = self.plan()
        self.assertFalse(self.p.apply(key)["ok"])
        self.assertNotIn("private", str(self.p.apply(next_key)))

    def test_revoke_and_expire(self):
        key = self.plan()
        self.now = 30
        self.assertFalse(self.p.apply(key)["ok"])
        key = self.plan()
        os.environ["BCU_WINDOW_ACTIONS"] = ""
        self.assertFalse(self.p.apply(key)["ok"])

    def test_one_execution(self):
        args = {"item": "sample.txt"}
        key = self.p.preview("key", "explorer.select", args)["plan"]
        args["item"] = "other.txt"
        with ThreadPoolExecutor(5) as pool:
            results = list(pool.map(self.p.apply, [key] * 8))
        self.assertEqual(sum(x["ok"] for x in results), 1)
        self.assertEqual(self.calls[-1][2]["item"], "sample.txt")
        self.assertEqual(self.calls[-1][-1], "private")

    def test_routes(self):
        self.assertEqual(server.bcu_route(binding="key", goal="refresh")["next"], "bcu_explorer_status")
        self.assertEqual(server.bcu_route("edge", binding="key", goal="refresh")["error"], "BOUND_APP_MISMATCH")
        self.assertEqual(server.bcu_route("system", "audio")["action"], "audio.sessions")
        self.assertEqual(server.bcu_route("AfterFX.exe", "live")["next"], "host_handoff")
        with patch.dict(os.environ, BCU_VSCODE_EXE=""):
            self.assertEqual(server.bcu_route("vscode", "diagnose")["error"], "ADAPTER_DISABLED")
        self.assertFalse(server.bcu_route("excel", "live")["ok"])

    def test_no_generic_candidate_fallback(self):
        self.w = desktop._Window(100, 20, 3, "start", "Example", "Example.exe")
        with patch.object(desktop, "_children", return_value={"ok": True, "controls":[],"truncated":False}):
            self.assertFalse(strategy.recommend("all", "scroll.down", "key")["ok"])
        self.assertFalse(self.calls)

    def test_ambiguous_view_is_never_selected_from_visibility(self):
        with patch("bcu.explorer.explorer_action", return_value={
                "ok": False, "error":"AMBIGUOUS_OR_UNSUPPORTED_TABS"}) as call, patch.object(
                    live, "_topology", return_value={"tab_containers":2, "actionable":False}):
            result = live.status("key")
            self.assertFalse(result["ok"])
            self.assertEqual(result["tab_containers"], 2)
            self.assertFalse(result["actionable"])
            call.assert_called_once_with(100, 20)
