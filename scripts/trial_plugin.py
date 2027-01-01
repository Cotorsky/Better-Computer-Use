"""Install over a synthetic legacy profile, then verify the actual cached service."""
import os
import subprocess
import sys
from pathlib import Path
import tempfile
import tomllib

from install_plugin import migrate, ROOT, command, ID, MARKET, NAME, shutil, SYSTEM, WINDOW_ACTIONS
from register import config_text
from bcu_profile import read_service
from restore_legacy import restore


def main():
    with tempfile.TemporaryDirectory(prefix="bcu-upgrade-",ignore_cleanup_errors=True) as tmp:
        root=Path(tmp).resolve()
        os.environ["CODEX_HOME"]=str(root)
        original = '[features]\n# keep this entry\n'
        (root/"config.toml").write_bytes((original+config_text(sys.executable,root/"sample-directory",audio=True,windows=True)).encode("utf8"))
        shutil.copytree(ROOT/"skills"/NAME,root/"skills"/NAME)
        migrate(True,{"BCU_CAPTURE":"1","BCU_ALLOW_ACTIONS":SYSTEM,"BCU_WINDOW_ACTIONS":WINDOW_ACTIONS})
        cfg=read_service(root)
        assert cfg["env"]["BCU_CAPTURE"]=="1"
        assert (root/"config.toml").read_text().find("mcp_servers.bcu")==-1
        assert not (root/"skills"/NAME).exists()
        if "--sample" in sys.argv:
            subprocess.run([cfg["command"],"-I","-B",str(ROOT/"scripts/verify_installed.py")],
                           cwd=root,env=os.environ,timeout=75,check=True)
        command(root,"remove",ID)
        if any(p["pluginId"]==ID for p in command(root,"list","-m",MARKET)["installed"]):
            raise RuntimeError("Uninstall left a registered plugin")
        command(root,"marketplace","remove",MARKET)
        print("Test installation and marketplace removed")
        # Preserve unrelated changes made after the original migration.
        with (root/"config.toml").open("a",encoding="utf8") as stream:
            stream.write('\n[test_preserved_entry]\nvalue=127\n')
        archive, = (root/"backups").glob("bcu-plugin-*")
        restore(archive.name, True)
        check = tomllib.loads((root/"config.toml").read_text(encoding="utf8"))
        assert check["test_preserved_entry"]["value"]==127
        assert read_service(root)["env"]["BCU_CAPTURE"]=="0"
        assert (root/"skills"/NAME/"SKILL.md").read_bytes()==(ROOT/"skills"/NAME/"SKILL.md").read_bytes()
        print("Selective restoration verified")


if __name__=="__main__":
    main()
