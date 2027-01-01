"""The target must exist before the MCP client starts. No screen access."""
import asyncio
import json
import unittest
import os
import sys
from bcu import scroll
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


def verified_background_observation(out):
    """Moving the user's focus elsewhere is allowed. Every notification must be accounted for."""
    stats=out["concurrency"]
    return (stats["blocked_by"] is None and stats["samples"] > 0
            and stats["target_foreground_events"] == stats["target_focus_events"] == 0
            and stats["target_thread_changes"] == stats["unknown_events"] == stats["list_item_events"] == 0
            and stats["events_seen"] == stats["external_foreground_events"]+stats["external_focus_events"]
            and 0 <= out["foreground_changes_seen"] <= stats["external_foreground_events"]
            and 0 <= out["focus_changes_seen"] <= stats["external_focus_events"])


class ObservationChecks(unittest.TestCase):
    def test_only_fully_attributed_external_events_are_safe(self):
        stats=dict(blocked_by=None,samples=3,target_foreground_events=0,target_focus_events=0,
                   target_thread_changes=0,unknown_events=0,list_item_events=0,events_seen=3,
                   external_foreground_events=1,external_focus_events=2)
        out=dict(foreground_changes_seen=1,focus_changes_seen=2,concurrency=stats)
        self.assertTrue(verified_background_observation(out))
        for key in ("target_foreground_events","target_focus_events","target_thread_changes",
                    "unknown_events","list_item_events","events_seen","blocked_by"):
            self.assertFalse(verified_background_observation({**out,"concurrency":{**stats,key:1}}))
        self.assertFalse(verified_background_observation({**out,"foreground_changes_seen":2}))
        self.assertFalse(verified_background_observation({**out,"focus_changes_seen":3}))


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
                        assert verified_background_observation(p["preview"]),p["preview"]
                        out = await call("window_apply", plan=p["plan"])
                        assert out.get("verified") and out["after"] == expected, out
                        assert verified_background_observation(out),out
                        assert not (await call("window_apply", plan=p["plan"]))["ok"]
            finally:
                await call("release", binding=key)


class TransportWindow(unittest.TestCase):
    @unittest.skipUnless(os.getenv("BCU_TEST_BOUND")=="1", "Isolated native controls only")
    def test_full_path(self):
        with scroll._fixture() as sample:
            asyncio.run(asyncio.wait_for(run(sample), timeout=22))
