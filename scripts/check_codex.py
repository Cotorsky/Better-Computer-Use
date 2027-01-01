"""Discover BCU via an isolated Codex app-server, without creating a thread."""
import json
import os
from pathlib import Path
from queue import Queue
import shutil
import subprocess
import tempfile
from threading import Thread
import time
import tomllib


def discover(config):
    if set(tomllib.loads(config)["mcp_servers"]) != {"bcu"}:
        raise ValueError("Expected only bcu")
    cli = shutil.which("codex.exe")
    if not cli:
        raise RuntimeError("codex.exe not on PATH")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        (Path(folder) / "config.toml").write_text(config, encoding="utf8")
        env = dict(os.environ, CODEX_HOME=folder)
        proc = subprocess.Popen([cli, "app-server"], env=env, cwd=folder,
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
        q = Queue()
        def reader():
            for line in proc.stdout:
                q.put(json.loads(line))
            q.put(None)

        def send(message):
            proc.stdin.write(json.dumps(message).encode("ascii") + b"\n")
            proc.stdin.flush()

        def request(i, method, params):
            send({"method": method, "params": params, "id": i})
            deadline = time.monotonic() + 40
            while time.monotonic() < deadline:
                response = q.get(timeout=max(0, deadline-time.monotonic()))
                if response is None:
                    raise RuntimeError("Codex app-server stopped")
                if response.get("id") == i:
                    if "error" in response:
                        raise RuntimeError(str(response["error"].get("code")))
                    return response["result"]
            raise TimeoutError(method)

        Thread(target=reader, daemon=True).start()
        try:
            request(1, "initialize", {"clientInfo": {"name": "bcu_check", "version": "0.2.0"},
                                      "capabilities": {"experimentalApi": True}})
            send({"method": "initialized", "params": {}})
            result = request(2, "mcpServerStatus/list", {"serverName": "bcu", "detail":"toolsAndAuthOnly"})
            entry = next((x for x in result["data"] if x["name"] == "bcu"), None)
            if not entry or not entry["tools"]:
                raise RuntimeError("BCU unavailable to Codex")
            tools = sorted(entry["tools"])
            print("Codex discovered", len(tools), "tools", tools)
            if not {"bcu_snapshot", "bcu_excel_create", "bcu_blender_location", "bcu_system_preview",
                    "bcu_uia_tree", "bcu_explorer_status", "bcu_window_preview", "bcu_window_apply",
                    "bcu_vscode_diagnostics","bcu_explorer_tabs","bcu_control_capabilities",
                    "bcu_psd_inspect","bcu_readiness","bcu_workbench_status",
                    "bcu_workbench_cancel","bcu_workbench_submit"} <= set(tools):
                raise RuntimeError("Incomplete tool set")
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


if __name__ == "__main__":
    import sys
    if "--registered" in sys.argv:
        home = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
        cfg = tomllib.loads((home / "config.toml").read_text("utf-8-sig"))["mcp_servers"]["bcu"]
        lines = ["[mcp_servers.bcu]", "command = " + json.dumps(cfg["command"], ensure_ascii=False),
                 "args = " + json.dumps(cfg["args"]), "[mcp_servers.bcu.env]"]
        lines.extend(k + " = " + json.dumps(v, ensure_ascii=False) for k, v in cfg["env"].items())
        discover("\n".join(lines))
    else:
        from check_install import example
        discover(example())
