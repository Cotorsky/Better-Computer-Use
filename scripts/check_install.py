"""Run from an installed environment. No profile changes and no desktop reads."""
from importlib.metadata import version
import os
from pathlib import Path
import sys
import tomllib
from bcu.server import bcu_capabilities, bcu_system_preview, bcu_route

def example():
    python = Path(sys.executable)
    if "'" in str(python):
        raise ValueError("Use a Python path without single quotes for this literal TOML sample")
    return f"""[mcp_servers.bcu]
command = '{python}'
args = ["-I", "-m", "bcu.server"]

[mcp_servers.bcu.env]
BCU_ALLOW_ACTIONS = ""
BCU_CAPTURE = "0"
BCU_COMFY_ROOT = ""
BCU_EXCEL_ROOT = ""
BCU_BLENDER_EXE = ""
BCU_BLENDER_ROOT = ""
BCU_VSCODE_SNAPSHOT = ""
BCU_WINDOW_ACTIONS = ""
BCU_VSCODE_EXE = ""
BCU_CONTROL_RULES = ""
BCU_WIDGET_RULES = ""
BCU_QT_RULES = ""
BCU_WPF_RULES = ""
BCU_ELECTRON_RULES = ""
BCU_VIEWPORT_RULES = ""
BCU_RICH_RULES = ""
BCU_OWNER_RULES = ""
BCU_CHROMIUM_RULES = ""
BCU_EVERYTHING_EXE = ""
BCU_EDITOR_EXE = ""
BCU_PSD_ROOT = ""
BCU_VSCODE_MANUAL_ONLY = "1"
"""

if __name__ == "__main__":
    if os.name != "nt":
        sys.exit("Windows required")
    print("BCU", version("better-computer-use"), "MCP", version("mcp"))
    if not bcu_route("browser").get("interface") or not bcu_capabilities()["system_reads"]:
        sys.exit("Missing routes")
    preview = bcu_system_preview("volume.set", {"percent": 20})
    if not preview.get("ok") or preview["preview"]["mode"] != "preview":
        sys.exit("Preview failed")
    config = example()
    tomllib.loads(config)
    print("Local imports and dry run OK. Example config only, no files changed.\n")
    print(config)
