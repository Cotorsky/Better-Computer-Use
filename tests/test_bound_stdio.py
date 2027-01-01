"""The target must exist before the MCP client starts. No screen access."""
import asyncio
import json
import unittest
import os
import sys
from bcu import scroll
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def run(sample):
    args = StdioServerParameters(command=sys.executable, args=["-m", "bcu.server"],
                                 env={"BCU_CAPTURE":"0", "BCU_ALLOW_ACTIONS":"",
                                      "BCU_WINDOW_ACTIONS":"scroll.up,scroll.down"})
    async with stdio_client(args) as streams:
        async with ClientSession(*streams) as client:
            await client.initialize()

            async def call(name, **fields):
                r = await client.call_tool("bcu_" + name, fields)
                return json.loads(r.content[0].text)

            key = (await call("bind", **sample))["binding"]
            try:
                route = await call("route", binding=key, goal="scroll.down")
                assert len(route["candidate_hwnds"]) == 2, route
                assert route["next"] == "bcu_inspect_controls"
                tree = await call("uia_tree", binding=key)
                assert tree["ok"] and tree["nodes"], tree
                for node in tree["nodes"]:
                    assert not ({"text","name","value"} & node.keys())
                for target in route["candidate_hwnds"]:
                    for action, expected in (("scroll.down", 4), ("scroll.up", 0)):
                        p = await call("window_preview", binding=key, action=action,
                                       params={"child_hwnd":target, "lines":4})
                        assert p.get("plan") and "guard" not in p["preview"], p
                        out = await call("window_apply", plan=p["plan"])
                        assert out.get("verified") and out["after"] == expected, out
                        assert out["foreground_changes_seen"] == out["focus_changes_seen"] == 0
                        assert not (await call("window_apply", plan=p["plan"]))["ok"]
            finally:
                await call("release", binding=key)


class TransportWindow(unittest.TestCase):
    @unittest.skipUnless(os.getenv("BCU_TEST_BOUND")=="1", "Isolated native controls only")
    def test_full_path(self):
        with scroll._fixture() as sample:
            asyncio.run(asyncio.wait_for(run(sample), timeout=22))
