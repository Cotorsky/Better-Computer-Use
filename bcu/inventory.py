"""Local inventory reduced to public application IDs. No startup polling or file writes."""
from __future__ import annotations

from collections import Counter,defaultdict
import json
import os
from pathlib import Path
import re
import subprocess

from . import catalog, desktop
from .policy import denied

_SOURCES=("registry","packages","shortcuts")
_INSTALL_TAGS={catalog.normalize(alias):p.key for p in catalog.PROFILES for alias in (p.label,*p.names)}
_VERSION=re.compile(r"(?i)\s+(?:v(?:ersion)?\s*)?\d+(?:[\d.+-]*\d)?(?:\s*\((?:x64|x86|64.bit|32.bit)\))?$")


def _match_package(name):
    clean=_VERSION.sub("",name.strip())
    clean=re.sub(r"(?i)\s*(?:\((?:64.bit|x64|32.bit|x86)\)|-\s*(?:64|32)\s*bit)$","",clean)
    return _INSTALL_TAGS.get(catalog.normalize(clean))


def _summarize(data, windows, include_installed):
    expected=("processes",)+(_SOURCES if include_installed else ())
    if type(data) is not dict or "processes" not in data:
        return denied("INVENTORY_UNAVAILABLE")
    observed=defaultdict(set)
    for source in expected:
        raw=data.get(source,[])
        if type(raw) is not list or len(raw)>4096:
            return denied("INVENTORY_LIMIT")
        for name in raw:
            if type(name) is not str or len(name)>512:
                continue
            key=(catalog.IMAGE_MAP.get(name.casefold()) if source=="processes" else _match_package(name))
            if key:
                observed[key].add(source)
    candidates=Counter()
    helpers=Counter()
    desktop_aliases=set()
    for row in windows:
        p=catalog.from_process(row["executable"],row.get("pid"))
        if row["executable"].casefold()=="chatgpt.exe":
            desktop_aliases.add(p.key if p else "unverified_host")
        if not p:
            continue
        observed[p.key].add("window")
        if (row.get("helper") or row["class_name"] in catalog.HELPER_CLASSES or
                p.key=="explorer" and row["class_name"]!="CabinetWClass"):
            helpers[p.key]+=1
        else:
            candidates[p.key]+=1
    if desktop_aliases and "chatgpt" not in desktop_aliases and "chatgpt" in observed:
        observed["chatgpt"].discard("processes")
        if not observed["chatgpt"]:
            del observed["chatgpt"]
    apps=[]
    for key,sources in observed.items():
        p=catalog.BY_ID[key]
        apps.append({"app":key,"display_name":p.label,"interface":"composer_only" if key=="codex" else p.family,
                 "running":bool(sources & {"processes","window"}),
                 "installed_evidence":sorted(sources.intersection(_SOURCES)),
                 "window_candidates":candidates[key],"helper_windows":helpers[key],
                 "next":"bcu_list_windows" if candidates[key] else "bcu_route"})
    apps.sort(key=lambda a:(not a["window_candidates"],not a["running"],a["app"]))
    return {"ok":True,"read_only":True,"apps":apps,"catalog_size":len(catalog.PROFILES),
            "matched":len(apps),"include_installed":include_installed,
            "unavailable_sources":[k for k in expected if k not in data],
            "at_source_limit":[k for k in expected if len(data.get(k,[]))==4096],
            "window_limit_reached":len(windows)==200,"grants_permissions":False}


def is_helper(hwnd,cls):
    if cls in catalog.HELPER_CLASSES:
        return True
    try:
        import win32gui
        if win32gui.IsIconic(hwnd):
            return False
        l,t,r,b=win32gui.GetWindowRect(hwnd)
        return min(r-l,b-t)<20
    except Exception:
        return True


def inventory(include_installed=False):
    if type(include_installed) is not bool:
        return denied("INVALID_ARGUMENT")
    if os.name!="nt":
        return denied("WINDOWS_REQUIRED")
    try:
        import win32api
        system=Path(win32api.GetSystemDirectory())
        script=Path(__file__).with_suffix(".ps1").read_text("ascii")
        env={k:v for k,v in os.environ.items() if k.casefold() not in ("psmodulepath","pythonpath")}
        run=subprocess.run([str(system/"WindowsPowerShell/v1.0/powershell.exe"),
                "-NoLogo","-NoProfile","-NonInteractive","-MTA","-Command",script],
                input=b"installed" if include_installed else b"running",env=env,capture_output=True,
                check=True,timeout=18,creationflags=subprocess.CREATE_NO_WINDOW)
        if len(run.stdout)>2*1024*1024:
            return denied("INVENTORY_LIMIT")
        data=json.loads(run.stdout.decode("utf-8-sig"))
        found=desktop.list_windows(200,False)
        if not found.get("ok"):
            return denied("WINDOW_CENSUS_UNAVAILABLE")
        for row in found["windows"]:
            row["helper"]=is_helper(row["hwnd"],row["class_name"])
        return _summarize(data,found["windows"],include_installed)
    except subprocess.TimeoutExpired:
        return denied("INVENTORY_TIMEOUT")
    except Exception:
        return denied("INVENTORY_UNAVAILABLE")
