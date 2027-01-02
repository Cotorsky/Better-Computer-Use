"""Assemble and install a local Windows Codex plugin using the official CLI."""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import re
import stat
import shutil
import subprocess
import sys
import tempfile
import tomllib

from bcu_profile import HOME_NAME, NAME, ID, MARKET, VERSION, SUPPORTED, cache_dir, home_dir, read_service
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
              "BCU_ELECTRON_RULES":"electron.json", "BCU_RICH_RULES":"rich.json",
              "BCU_OWNER_RULES":"owner.json", "BCU_CHROMIUM_RULES":"chromium.json",
              "BCU_VIEWPORT_RULES":"viewport.json"}
OPTIONAL = ("chromium.append,chromium.expand,chromium.scroll,chromium.select,rich.append,rich.select,"
            "owner.scroll,owner.select,owner.reveal,owner.expand,owner.collapse,"
            "editor.scroll,editor.select,editor.append,viewport.scroll,"
            "codex.fill,codex.append,codex.edit,codex.delete,codex.submit")
PATH_KEYS = frozenset((*ENV_PATHS,*RULE_FILES,"BCU_EDITOR_EXE","BCU_EVERYTHING_EXE"))
POLICY_KEYS = PATH_KEYS | {"BCU_WINDOW_ACTIONS","BCU_ALLOW_ACTIONS","BCU_CAPTURE"}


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


def _local_absolute(value):
    """Reject network, device, stream and traversal syntax before doing any file I/O."""
    if type(value) is not str or not value or not value.isprintable():
        return False
    win=PureWindowsPath(value)
    if win.drive or os.name=="nt":
        if not win.is_absolute() or not re.fullmatch("[a-zA-Z]:",win.drive):
            return False
    elif not Path(value).is_absolute():
        return False
    if any(part==".." or part.endswith(("."," ")) or set(part)&set('*?:"<>|')
           for part in win.parts[1:]):
        return False
    return not (os.path.isreserved(value) if hasattr(os.path,"isreserved") else win.is_reserved())


def preferences(home, existing, overrides=None):
    """A fresh install has no capture or writes. Upgrades keep the previous grants exactly."""
    if overrides is not None and (type(overrides) is not dict or not set(overrides)<=POLICY_KEYS):
        raise ValueError("Unknown policy keys")
    env={k:existing.get(k,"") for k in ENV_PATHS}
    env["BCU_CAPTURE"]=existing.get("BCU_CAPTURE","0")
    env["BCU_ALLOW_ACTIONS"]=existing.get("BCU_ALLOW_ACTIONS","")
    env["BCU_WINDOW_ACTIONS"]=existing.get("BCU_WINDOW_ACTIONS","")
    for k in ("BCU_EDITOR_EXE","BCU_EVERYTHING_EXE"):
        if k in existing:
            env[k]=existing[k]
    env["BCU_VSCODE_MANUAL_ONLY"]="1"
    env["BCU_PROFILE"]="plugin"
    for key,filename in RULE_FILES.items():
        env[key]=existing.get(key,str(home/"bcu-rules"/filename))
    env.update(overrides or {})
    if any(type(v) is not str or "\0" in v or "\n" in v or "\r" in v for v in env.values()):
        raise ValueError("Expected literal single-line string settings")
    if env["BCU_CAPTURE"] not in ("0","1"):
        raise ValueError("BCU_CAPTURE must be 0 or 1")
    for k,allowed in (("BCU_WINDOW_ACTIONS",WINDOW_ACTIONS+","+OPTIONAL),
                      ("BCU_ALLOW_ACTIONS",SYSTEM+",brightness.set,wifi.connect")):
        requested=env[k].split(",") if env[k] else []
        if len(requested)!=len(set(requested)) or not set(requested)<=set(allowed.split(",")):
            raise ValueError("Invalid or duplicate actions in "+k)
    for k in PATH_KEYS:
        value=env.get(k)
        if value and not _local_absolute(value):
            raise ValueError("Expected an absolute local path for "+k)
    return env


