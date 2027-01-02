"""End-to-end test with the SDK, using a fresh local stdio process."""
import asyncio
import json
import tempfile
from pathlib import Path
import sys
import unittest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def check(folder):
    source = Path(folder) / "comfy.settings.json"
    source.write_text('{"Comfy.Theme":"test"}', encoding="utf8")
    args = StdioServerParameters(command=sys.executable, args=["-m", "bcu.server"],
                                 env={"BCU_ALLOW_ACTIONS": "", "BCU_WINDOW_ACTIONS": "", "BCU_CAPTURE": "0",
                                      "BCU_COMFY_ROOT": folder, "BCU_VSCODE_SNAPSHOT": ""})
    async with stdio_client(args) as (reader, writer):
        async with ClientSession(reader, writer) as client:
            await client.initialize()
            names = {t.name for t in (await client.list_tools()).tools}
            assert {"bcu_snapshot", "bcu_system_preview", "bcu_route", "bcu_workbench_submit",
                    "bcu_workbench_status","bcu_workbench_cancel","bcu_readiness","bcu_psd_inspect",
                    "bcu_control_capabilities","bcu_explorer_tabs","bcu_window_support",
                    "bcu_qt_capabilities","bcu_electron_capabilities","bcu_text_preview","bcu_editor_status",
                    "bcu_codex_status","bcu_codex_draft_preview","bcu_codex_submit_preview",
                    "bcu_panel_map","bcu_media_status","bcu_media_preview"} <= names

            async def call(name, **kwargs):
                out = await client.call_tool("bcu_" + name, kwargs)
                assert not getattr(out, "is_error", getattr(out, "isError", False)), name
                return json.loads(out.content[0].text)

            caps = await call("capabilities")
            assert not caps["enabled_writes"] and not caps["global_input"]
            assert not (await call("system_read", action="media.next"))["ok"]
            assert not (await call("system_apply", plan="invalid"))["ok"]
            assert not (await call("snapshot", binding="invalid"))["ok"]
            preview = await call("system_preview", action="volume.set", params={"percent": 25})
            assert preview["ok"] and "plan" not in preview
            assert (await call("system_read", action="capabilities"))["ok"]
            assert (await call("route", app="browser"))["mode"] == "host_handoff"
            assert len((await call("route", app="all"))["routes"]) == 51
            assert caps["version"]=="1.1.0" and not caps["discovery_grants_permissions"]
            assert len(names)==47 and len(caps["window_action_types"])==45
            assert not caps["codex_composer"]["submit_enabled"] and not caps["codex_composer"]["draft_actions"]
            assert not (await call("codex_status",binding="expired",thread_id="bad",thread_title="sample"))["ok"]
            assert not (await call("codex_draft_preview",binding="expired",thread_id="bad",thread_title="sample",operation="submit"))["ok"]
            assert not (await call("codex_submit_preview",binding="expired",thread_id="bad",thread_title="sample",expected_text="test"))["ok"]
            # Exercise JSON decoding as well as the Python permission check.
            dummy=dict(binding="never-bound",thread_id="11111111-1111-1111-1111-111111111111",
                       thread_title="Local example",expected_text="Example")
            assert (await call("codex_submit_preview",**dummy))["error"]=="EXPLICIT_SEND_REQUIRED"
            assert (await call("codex_submit_preview",**dummy,explicit_send=True))["error"]=="ACTION_DISABLED"
            for invalid in (1,0,"true","1","yes",None,[],{}):
                r=await client.call_tool("bcu_codex_submit_preview",dict(dummy,explicit_send=invalid))
                assert getattr(r,"is_error",getattr(r,"isError",False))
            assert not (await call("panel_map",binding="expired"))["ok"]
            assert not (await call("media_status",app="unknown"))["ok"]
            assert not (await call("media_preview",app="unknown",action="media.play"))["ok"]
            assert not (await call("rich_status",binding="expired",child_hwnd=1))["ok"]
            assert not (await call("rich_find",binding="expired",child_hwnd=1,rule="r",needle="synthetic"))["ok"]
            assert not (await call("chromium_capabilities",binding="expired"))["ok"]
            assert not (await call("viewport_capabilities",binding="expired"))["ok"]
            assert not (await call("window_diagnose",binding="expired"))["ok"]
            assert not (await call("everything_search",query="*"))["ok"]
            assert not (await call("app_sessions",app="unknown-app-name"))["ok"]
            assert (await call("route",app="QQ.exe"))["mode"]=="profile"
            assert not (await call("window_apply", plan="invalid"))["ok"]
            assert not (await call("window_preview", binding="expired",action="text.append",
                                   params={"child_hwnd":101,"text":"合成样本"}))["ok"]
            assert not (await call("control_capabilities",binding="expired"))["ok"]
            assert not (await call("window_support",binding="expired"))["ok"]
            for name in ("qt_capabilities","electron_capabilities","wpf_capabilities"):
                assert not (await call(name,binding="expired"))["ok"]
            assert not (await call("explorer_tabs",binding="expired"))["ok"]
            assert not (await call("psd_inspect",file="../x.psd"))["ok"]
            assert not (await call("readiness",feature="invalid"))["ok"]
            assert not (await call("workbench_submit",kind="shell",params={}))["ok"]
            assert (await call("workbench_status"))["jobs"] == []
            assert not (await call("workbench_cancel",job_id="none"))["ok"]
            assert not (await call("window_preview", binding="expired", action="explorer.refresh", params={}))["ok"]
            assert not (await call("explorer_status", binding="expired"))["ok"]
            assert (await call("excel_create", rows=[["001", 5]]))["exported"] is False
            assert not (await call("inspect_controls", binding="expired"))["ok"]
            assert not (await call("vscode_snapshot"))["ok"]
            assert not (await call("blender_inspect", file="../demo.blend"))["ok"]
            changes = {"/Comfy.Theme": "新主题"}
            preview = await call("comfy_json", source=source.name, changes=changes)
            export = await call("comfy_json", source=source.name, changes=changes,
                                destination="changed.json", expected_sha256=preview["source_sha256"])
            assert export["exported"] and export["output_sha256"] == preview["output_sha256"]
            assert json.loads((source.parent / "changed.json").read_text("utf8"))["Comfy.Theme"] == "新主题"
            assert source.read_text("utf8") == '{"Comfy.Theme":"test"}'
            assert not (await call("comfy_json", source="sample.json", changes={},
                                   destination="new.json"))["ok"]


class TransportTest(unittest.TestCase):
    def test_stdio(self):
        with tempfile.TemporaryDirectory() as folder:
            asyncio.run(asyncio.wait_for(check(folder), timeout=30))
