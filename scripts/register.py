"""Install or remove only this project's named Codex configuration and Skill."""
import argparse
import datetime as dt
import hashlib
import json
import os
import re
from pathlib import Path
import shutil
import sys
import tempfile
import tomllib

ROOT = Path(__file__).resolve().parents[1]
NAME = "better-computer-use"
BEGIN = "# BEGIN Better Computer Use (managed)"
END = "# END Better Computer Use (managed)"
AUDIO = "volume.set,volume.mute,audio.set,audio.mute,media.play,media.pause,media.toggle,media.previous,media.next"
WINDOWS = "explorer.refresh,explorer.select,scroll.up,scroll.down"
CONTROLS = ("text.append,list.select,control.check,control.select,control.invoke,"
            "widget.append,widget.check,widget.invoke,widget.select,widget.scroll")


def config_text(python, workspace, audio=False, capture=False, blender="", windows=False, vscode=""):
    env = {
        "BCU_ALLOW_ACTIONS": AUDIO if audio else "",
        "BCU_CAPTURE": "1" if capture else "0",
        "BCU_EXCEL_ROOT": str(workspace / "Excel"),
        "BCU_COMFY_ROOT": str(workspace / "ComfyUI"),
        "BCU_BLENDER_ROOT": str(workspace / "Blender"),
        "BCU_BLENDER_EXE": blender,
        "BCU_VSCODE_SNAPSHOT": "",
        "BCU_VSCODE_EXE": vscode,
        "BCU_WINDOW_ACTIONS": WINDOWS if windows else "",
    }
    def quote(value):
        return json.dumps(str(value), ensure_ascii=False)
    lines = [BEGIN, "[mcp_servers.bcu]", "command = " + quote(python),
             'args = ["-I", "-m", "bcu.server"]', "startup_timeout_sec = 30",
             "tool_timeout_sec = 90", "[mcp_servers.bcu.env]"]
    lines.extend(k + " = " + quote(v) for k, v in env.items())
    return "\n\n" + "\n".join(lines + [END, ""])


def change(raw, block, remove):
    current = tomllib.loads(raw.decode("utf-8-sig"))
    existing = current.get("mcp_servers", {}).get("bcu")
    if remove:
        start = raw.find(("\n\n" + BEGIN + "\n").encode())
        if start < 0 or raw.count(BEGIN.encode()) != 1 or raw.count(END.encode()) != 1:
            raise ValueError("No unique managed registration")
        finish = raw.index((END + "\n").encode(), start) + len(END) + 1
        updated = raw[:start] + raw[finish:]
        if existing is None:
            raise ValueError("Missing bcu table")
        del current["mcp_servers"]["bcu"]
        if not current["mcp_servers"]:
            current.pop("mcp_servers")
    else:
        if current.get("plugins",{}).get(NAME+"@bcu-local",{}).get("enabled"):
            raise ValueError("The installed BCU plugin already provides the service")
        if existing is not None or BEGIN.encode() in raw:
            raise ValueError("Existing registration preserved")
        updated = raw + block.encode()
        current.setdefault("mcp_servers", {})["bcu"] = tomllib.loads(block)["mcp_servers"]["bcu"]
    new = tomllib.loads(updated.decode("utf-8-sig"))
    if remove and new.get("mcp_servers") == {}:
        new.pop("mcp_servers")
    if new != current:
        raise ValueError("Unrelated configuration changed")
    return updated


def upgrade(raw, windows, vscode):
    """Extend a managed registration without rewriting any existing setting."""
    text = raw.decode("utf-8-sig")
    cfg = tomllib.loads(text)
    server = cfg["mcp_servers"]["bcu"]
    if (text.count(BEGIN) != 1 or text.count(END) != 1 or
            server["args"] != ["-I", "-m", "bcu.server"] or
            Path(server["command"]) != Path(sys.executable)):
        raise ValueError("Expected an existing managed BCU install")
    additions = {}
    if windows:
        additions["BCU_WINDOW_ACTIONS"] = WINDOWS
    if vscode:
        additions["BCU_VSCODE_EXE"] = vscode
    lines = []
    for k, v in additions.items():
        if k in server["env"]:
            if server["env"][k] != v:
                raise ValueError("Existing preference preserved: " + k)
            continue
        lines.append(k + " = " + json.dumps(v, ensure_ascii=False) + "\n")
        server["env"][k] = v
    out = raw.replace(END.encode(), ("".join(lines) + END).encode())
    if tomllib.loads(out.decode("utf-8-sig")) != cfg:
        raise ValueError("Unexpected configuration difference")
    return out


