"""Install or remove only this project's named Codex configuration and Skill."""
import argparse
import datetime as dt
import hashlib
import json
import os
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
    args = p.parse_args()
    if args.upgrade and (args.remove or args.audio or args.capture or args.blender):
        sys.exit("Upgrade preserves existing permissions and paths")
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
        for name in ("Excel", "ComfyUI", "Blender"):
            (workspace / name).mkdir(parents=True, exist_ok=True)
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
