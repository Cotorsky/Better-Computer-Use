"""Check installed Codex plugins and their MCP discovery without creating a chat."""
from pathlib import Path
import ast
import os
import json
import subprocess
import shutil
from bcu_profile import ID, NAME, VERSION, read_service, home_dir, cache_dir
import threading
from queue import Queue
import time

def inspect(home):
    read_service(home)
    env={**os.environ, "CODEX_HOME":str(home)}
    proc = subprocess.Popen([shutil.which("codex.exe"),"app-server"],cwd=home,
        env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    q=Queue()
    def read():
        for line in proc.stdout:
            try: q.put(json.loads(line))
            except ValueError: continue
        q.put(None)
    threading.Thread(target=read,daemon=True).start()
    def send(d):
        proc.stdin.write(json.dumps(d).encode("ascii")+b"\n")
        proc.stdin.flush()
    def request(i,method,params):
        send(dict(id=i,method=method,params=params))
        until=time.monotonic()+50
        while time.monotonic()<until:
            r=q.get(timeout=max(.01,until-time.monotonic()))
            if r is None: raise RuntimeError("App-server exited")
            if r.get("id")==i:
                if "error" in r: raise RuntimeError(str(r["error"])[:256])
                return r["result"]
        raise TimeoutError(method)
    try:
        request(1,"initialize",{"clientInfo":{"name":"bcu_validator","version":VERSION},
                              "capabilities":{"experimentalApi":True}})
        send({"method":"initialized","params":{}})
        plugins=request(2,"plugin/installed",{})
        skills=request(3,"skills/list",{"cwds":[str(home)],"forceReload":True})
        data=request(4,"mcpServerStatus/list",{"serverName":"bcu","detail":"toolsAndAuthOnly"})
        found=[p for market in plugins["marketplaces"] for p in market.get("plugins",[]) if p["id"]==ID]
        visible=[s for row in skills["data"] for s in row["skills"]
                 if s["name"].split(":")[-1]==NAME and s.get("enabled",True)]
        services=[s for s in data["data"] if s["name"]=="bcu"]
        if len(found)!=1 or not found[0].get("installed") or not found[0].get("enabled"):
            raise RuntimeError("Expected one installed active BCU plugin")
        if found[0].get("localVersion")!=VERSION:
            raise RuntimeError("Installed plugin version mismatch")
        if len(visible)!=1 or visible[0].get("pluginId")!=ID:
            raise RuntimeError("Expected one active plugin-owned skill")
        if len(services)!=1:
            raise RuntimeError("BCU MCP duplicate or missing")
        tools=sorted(services[0].get("tools",{}))
        module=cache_dir(home)/"runtime/Lib/site-packages/bcu/server.py"
        source_names={n.name for n in ast.parse(module.read_text(encoding="utf8")).body
                      if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) and n.name.startswith("bcu_")}
        if set(tools)!=source_names:
            raise RuntimeError("Plugin tool list does not match the packaged service")
        if not {"bcu_bind","bcu_snapshot","bcu_window_preview","bcu_system_apply",
                "bcu_control_capabilities","bcu_workbench_submit","bcu_explorer_tabs",
                "bcu_readiness","bcu_vscode_snapshot","bcu_text_preview","bcu_window_support",
                "bcu_editor_status","bcu_qt_capabilities","bcu_wpf_capabilities","bcu_electron_capabilities",
                "bcu_window_diagnose","bcu_app_inventory","bcu_app_sessions","bcu_rich_status",
                "bcu_rich_find","bcu_chromium_capabilities","bcu_everything_search",
                "bcu_viewport_capabilities","bcu_media_status","bcu_media_preview","bcu_panel_map",
                "bcu_codex_status","bcu_codex_draft_preview","bcu_codex_submit_preview"}<=set(tools):
            raise RuntimeError("Missing registered tools")
        return {"plugin":ID,"version":VERSION,"skills":[s["name"] for s in visible],
                "mcp":"bcu","tools":tools,"tool_count":len(tools)}
    finally:
        proc.stdin.close()
        try: proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


if __name__=="__main__":
    print(json.dumps(inspect(home_dir()),ensure_ascii=True))