def extend(raw, directory=None, manual=None, psd=False):
    """Limit changes to explicit BCU keys. Never add permission to system or screen tools."""
    before = tomllib.loads(raw.decode("utf-8-sig"))
    managed = before["mcp_servers"]["bcu"]
    env = managed["env"]
    if (raw.count(BEGIN.encode()) != 1 or raw.count(END.encode()) != 1
            or Path(managed["command"]) != Path(sys.executable)):
        raise ValueError("Not a managed registration for this Python")
    start = raw.index(BEGIN.encode())
    end = raw.index(END.encode(), start)
    text = raw[start:end].decode("utf8")
    additions = {}
    if directory:
        current = env.get("BCU_WINDOW_ACTIONS", "")
        additions["BCU_WINDOW_ACTIONS"] = ",".join(dict.fromkeys(
            a for a in (current+","+CONTROLS).split(",") if a))
        additions["BCU_CONTROL_RULES"] = str(directory/"control.json")
        additions["BCU_WIDGET_RULES"] = str(directory/"widgets.json")
    if psd:
        additions["BCU_PSD_ROOT"] = str(ROOT / "workspace" / "Photoshop")
    if manual:
        additions.update(BCU_VSCODE_SNAPSHOT=str(manual),BCU_VSCODE_MANUAL_ONLY="1")
    for k,v in additions.items():
        if env.get(k)==v:
            continue
        updated = k+" = "+json.dumps(v,ensure_ascii=False)
        if k in env:
            if k!="BCU_WINDOW_ACTIONS" and env[k]:
                raise ValueError("Preserve prior user setting: "+k)
            text,n=re.subn("(?m)^"+k+r"[ \t]*=[^\r\n]*$",lambda _:updated,text)
            if n!=1:
                raise ValueError("Unexpected key layout")
        else:
            text+=updated+"\n"
        env[k]=v
    out=raw[:start]+text.encode("utf8")+raw[end:]
    if tomllib.loads(out.decode("utf-8-sig"))!=before:
        raise ValueError("Other settings changed")
    return out


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--apply", action="store_true")
    p.add_argument("--remove", action="store_true")
    p.add_argument("--audio", action="store_true")
    p.add_argument("--capture", action="store_true")
    p.add_argument("--blender", default="")
    p.add_argument("--vscode", default="")
    p.add_argument("--windows", action="store_true")
    p.add_argument("--upgrade", action="store_true")
    p.add_argument("--controls", action="store_true")
    p.add_argument("--manual-status", action="store_true")
    p.add_argument("--psd", action="store_true")
    args = p.parse_args()
    if args.upgrade and (args.remove or args.audio or args.capture or args.blender):
        sys.exit("Upgrade preserves existing permissions and paths")
    if args.remove and (args.controls or args.manual_status or args.psd):
        sys.exit("Remove and extend are mutually exclusive")
    if args.vscode and (Path(args.vscode).name.lower() != "code.exe" or
                        not Path(args.vscode).is_absolute() or not Path(args.vscode).is_file()):
        sys.exit("Use a trusted absolute Microsoft VS Code executable path")
    home = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")).resolve(strict=True)
    config = home / "config.toml"
    src = ROOT / "skills" / NAME
    dst = home / "skills" / NAME
    if config.is_symlink() or dst.is_symlink() or (not args.remove and not args.upgrade and dst.exists()):
        sys.exit("Existing Skill or link preserved")
    raw = config.read_bytes()
    workspace = ROOT / "workspace"
    block = config_text(sys.executable, workspace, args.audio, args.capture, args.blender,
                        args.windows, args.vscode)
    if args.upgrade:
        updated = upgrade(raw, args.windows, args.vscode)
        block = "Managed upgrade. Existing preferences preserved. Window actions: " + (
            WINDOWS if args.windows else "unchanged")
    else:
        updated = change(raw, block, args.remove)
    if args.controls or args.manual_status or args.psd:
        directory = home / "bcu-rules" if args.controls else None
        manual=(Path(os.environ["APPDATA"]) / "Code/User/globalStorage" /
                "better-computer-use.better-computer-use-status/status.json") if args.manual_status else None
        updated = extend(updated, directory, manual, args.psd)
        print("New control actions", CONTROLS if directory else "unchanged")
        print("Manual status file", manual if manual else "unchanged")
    if not args.remove:
        from bcu import server
        if not callable(server.bcu_excel_create) or sys.prefix == sys.base_prefix:
            sys.exit("Use the installed project virtual environment")
        if args.blender and not Path(args.blender).is_file():
            sys.exit("Missing blender.exe")
        print(block)
    if not args.apply:
        print("Preview only")
        return
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    backup = home / "backups" / ("bcu-" + stamp)
    backup.mkdir(parents=True)
    shutil.copy2(config, backup / "config.toml")
    if (backup / "config.toml").read_bytes() != raw:
        sys.exit("Config changed during backup")
    print("Backup", backup)
    if not args.remove:
        for name in ("Excel", "ComfyUI", "Blender", "Photoshop"):
            (workspace / name).mkdir(parents=True, exist_ok=True)
    if args.controls:
        directory.mkdir(parents=True, exist_ok=True)
        for name,content in [("control.json",{"version":1,"rules":[]}),("widgets.json",{"apps":[]})]:
            target=directory/name
            if target.exists():
                continue
            with target.open("x",encoding="utf8") as f:
                json.dump(content,f)
    fd, candidate = tempfile.mkstemp(dir=home, prefix="bcu-", suffix=".tmp")
    moved = archived = False
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(updated)
        if args.remove:
            if dst.exists():
                dst.rename(backup / NAME)
                moved = True
        else:
            staged = backup / "staged"
            shutil.copytree(src, staged)
            dst.parent.mkdir(exist_ok=True)
            if args.upgrade and dst.exists():
                dst.rename(backup / NAME)
                archived = True
            staged.rename(dst)
            moved = True
        if config.read_bytes() != raw:
            raise RuntimeError("Concurrent configuration edit")
        os.replace(candidate, config)
    except Exception:
        if moved:
            if args.remove:
                (backup / NAME).rename(dst)
            else:
                dst.rename(backup / "failed-install")
        if archived:
            (backup / NAME).rename(dst)
        raise
    finally:
        Path(candidate).unlink(missing_ok=True)
    if config.read_bytes() != updated:
        sys.exit("Configuration changed after installation. Check backup.")
    print("Verified", hashlib.sha256(updated).hexdigest())


if __name__ == "__main__":
    main()