def runtime(destination):
    """Copy the dedicated venv runtime and dependencies. Never copy credentials or projects."""
    original=ROOT/".venv"
    python=original/"Scripts/python.exe"
    if Path(sys.executable)!=python or sys.prefix==sys.base_prefix:
        raise RuntimeError("Run with .venv/Scripts/python.exe")
    lib=original/"Lib/site-packages"
    if set(p.name for p in lib.glob("*.pth"))-{"distutils-precedence.pth"}!={"pywin32.pth"}:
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
                                   "distutils-precedence.pth",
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
    from build_vsix import build, verify
    vsix_name,vsix_bytes=build()
    verify(vsix_bytes,vsix_bytes)
    (folder/vsix_name).write_bytes(vsix_bytes)
    shutil.copytree(ROOT/"examples",folder/"examples",ignore=shutil.ignore_patterns("*.local.*","*.private.*"))
    for name in ("LICENSE","SECURITY.md","CHANGELOG.md","CONTRIBUTING.md","README.en.md"):
        if (ROOT/name).is_file():
            shutil.copy2(ROOT/name,folder/name)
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
    if folder.resolve()!=folder.absolute():
        raise RuntimeError("Linked package root")
    actual=set()
    for base,dirs,files in os.walk(folder,followlinks=False):
        for name in [*dirs,*files]:
            item=Path(base)/name
            entry=item.lstat()
            if (stat.S_ISLNK(entry.st_mode) or
                    getattr(entry,"st_file_attributes",0) & getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",0)):
                raise RuntimeError("Unexpected package link")
        for name in files:
            item=Path(base)/name
            actual.add(item.relative_to(folder).as_posix())
    if "contents.json" not in actual:
        raise RuntimeError("Missing package index")
    index=json.loads((folder/"contents.json").read_bytes())
    if not isinstance(index,dict) or not {".mcp.json",".codex-plugin/plugin.json"}<=index.keys():
        raise RuntimeError("Missing package index")
    for extra in actual-set(index)-{"contents.json"}:
        path=Path(extra)
        cache=re.fullmatch(r"(.+)\.cpython-\d{2,4}(?:\.opt-[12])?\.pyc",path.name)
        if (path.parent.name=="__pycache__" and cache and
                (path.parent.parent/(cache[1]+".py")).as_posix() in index):
            continue
        raise RuntimeError("Unindexed file in plugin: "+extra)
    for name,digest in index.items():
        file=folder/name
        if (Path(name).is_absolute() or ".." in Path(name).parts or ":" in name or
                not file.is_file() or file.is_symlink() or hashlib.sha256(file.read_bytes()).hexdigest()!=digest):
            raise RuntimeError("Copy mismatch: "+name)
    return len(index)


def registration(home,source,registered=False):
    if not registered:
        added=command(home,"marketplace","add",str(source))
        if added.get("marketplaceName")!=MARKET:
            raise RuntimeError("Unexpected marketplace")
    installed=command(home,"add",ID)
    if (installed.get("pluginId")!=ID or installed.get("version")!=VERSION
            or Path(installed["installedPath"]).resolve()!=cache_dir(home).resolve()):
        raise RuntimeError("Unexpected plugin path or version")
    if (cache_dir(home)/"contents.json").read_bytes()!=(source/"plugins"/NAME/"contents.json").read_bytes():
        raise RuntimeError("CLI cache differs from local package")
    return verify_files(cache_dir(home))


def rehearsal():
    with tempfile.TemporaryDirectory(prefix="bcu-rehearsal-",ignore_cleanup_errors=True) as tmp:
        home=Path(tmp)
        source=home/HOME_NAME
        prepare(source,home,preferences(home,{}))
        files=registration(home,source)
        result=inspect(home)
        print(json.dumps(dict(copied_files=files,**result),ensure_ascii=True))
        command(home,"remove",ID)
        installed=command(home,"list","-m",MARKET)
        if any(p["pluginId"]==ID for p in installed["installed"]):
            raise RuntimeError("Uninstall left a registered plugin")
        print("Temporary uninstall verified")


def _check_service_policy(service):
    allowed={"command","args","env","startup_timeout_sec","tool_timeout_sec","enabled"}
    if (not isinstance(service,dict) or service.get("enabled",True) is not True or
            not set(service)<=allowed or type(service.get("env")) is not dict or
            not set(service["env"])<=POLICY_KEYS | {"BCU_VSCODE_MANUAL_ONLY","BCU_PROFILE"}):
        raise ValueError("Disabled or custom MCP service preserved. Review its restrictions first.")


def _legacy(raw):
    config=tomllib.loads(raw.decode("utf-8-sig"))
    if ID in config.get("plugins",{}) or MARKET in config.get("marketplaces",{}):
        raise ValueError("Existing BCU plugin preserved")
    old=config["mcp_servers"]["bcu"]
    _check_service_policy(old)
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


def _verify_rollback_config(original,config):
    """Never move the files behind a live registration after concurrent edits."""
    try:
        current=config.read_bytes()
        if _same_unrelated(original,current):
            return current
    except (OSError,ValueError,UnicodeError):
        pass
    raise RuntimeError("Concurrent Codex settings change. Preserved the current registration, "
                       "package files and backup for inspection. No rollback was attempted.")


def ensure_rules(home,env,trusted=None):
    """Only create previously missing empty rule files in the managed directory."""
    directory=home/"bcu-rules"
    if directory.resolve()!=directory:
        raise ValueError("Unexpected linked rule directory")
    for key in RULE_FILES:
        if not env.get(key):
            continue
        path=Path(env[key])
        if path.parent!=directory:
            if not path.is_file():
                raise ValueError("Missing external rule file: "+key)
            continue
        if path.resolve()!=path or path.name!=RULE_FILES[key]:
            raise ValueError("Unexpected rule file: "+key)
        empty={"apps":[]} if key=="BCU_WIDGET_RULES" else {"version":1,"rules":[]}
        if path.exists() and not (trusted or {}).get(key):
            if (not path.is_file() or path.stat().st_nlink!=1 or path.stat().st_size>65536 or
                    json.loads(path.read_text(encoding="utf-8-sig"))!=empty):
                raise ValueError("Refusing to activate a previously unconfigured rule file: "+key)
        if not path.exists():
            directory.mkdir(exist_ok=True)
            with path.open("x",encoding="utf8") as stream:
                json.dump(empty,stream)


def migrate(apply=False,overrides=None):
    home=home_dir().resolve(strict=True)
    config=home/"config.toml"
    original=config.read_bytes()
    _,old=_legacy(original)
    env=preferences(home,old,overrides)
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
    ensure_rules(home,env,{**old,**(overrides or {})})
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
        current=_verify_rollback_config(original,config)
        if current!=original:
            write_config(config,original,current)
        if archived and not legacy.exists():
            (backup/NAME).rename(legacy)
        for created,label in ((cache_dir(home),"failed-cache"),(source,"failed-marketplace")):
            if created.exists() and created.resolve().is_relative_to(home):
                created.rename(backup/label)
        raise


def existing_install(home,cfg):
    """Accept only this installer's previous or current local plugin and its intact cache."""
    root=home/HOME_NAME
    market=cfg.get("marketplaces",{}).get(MARKET,{})
    entry=cfg.get("plugins",{}).get(ID,{})
    if (not entry.get("enabled") or market.get("source_type")!="local" or
            Path(market.get("source","").removeprefix("\\\\?\\")).resolve()!=root or
            root.resolve()!=root or "bcu" in cfg.get("mcp_servers",{})):
        raise ValueError("Existing plugin or marketplace is not a managed active local installation")
    package=root/"plugins"/NAME
    manifest=json.loads((package/".codex-plugin/plugin.json").read_bytes())
    version=manifest["version"]
    if manifest["name"]!=NAME or version not in SUPPORTED:
        raise ValueError("Unknown version or origin")
    cache=cache_dir(home,version)
    if (package.resolve()!=package or cache.resolve()!=cache or
            (package/"contents.json").read_bytes()!=(cache/"contents.json").read_bytes()):
        raise ValueError("Unmanaged package or local manifest changes")
    verify_files(package)
    verify_files(cache)
    current=read_service(home)
    _check_service_policy(current)
    if Path(current["command"])!=cache/"runtime/Scripts/python.exe":
        raise ValueError("Installed runtime mismatch")
    return version,current["env"]


def deploy(apply=False,overrides=None,*,refresh=False):
    home=home_dir().resolve(strict=True)
    config=home/"config.toml"
    if config.resolve()!=config or (home/"backups").resolve()!=home/"backups":
        raise RuntimeError("Unexpected configuration link")
    original=config.read_bytes() if config.exists() else b""
    base=tomllib.loads(original.decode("utf-8-sig"))
    if refresh and (overrides is not None or "bcu" in base.get("mcp_servers",{})):
        raise ValueError("A same-version refresh cannot change policy or migrate another service")
    if "bcu" in base.get("mcp_servers",{}):
        return migrate(apply,overrides)
    source=home/HOME_NAME
    previous=None
    old={}
    if ID in base.get("plugins",{}) or MARKET in base.get("marketplaces",{}):
        previous,old=existing_install(home,base)
    elif source.exists() or any(cache_dir(home,v).exists() for v in SUPPORTED):
        raise RuntimeError("Unregistered BCU files found. Preserve and inspect them before installing.")
    if (home/"skills"/NAME).exists():
        raise RuntimeError("Standalone skill without managed service found")
    env=preferences(home,old,overrides)
    if refresh and (previous!=VERSION or env!=old):
        raise ValueError("Refresh requires a managed installation of this version with identical policy")
    if refresh:
        print("Rebuild this managed version with its existing permissions",flush=True)
    print("Version",previous or "fresh","->",VERSION,flush=True)
    print("Capture",env["BCU_CAPTURE"],"system",env["BCU_ALLOW_ACTIONS"],"windows",env["BCU_WINDOW_ACTIONS"])
    if not apply:
        print("Preview only. No files changed.")
        return
    if previous==VERSION and env==old and not refresh:
        print(json.dumps(inspect(home),ensure_ascii=True))
        print("Unchanged managed installation verified")
        return
    backup=home/"backups"/("bcu-upgrade-"+dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f"))
    backup.mkdir(parents=True)
    print("Backup",backup,flush=True)
    (backup/"config.toml").write_bytes(original)
    if not config.exists():
        config.touch(exist_ok=False)
    ensure_rules(home,env,{**old,**(overrides or {})})
    pending=backup/"pending"
    prepared=prepare(pending,home,env)
    verify_files(prepared)
    if config.read_bytes()!=original:
        raise RuntimeError("Concurrent Codex configuration edit before upgrade")
    if previous:
        # Check the source again immediately before the rename. All destinations
        # are fixed children of this installation's own backup directory.
        if existing_install(home,base)!=(previous,old):
            raise RuntimeError("Concurrent change to existing BCU installation")
        source.rename(backup/"marketplace")
    swapped=False
    try:
        pending.rename(source)
        swapped=True
        count=registration(home,source,registered=bool(previous))
        if read_service(home)["env"]!=env or not _same_unrelated(original,config.read_bytes()):
            raise RuntimeError("User settings preservation failed")
        result=inspect(home)
        print(json.dumps(dict(files=count,previous=previous,**result),ensure_ascii=True))
    except BaseException as failure:
        _verify_rollback_config(original,config)
        if swapped and source.exists() and source.resolve()==source:
            source.rename(backup/"failed-marketplace")
        if previous:
            (backup/"marketplace").rename(source)
            if swapped:
                restored=command(home,"add",ID)
                if restored.get("version")!=previous:
                    raise RuntimeError("Recovery needs the saved marketplace and config backup") from failure
                verify_files(cache_dir(home,previous))
        elif cache_dir(home).exists() and cache_dir(home).resolve()==cache_dir(home):
            cache_dir(home).rename(backup/"failed-cache")
        current=_verify_rollback_config(original,config)
        if current!=original:
            write_config(config,original,current)
        raise


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rehearse",action="store_true")
    parser.add_argument("--apply",action="store_true")
    parser.add_argument("--refresh",action="store_true",
                        help="Rebuild the managed current version only. Keeps policy and backup checks.")
    parser.add_argument("--policy",type=Path,help="Local JSON overrides. Omit to keep existing permissions.")
    args=parser.parse_args()
    if args.rehearse:
        rehearsal()
    else:
        policy=None
        if args.policy is not None:
            if not _local_absolute(str(args.policy.absolute())):
                sys.exit("Expected a local JSON file")
            if args.policy.stat().st_size>65536:
                sys.exit("Policy file too large")
            policy=json.loads(args.policy.read_text(encoding="utf-8-sig"))
            if type(policy) is not dict:
                sys.exit("Expected a JSON object")
        deploy(args.apply,policy,refresh=args.refresh)
