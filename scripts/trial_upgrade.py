"""Exercise the official plugin CLI in disposable homes. Never copy a real user's config."""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch

from bcu_profile import cache_dir, read_service, ID, VERSION, PREVIOUS, NAME, MARKET, HOME_NAME
from install_plugin import (prepare, preferences, deploy, command, write_json, verify_files,
                            ROOT, WINDOW_ACTIONS, SYSTEM)


@contextmanager
def profile():
    with tempfile.TemporaryDirectory(prefix="bcu-local-test-",ignore_cleanup_errors=True) as folder:
        home=Path(folder).resolve()
        with patch.dict(os.environ,CODEX_HOME=str(home)):
            (home/"config.toml").write_text('[features]\n# Keep this comment and unrelated settings\n',encoding="utf-8")
            yield home


def previous(home):
    # Simulate the previous directory and manifest contract with a synthetic policy.
    # No application is started from the old package and no personal paths are used.
    policy=preferences(home,{},{"BCU_WINDOW_ACTIONS":WINDOW_ACTIONS,"BCU_CAPTURE":"1",
                                "BCU_ALLOW_ACTIONS":SYSTEM})
    src=home/HOME_NAME
    p=prepare(src,home,policy)
    manifest=json.loads((p/".codex-plugin/plugin.json").read_bytes())
    manifest["version"]=PREVIOUS
    write_json(p/".codex-plugin/plugin.json",manifest)
    cfg=json.loads((p/".mcp.json").read_bytes())
    cfg["mcpServers"]["bcu"]["command"]=str(cache_dir(home,PREVIOUS)/"runtime/Scripts/python.exe")
    write_json(p/".mcp.json",cfg)
    index=json.loads((p/"contents.json").read_bytes())
    for key in (".mcp.json",".codex-plugin/plugin.json"):
        index[key]=hashlib.sha256((p/key).read_bytes()).hexdigest()
    write_json(p/"contents.json",index)
    command(home,"marketplace","add",str(src))
    assert command(home,"add",ID)["version"]==PREVIOUS
    assert read_service(home)["env"]==policy
    return policy


def remove(home):
    command(home,"remove",ID)
    command(home,"marketplace","remove",MARKET)


def main():
    with profile() as home:
        deploy(True)
        env=read_service(home)["env"]
        assert env["BCU_CAPTURE"]=="0" and not env["BCU_ALLOW_ACTIONS"] and not env["BCU_WINDOW_ACTIONS"]
        assert env["BCU_VSCODE_MANUAL_ONLY"]=="1"
        deploy(True,{"BCU_WINDOW_ACTIONS":"scroll.up,scroll.down"})
        assert read_service(home)["env"]["BCU_WINDOW_ACTIONS"]=="scroll.up,scroll.down"
        deploy(True)
        same=read_service(home)["env"]
        deploy(True,refresh=True)
        assert read_service(home)["env"]==same
        print("Same-version refresh with unchanged permissions OK")
        remove(home)
        print("Fresh defaults, explicit policy change, idempotent recheck and uninstall OK")
    with profile() as home:
        initial=previous(home)
        config=(home/"config.toml").read_bytes()
        with patch("install_plugin.inspect",side_effect=RuntimeError("expected rehearsal failure")):
            try:
                deploy(True)
            except RuntimeError as exc:
                if str(exc)!="expected rehearsal failure":
                    raise
            else:
                raise AssertionError("Missing rollback exercise")
        assert read_service(home)["env"]==initial
        assert (home/"config.toml").read_bytes()==config
        verify_files(cache_dir(home,PREVIOUS))
        print("Rollback after post-install failure OK",flush=True)
        deploy(True)
        updated=read_service(home)
        assert all(updated["env"][key]==v for key,v in initial.items())
        assert (home/"config.toml").read_bytes()==config
        assert Path(updated["command"])==cache_dir(home,VERSION)/"runtime/Scripts/python.exe"
        if "--sample" in sys.argv:
            subprocess.run([updated["command"],"-I","-B",str(ROOT/"scripts/verify_installed.py"),"--verify-upgrade-policy"],
                           cwd=home,timeout=80,check=True)
        remove(home)
        print("Prior profile upgrade, permissions and uninstall OK")


if __name__=="__main__":
    main()
