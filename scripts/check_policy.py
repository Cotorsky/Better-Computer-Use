"""Verify effective startup policy using only discovery and validation calls."""
import asyncio
import json
import os
from pathlib import Path
import sys
import tomllib

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def verify():
    home = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
    cfg = tomllib.loads((home / "config.toml").read_text("utf-8-sig"))["mcp_servers"]["bcu"]
    if (cfg["args"] != ["-I", "-m", "bcu.server"] or
            Path(cfg["command"]) != Path(sys.executable) or not cfg.get("enabled", True)):
        raise ValueError("Unexpected registration. Run with the registered interpreter.")
    params = StdioServerParameters(command=sys.executable, args=cfg["args"], env=cfg["env"])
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
                r = await call("system_preview", action=action, params=fields)
                if not r["ok"] or ("plan" in r) != (action in expected):
                    raise RuntimeError("Preview policy failed: " + action)
            print("Capture enabled:", caps["snapshot_enabled"])
            print("Write allowlist:", expected)
            print("Passed. No changes submitted.")


if __name__ == "__main__":
    asyncio.run(asyncio.wait_for(verify(), 30))
