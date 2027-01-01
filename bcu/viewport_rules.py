"""Strong local executable and viewport identity. An archive is never opened."""

import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import re
import stat

from ._appfiles import configured_path, read_json_bytes
from .chromium_rules import browser_name
from .electron_native import _local, _unique
from .scroll import _Stop
from .text import _SENSITIVE
from .wpf_rules import wpf_class

VIEWPORT_ACTIONS = frozenset({"viewport.scroll"})
_FIELDS = {"rule","action","executable","exe_sha256","window_class","client","framework","role","selector"}
_ALIAS = re.compile("[A-Za-z][A-Za-z0-9_-]{0,47}")
DIGEST = re.compile("[0-9a-f]{64}")
ROLES = {"Chrome": {"Pane","Document","List","Group"}, "WPF": {"List","Pane","Group","Document"}}
_SHELL = {"powershell.exe","pwsh.exe","python.exe","pythonw.exe","cmd.exe","wscript.exe","cscript.exe"}
_BROWSER = re.compile(
    r"(?:googlechrome|chrome(?:proxy)?|chromium|microsoftedge|msedge|msedgeproxy|brave|"
    r"firefox|mozillafirefox|iexplore|internetexplorer|opera|operagx|vivaldi|safari|arc|"
    r"webviewhost|cefclient|waterfox|librewolf|thorium|yandex|zen)(?:exe)?")


def forbidden_name(name):
    name = name.casefold()
    key = re.sub("[^a-z0-9]", "", name)
    return (browser_name(name) or name in _SHELL or name in _SENSITIVE or "browser" in key
            or "webview" in key or "浏览器" in name or bool(_BROWSER.fullmatch(key))
            or key.startswith(("chrome","googlechrome","msedge","microsoftedge","chromium",
                               "mozillafirefox","firefox","opera","brave","vivaldi")))


def compatible(window_class, framework):
    return ((window_class=="Chrome_WidgetWin_1" and framework=="Chrome")
            or (wpf_class(window_class) and framework=="WPF"))


def candidate_host(window,backend):
    """Cheap admission check shared by discovery and dispatch. Never an authorization."""
    if backend not in ("win32","chromium","wpf") or forbidden_name(window.executable):
        return False
    return compatible(window.class_name,"Chrome") or compatible(window.class_name,"WPF")


def valid_viewport(action, params):
    return (type(action) is str and action in VIEWPORT_ACTIONS and type(params) is dict
            and set(params)=={"rule","lines"} and type(params["rule"]) is str
            and bool(_ALIAS.fullmatch(params["rule"])) and type(params["lines"]) is int
            and params["lines"] in (-1,1))


def parse_rules(raw):
    doc = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique)
    if (type(doc) is not dict or set(doc)!={"version","rules"} or type(doc["version"]) is not int
            or doc["version"]!=1 or type(doc["rules"]) is not list or len(doc["rules"])>64):
        raise ValueError
    table, seen = {}, set()
    for entry in doc["rules"]:
        if (type(entry) is not dict or set(entry)!=_FIELDS or not all(type(v) is str for v in entry.values())
                or not _ALIAS.fullmatch(entry["rule"]) or entry["rule"] in table
                or entry["action"]!="viewport.scroll" or entry["client"]!="CUIAutomation8"
                or not compatible(entry["window_class"],entry["framework"])
                or entry["role"] not in ROLES[entry["framework"]]
                or not DIGEST.fullmatch(entry["selector"]) or not DIGEST.fullmatch(entry["exe_sha256"])):
            raise ValueError
        path = _local(entry["executable"])
        key = (path,entry["window_class"],entry["selector"])
        if path.suffix.casefold()!=".exe" or forbidden_name(path.name) or key in seen:
            raise ValueError
        table[entry["rule"]] = entry
        seen.add(key)
    return table, hashlib.sha256(raw).hexdigest()


def load_rules():
    if not os.getenv("BCU_VIEWPORT_RULES"):
        return {}, ""
    try:
        return parse_rules(read_json_bytes(configured_path("BCU_VIEWPORT_RULES"),65536))
    except (OSError, TypeError, ValueError, RecursionError):
        raise _Stop("INVALID_VIEWPORT_RULES") from None


def _version_identity(path):
    import win32api
    fields = set()
    try:
        for lang,page in win32api.GetFileVersionInfo(str(path),r"\VarFileInfo\Translation"):
            block = "\\StringFileInfo\\%04x%04x\\" % (lang,page)
            for prop in ("OriginalFilename","InternalName","FileDescription","ProductName"):
                try:
                    value = win32api.GetFileVersionInfo(str(path),block+prop)
                except win32api.error:
                    continue
                if not value:
                    continue
                raw = value.strip().casefold()
                # Electron-based desktop applications may retain the runtime's
                # original metadata. The actual executable path is still pinned.
                if raw not in {"electron","electron.exe"} and forbidden_name(raw):
                    raise _Stop("BROWSER_OR_RESTRICTED_HOST")
                fields.add(prop)
    except win32api.error:
        raise _Stop("MISSING_VERSION_RESOURCE") from None
    if "ProductName" not in fields or not fields.intersection({"OriginalFilename","InternalName"}):
        raise _Stop("MISSING_VERSION_RESOURCE")


def host(root):
    import ctypes
    path = Path(root["image"])
    framework = "Chrome" if root["window_class"]=="Chrome_WidgetWin_1" else "WPF"
    if (not compatible(root["window_class"],framework) or path.suffix.casefold()!=".exe"
            or forbidden_name(path.name) or _local(str(path)) != PureWindowsPath(path)):
        raise _Stop("BROWSER_OR_RESTRICTED_HOST")
    if ctypes.WinDLL("kernel32").GetDriveTypeW(path.anchor) != 3:
        raise _Stop("LOCAL_FIXED_DRIVE_REQUIRED")
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= 768*1024*1024
            or getattr(info,"st_file_attributes",0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or path.resolve(strict=True)!=path):
        raise _Stop("UNVERIFIED_EXECUTABLE")
    _version_identity(path)
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream,"sha256").hexdigest()
    after = path.stat()
    if (info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns) != (
            after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns):
        raise _Stop("EXECUTABLE_CHANGED")
    return framework, digest
