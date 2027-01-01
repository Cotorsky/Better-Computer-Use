"""Assemble and install a local Windows Codex plugin using the official CLI."""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import tomllib

from bcu_profile import HOME_NAME, NAME, ID, MARKET, VERSION, cache_dir, home_dir, read_service
from register import change, AUDIO, WINDOWS, CONTROLS
from check_plugin import inspect

ROOT = Path(__file__).resolve().parents[1]
ENV_PATHS = ("BCU_EXCEL_ROOT","BCU_COMFY_ROOT","BCU_BLENDER_ROOT","BCU_BLENDER_EXE",
             "BCU_PSD_ROOT","BCU_VSCODE_EXE","BCU_VSCODE_SNAPSHOT")
SYSTEM = AUDIO + ",input.set"
WINDOW_ACTIONS = ",".join((
    WINDOWS, CONTROLS, "report.reveal",
    "qt.append,qt.check,qt.select,qt.scroll",
    "wpf.append,wpf.check,wpf.select,wpf.scroll",
    "electron.append,electron.scroll",
))
RULE_FILES = {"BCU_CONTROL_RULES":"control.json", "BCU_WIDGET_RULES":"widgets.json",
              "BCU_QT_RULES":"qt.json", "BCU_WPF_RULES":"wpf.json",
              "BCU_ELECTRON_RULES":"electron.json"}


