"""Resolve the active BCU service from either the plugin or a legacy entry."""
import json
import os
from pathlib import Path
import tomllib

ID = "better-computer-use@bcu-local"
NAME, MARKET = ID.split("@")
VERSION = "1.0.0"
PREVIOUS = "0.5.0"
HOME_NAME = "bcu-local-marketplace"


def home_dir():
    return Path(os.environ.get("CODEX_HOME",Path.home()/".codex"))


def cache_dir(home, version=VERSION):
    return home / "plugins" / "cache" / MARKET / NAME / version


def read_service(home=None):
    home = Path(home or home_dir())
    cfg=tomllib.loads((home/"config.toml").read_text(encoding="utf-8-sig"))
    primary=cfg.get("plugins",{}).get(ID,{})
    old=cfg.get("mcp_servers",{}).get("bcu")
    if primary.get("enabled"):
        if old and old.get("enabled",True):
            raise ValueError("Duplicate BCU registrations")
        root=cache_dir(home)
        if not root.exists() and cache_dir(home,PREVIOUS).is_dir():
            root=cache_dir(home,PREVIOUS)
        data=json.loads((root/".mcp.json").read_bytes())["mcpServers"]["bcu"]
        expected=root/"runtime/Scripts/python.exe"
        if (Path(data["command"])!=expected or data["args"]!=["-I","-B","-m","bcu.server"]
                or not expected.is_file()):
            raise ValueError("Unexpected packaged interpreter")
        return data
    if old and old.get("enabled",True):
        return old
    raise ValueError("No enabled BCU service")
