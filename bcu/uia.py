"""Bounded, metadata-only UI Automation tree inspection in an isolated client."""
import json
import os
from pathlib import Path
import subprocess
from . import desktop
from .policy import denied


def _read(window, limit):
    import ctypes
    folder = ctypes.create_unicode_buffer(32768)
    if not ctypes.windll.kernel32.GetSystemDirectoryW(folder, len(folder)):
        return denied("SYSTEM_DIRECTORY_UNAVAILABLE")
    exe = Path(folder.value) / "WindowsPowerShell/v1.0/powershell.exe"
    script = Path(__file__).with_name("_uia.ps1").read_text("ascii")
    try:
        result = subprocess.run([str(exe), "-NoLogo", "-NoProfile", "-NonInteractive",
                                 "-MTA", "-Command", script],
                                input=json.dumps([window.hwnd, window.pid, limit]).encode("ascii"),
                                capture_output=True, timeout=6, check=True,
                                creationflags=subprocess.CREATE_NO_WINDOW)
        return json.loads(result.stdout.decode("utf-8-sig"))
    except subprocess.TimeoutExpired:
        return denied("UIA_TIMEOUT")
    except (subprocess.SubprocessError, OSError, ValueError):
        return denied("UIA_UNAVAILABLE")


def inspect_uia(binding, limit=60):
    if not desktop._integer(limit, 1, 160):
        return denied("INVALID_LIMIT")
    if os.name != "nt":
        return denied("WINDOWS_REQUIRED")
    return desktop._with_binding(binding, lambda w: _read(w, limit))
