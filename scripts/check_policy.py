"""Verify effective startup policy using only discovery and validation calls."""
import asyncio
import json
import os
from pathlib import Path
import sys
import tomllib
sys.path.insert(0,str(Path(__file__).resolve().parent))
from bcu_profile import read_service

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def verify():
    home = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
    cfg=read_service(home)
    if not cfg["env"].get("BCU_PROFILE") and Path(cfg["command"])!=Path(sys.executable):
        raise ValueError("Unexpected standalone interpreter")
    params = StdioServerParameters(command=cfg["command"], args=cfg["args"], env=cfg["env"])
    async with stdio_client(params) as streams:
        async with ClientSession(*streams) as client:
            await client.initialize()

            async def call(name, **args):
                result = await client.call_tool("bcu_" + name, args)
                return json.loads(result.content[0].text)

            caps = await call("capabilities")
            expected = sorted(filter(None, cfg["env"]["BCU_ALLOW_ACTIONS"].split(",")))
            if caps["enabled_writes"] != expected or caps["global_input"]:
                raise RuntimeError("Policy discrepancy")
            actions = sorted(filter(None, cfg["env"].get("BCU_WINDOW_ACTIONS", "").split(",")))
            if caps["enabled_window_actions"] != actions:
                raise RuntimeError("Window actions mismatch")
            print("Window actions:", actions)
            if cfg["env"].get("BCU_PROFILE")=="plugin":
                if (caps["profile"]!="plugin" or caps["direct_text_requires_ime"] or
                        set(caps["enabled_writes"]).intersection({"wifi.connect","brightness.set"})
                        or caps["arbitrary_window_writes"]):
                    raise RuntimeError("Unexpected plugin policy")
                print("Profile and version:",caps["profile"],caps["version"])
                print("Declared rule counts:",caps["declared_rule_counts"])
                print("Direct text requires IME:",caps["direct_text_requires_ime"])
                print("App configuration:",{k:v for k,v in caps.items() if k.endswith("_configured")})
                if caps["editor_configured"]:
                    raise RuntimeError("Unexpected daily editor route")
            if cfg["env"].get("BCU_VSCODE_MANUAL_ONLY") == "1":
                vs = await call("vscode_snapshot")
                if vs.get("mode") == "live":
                    raise RuntimeError("Unexpected automatic sharing")
                print("Manual VS Code publication:", vs.get("status", "unavailable"))
            if caps["snapshot_enabled"] != (cfg["env"]["BCU_CAPTURE"] == "1"):
                raise RuntimeError("Capture setting mismatch")
            if not caps["snapshot_enabled"]:
                for method in ("printwindow", "wgc"):
                    r = await call("snapshot", binding="invalid-no-window", backend=method)
                    if r.get("error") != "CAPTURE_DISABLED":
                        raise RuntimeError("Capture gate failed")
            for action, fields in {
                "media.pause": {}, "volume.set": {"percent": 1},
                "brightness.set": {"monitor": "ddc:" + "a" * 24, "percent": 1},
                "input.set": {"pid": 1, "hwnd": 1, "layout": "00000409"},
                "wifi.connect": {"profile": "test", "interface": "00000000-0000-0000-0000-000000000000"}
            }.items():
                if action=="input.set" and action in expected:
                    state=await call("system_read",action="input.list")
                    if state.get("layouts"):
                        fields["layout"]=state["layouts"][0]
                r = await call("system_preview", action=action, params=fields)
                if action=="input.set" and action in expected and r.get("available") is False:
                    if "plan" in r or r.get("reason") not in ("GLOBAL_LAYOUT_MODE","LAYOUT_UNAVAILABLE"):
                        raise RuntimeError("Unexpected per-window layout policy")
                    print("Input permission enabled; no per-window plan:",r["reason"])
                    continue
                if not r["ok"] or ("plan" in r) != (action in expected):
                    raise RuntimeError("Preview policy failed: " + action)
            print("Capture enabled:", caps["snapshot_enabled"])
            print("Write allowlist:", expected)
            if "--readiness" in sys.argv:
                # Only counts and readiness flags leave the process. Do not log
                # device names, network identifiers, media titles or volume.
                features=(await call("readiness", feature="all"))["features"]
                for name,item in features.items():
                    print(name, item["state"], item["counts"], item["reasons"],
                          item.get("permitted_candidates",[]))
                volume=await call("system_read",action="volume.get")
                audio=await call("system_read",action="audio.sessions")
                print("Audio query OK:", bool(volume.get("ok")), bool(audio.get("ok")),
                      "number of sessions:",len(audio.get("sessions",[])))
            print("Passed. No changes submitted.")


if __name__ == "__main__":
    asyncio.run(asyncio.wait_for(verify(), 90 if "--readiness" in sys.argv else 30))
