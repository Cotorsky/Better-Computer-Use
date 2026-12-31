"""Optional live checks. Only prints aggregate results and never applies a plan."""
import asyncio
import json
import sys
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def probe():
    process = StdioServerParameters(command=sys.executable, args=["-I", "-m", "bcu.server"],
                                    env={"BCU_ALLOW_ACTIONS": "", "BCU_CAPTURE": "0"})
    async with stdio_client(process) as streams:
        async with ClientSession(*streams) as client:
            await client.initialize()
            tools = await client.list_tools()
            print("MCP tools:", len(tools.tools))
            for name, key in [("volume.get", None), ("audio.sessions", "sessions"), ("media.status", "apps"),
                              ("brightness.list", "monitors"), ("input.list", "layouts"),
                              ("wifi.list", "interfaces")]:
                out = await client.call_tool("bcu_system_read", {"action": name})
                response = json.loads(out.content[0].text)
                if response.get("ok"):
                    print(name, "OK", len(response[key]) if key else "")
                else:
                    print(name, "UNAVAILABLE", response.get("error"))
            out = await client.call_tool("bcu_list_windows", {"limit": 1})
            result = json.loads(out.content[0].text)
            print("Window enumeration:", result["ok"], "sample count:", len(result.get("windows", [])))


if __name__ == "__main__":
    asyncio.run(asyncio.wait_for(probe(), 150))
