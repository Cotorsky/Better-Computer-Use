"""Restore only the archived managed BCU block and skill after a plugin uninstall."""
import argparse
import datetime as dt
from pathlib import Path
import re
import shutil
import tomllib

from bcu_profile import NAME, ID, MARKET, home_dir
from install_plugin import _legacy, write_config
from register import BEGIN, END, change


def merge(current, original):
    cfg=tomllib.loads(current.decode("utf-8-sig"))
    if (cfg.get("plugins",{}).get(ID,{}).get("enabled") or
            MARKET in cfg.get("marketplaces",{})):
        raise RuntimeError("Uninstall the plugin and local marketplace first")
    _legacy(original)
    start=original.index(("\n\n"+BEGIN+"\n").encode())
    end=original.index((END+"\n").encode(),start)+len(END)+1
    return change(current,original[start:end].decode("utf-8"),False)


def restore(name, apply=False):
    if not re.fullmatch(r"bcu-plugin-\d{8}-\d{6}-\d{6}",name):
        raise ValueError("Expected one migration backup name, not a path")
    home=home_dir().resolve(strict=True)
    archive=home/"backups"/name
    current=home/"config.toml"
    source=archive/NAME
    dest=home/"skills"/NAME
    if (archive.resolve(strict=True)!=archive or current.resolve(strict=True)!=current
            or dest.resolve()!=dest or dest.exists()
            or (archive/"config.toml").resolve(strict=True)!=archive/"config.toml"):
        raise RuntimeError("Unmanaged path, link or existing BCU skill")
    if source.exists():
        for item in (source,*source.rglob("*")):
            if item.resolve(strict=True)!=item:
                raise RuntimeError("Linked archive not supported")
    previous=current.read_bytes()
    updated=merge(previous,(archive/"config.toml").read_bytes())
    print("Restore managed BCU service. Restore skill:",source.exists())
    if not apply:
        print("Preview only")
        return
    new=home/"backups"/("bcu-before-restore-"+dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f"))
    new.mkdir()
    (new/"config.toml").write_bytes(previous)
    if source.exists():
        shutil.copytree(source,dest)
    try:
        write_config(current,updated,previous)
    except BaseException:
        if source.exists() and dest.exists():
            dest.rename(new/NAME)
        raise
    print("Restored from",archive.name)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("backup")
    parser.add_argument("--apply",action="store_true")
    args=parser.parse_args()
    restore(args.backup,args.apply)