def write_json(file, data):
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps(data,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")


def write_config(path, data, expected):
    fd, name = tempfile.mkstemp(prefix="bcu-", suffix=".tmp",dir=path.parent)
    try:
        with os.fdopen(fd,"wb") as stream:
            stream.write(data)
        if path.read_bytes()!=expected:
            raise RuntimeError("Concurrent configuration edit. No replacement made.")
        os.replace(name,path)
    finally:
        Path(name).unlink(missing_ok=True)


def command(home, *args):
    res=subprocess.run([shutil.which("codex.exe"),"plugin",*args,"--json"],cwd=home,
                       env={**os.environ,"CODEX_HOME":str(home)},capture_output=True,timeout=90,
                       creationflags=subprocess.CREATE_NO_WINDOW)
    if res.returncode:
        raise RuntimeError(f"Codex plugin {args[0]} failed: "+res.stderr.decode("utf8","replace")[-600:])
    return json.loads(res.stdout)


def preferences(home, existing, active):
    env={k:str(existing.get(k,"")) for k in ENV_PATHS}
    env["BCU_CAPTURE"]="1" if active else "0"
    env["BCU_ALLOW_ACTIONS"]=SYSTEM if active else ""
    env["BCU_WINDOW_ACTIONS"]=WINDOW_ACTIONS if active else ""
    env["BCU_VSCODE_MANUAL_ONLY"]="1"
    env["BCU_PROFILE"]="plugin"
    for key,filename in RULE_FILES.items():
        env[key]=existing.get(key) or str(home/"bcu-rules"/filename)
    return env


def runtime(destination):
    """Copy the dedicated venv runtime and dependencies. Never copy credentials or projects."""
    original=ROOT/".venv"
    python=original/"Scripts/python.exe"
    if Path(sys.executable)!=python or sys.prefix==sys.base_prefix:
        raise RuntimeError("Run with .venv/Scripts/python.exe")
    lib=original/"Lib/site-packages"
    if set(p.name for p in lib.glob("*.pth"))!={"pywin32.pth"}:
        raise RuntimeError("Unexpected .pth file. Rebuild a clean project virtual environment.")
    if any((lib/p).exists() for p in ("sitecustomize.py","usercustomize.py")):
        raise RuntimeError("Unexpected startup customizations")
    destination.mkdir(parents=True)
    (destination/"Scripts").mkdir()
    for name in ("python.exe","pythonw.exe"):
        shutil.copy2(original/"Scripts"/name,destination/"Scripts"/name)
    (destination/"pyvenv.cfg").write_text(
        "home = "+str(Path(sys._base_executable).parent)+"\ninclude-system-site-packages = false\n"
        +"version = "+sys.version.split()[0]+"\n",encoding="utf8")
    target=destination/"Lib/site-packages"
    ignored=shutil.ignore_patterns("__pycache__","*.pyc","*.pyo","pip","pip-*.dist-info",
                                   ".env","direct_url.json","*.log","*.chm","demos","Demos","demo",
                                   "test","tests","bcu","better_computer_use-*.dist-info")
    shutil.copytree(lib,target,ignore=ignored)
    shutil.copytree(ROOT/"bcu",target/"bcu",ignore=shutil.ignore_patterns("__pycache__","*.pyc"))
    (target/"better_computer_use_metadata.txt").write_text(VERSION+"\n",encoding="ascii")


def prepare(source,home,env):
    if source.exists():
        raise RuntimeError("Existing marketplace directory preserved: "+str(source))
    folder=source/"plugins"/NAME
    source.mkdir(parents=True)
    marketplace=source/".agents/plugins/marketplace.json"
    marketplace.parent.mkdir(parents=True)
    shutil.copy2(ROOT/"plugin/marketplace.json",marketplace)
    shutil.copytree(ROOT/"plugin/.codex-plugin",folder/".codex-plugin")
    shutil.copytree(ROOT/"plugin/assets",folder/"assets")
    meta=json.loads((folder/".codex-plugin/plugin.json").read_bytes())
    if meta["name"]!=NAME or meta["version"]!=VERSION:
        raise ValueError("Plugin identity mismatch")
    shutil.copytree(ROOT/"skills",folder/"skills")
    shutil.copytree(ROOT/"docs",folder/"docs")
    shutil.copytree(ROOT/"providers",folder/"providers")
    (folder/"extensions/vscode").mkdir(parents=True)
    shutil.copy2(ROOT/"extensions/vscode/README.md",folder/"extensions/vscode/README.md")
    shutil.copy2(ROOT/"README.md",folder/"README.md")
    for file in ("workbench_ui.pyw","bcu_profile.py","check_policy.py","check_plugin.py","verify_installed.py"):
        (folder/"scripts").mkdir(exist_ok=True)
        shutil.copy2(ROOT/"scripts"/file,folder/"scripts"/file)
    vsix=ROOT/"dist/better-computer-use-status-0.4.0.vsix"
    if vsix.is_file():
        shutil.copy2(vsix,folder/vsix.name)
    runtime(folder/"runtime")
    spec=json.loads((ROOT/"plugin/mcp.template.json").read_bytes())
    server=spec["mcpServers"]["bcu"]
    server["command"]=str(cache_dir(home)/"runtime/Scripts/python.exe")
    server["env"]=env
    write_json(folder/".mcp.json",spec)
    index={p.relative_to(folder).as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
           for p in folder.rglob("*") if p.is_file()}
    write_json(folder/"contents.json",index)
    return folder


def verify_files(folder):
    index=json.loads((folder/"contents.json").read_bytes())
    for name,digest in index.items():
        file=folder/name
        if not file.is_file() or hashlib.sha256(file.read_bytes()).hexdigest()!=digest:
            raise RuntimeError("Copy mismatch: "+name)
    return len(index)


def registration(home,source):
    registered=command(home,"marketplace","add",str(source))
    if registered.get("marketplaceName")!=MARKET:
        raise RuntimeError("Unexpected marketplace")
    installed=command(home,"add",ID)
    if (installed.get("pluginId")!=ID or installed.get("version")!=VERSION
            or Path(installed["installedPath"]).resolve()!=cache_dir(home).resolve()):
        raise RuntimeError("Unexpected plugin path or version")
    return verify_files(cache_dir(home))


def rehearsal():
    with tempfile.TemporaryDirectory(prefix="bcu-rehearsal-",ignore_cleanup_errors=True) as tmp:
        home=Path(tmp)
        source=home/HOME_NAME
        prepare(source,home,preferences(home,{},False))
        files=registration(home,source)
        result=inspect(home)
        print(json.dumps(dict(copied_files=files,**result),ensure_ascii=True))
        command(home,"remove",ID)
        installed=command(home,"list","-m",MARKET)
        if any(p["pluginId"]==ID for p in installed["installed"]):
            raise RuntimeError("Uninstall left a registered plugin")
        print("Temporary uninstall verified")


def _legacy(raw):
    config=tomllib.loads(raw.decode("utf-8-sig"))
    if ID in config.get("plugins",{}) or MARKET in config.get("marketplaces",{}):
        raise ValueError("Existing BCU plugin preserved")
    old=config["mcp_servers"]["bcu"]
    if (old["args"]!=["-I","-m","bcu.server"] or
            Path(old["command"])!=ROOT/".venv/Scripts/python.exe"):
        raise ValueError("Unrecognized legacy BCU registration")
    change(raw,"",True)
    return config,old["env"]


def _same_unrelated(previous,now):
    old=tomllib.loads(previous.decode("utf-8-sig"))
    new=tomllib.loads(now.decode("utf-8-sig"))
    for section,key in [("plugins",ID),("marketplaces",MARKET),("mcp_servers","bcu")]:
        for obj in (old,new):
            if section in obj:
                obj[section].pop(key,None)
                if not obj[section]:
                    del obj[section]
    return old==new


def migrate(apply=False):
    home=home_dir().resolve(strict=True)
    config=home/"config.toml"
    original=config.read_bytes()
    _,old=_legacy(original)
    env=preferences(home,old,True)
    source=home/HOME_NAME
    legacy=home/"skills"/NAME
    if config.is_symlink() or legacy.is_symlink() or source.exists() or cache_dir(home).exists():
        raise RuntimeError("Unmanaged plugin paths or links found")
    print("Policy",env["BCU_CAPTURE"],env["BCU_ALLOW_ACTIONS"],env["BCU_WINDOW_ACTIONS"])
    if not apply:
        print("Preview only. Daily profile untouched.")
        return
    backup=home/"backups"/("bcu-plugin-"+dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f"))
    backup.mkdir(parents=True)
    shutil.copy2(config,backup/"config.toml")
    if (backup/"config.toml").read_bytes()!=original:
        raise RuntimeError("Concurrent change during backup")
    print("Backup",backup,flush=True)
    for k in RULE_FILES:
        d = {"apps":[]} if k == "BCU_WIDGET_RULES" else {"version":1,"rules":[]}
        path=Path(env[k])
        if not path.exists():
            path.parent.mkdir(parents=True,exist_ok=True)
            with path.open("x",encoding="utf8") as stream:
                json.dump(d,stream)
    archived=False
    try:
        prepare(source,home,env)
        if config.read_bytes()!=original:
            raise RuntimeError("Configuration changed before registration")
        # The CLI can insert a new marketplace before the managed block's end
        # marker. Remove exactly the validated legacy block before its TOML edit.
        migrated=change(original,"",True)
        if legacy.exists():
            legacy.rename(backup/NAME)
            archived=True
        write_config(config,migrated,original)
        files=registration(home,source)
        if not _same_unrelated(original,config.read_bytes()):
            raise RuntimeError("Failed preservation check")
        if read_service(home)["env"]!=env:
            raise RuntimeError("Runtime preferences did not round-trip")
        result=inspect(home)
        print(json.dumps(dict(copied_files=files,**result),ensure_ascii=True))
    except BaseException:
        current=config.read_bytes()
        if _same_unrelated(original,current):
            write_config(config,original,current)
        if archived and not legacy.exists():
            (backup/NAME).rename(legacy)
        for created,label in ((cache_dir(home),"failed-cache"),(source,"failed-marketplace")):
            if created.exists() and created.resolve().is_relative_to(home):
                created.rename(backup/label)
        raise


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rehearse",action="store_true")
    parser.add_argument("--apply",action="store_true")
    args=parser.parse_args()
    if args.rehearse:
        rehearsal()
    else:
        migrate(args.apply)
