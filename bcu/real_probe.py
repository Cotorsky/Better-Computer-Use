"""Run fixed, offline Blender jobs against copies of explicitly selected projects."""

import hashlib
import json
import math
import os
from pathlib import Path, PureWindowsPath
import re
import stat
import subprocess
import sys
import tempfile
import threading
import time

from ._appfiles import configured_path, local_path
from .policy import denied


def _filename(value):
    path = local_path(value)
    if (path.name != value or PureWindowsPath(value).name != value
            or path.suffix.lower() != ".blend"):
        raise ValueError("EXPECTED_BLEND_FILENAME")
    return value


def _location(values):
    if (type(values) is not list or len(values) != 3
            or any(type(v) not in (int, float) or not -3.4e38 <= v <= 3.4e38 for v in values)):
        raise ValueError("EXPECTED_THREE_FINITE_COORDINATES")
    return [float(n) for n in values]


def _executable():
    exe = configured_path("BCU_BLENDER_EXE")
    if exe.name.lower() != "blender.exe" or not exe.is_file():
        raise ValueError("BLENDER_NOT_CONFIGURED")
    return exe.resolve(strict=True)


def _regular(path):
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError("UNSAFE_FILE")
    return info


def _digest(path, copy_to=None):
    before = _regular(path)
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        if not os.path.samestat(before, os.fstat(stream.fileno())):
            raise ValueError("FILE_CHANGED")
        copied = 0
        while chunk := stream.read(1024 * 1024):
            copied += len(chunk)
            if copied > 512 * 1024 * 1024:
                raise ValueError("BLEND_OVER_512_MIB")
            digest.update(chunk)
            if copy_to is not None:
                copy_to.write(chunk)
    after = _regular(path)
    if (not os.path.samestat(before, after) or before.st_mtime_ns != after.st_mtime_ns
            or before.st_size != copied or after.st_size != copied):
        raise ValueError("FILE_CHANGED")
    return digest.hexdigest()


def _run_job(exe, folder, job):
    request = folder / "request.json"
    request.write_text(json.dumps(job, allow_nan=False), encoding="utf-8")
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith(("BLENDER_", "PYTHON", "BCU_"))}
    profile = folder / "profile"
    profile.mkdir()
    env.update(BLENDER_USER_RESOURCES=str(profile), TMP=str(folder), TEMP=str(folder),
               TMPDIR=str(folder), PYTHONNOUSERSITE="1")
    script = Path(__file__).resolve().with_name("_blend_location.py")
    child = subprocess.run(
        [str(exe), "--background", "--factory-startup", "--disable-autoexec", "--offline-mode",
         "--python-exit-code", "7", "--python", str(script), "--", str(folder)],
        cwd=exe.parent, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL, timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if child.returncode:
        return denied("BLENDER_FAILED")
    response = folder / "response.json"
    if _regular(response).st_size > 4096:
        return denied("INVALID_RESPONSE")
    result = json.loads(response.read_text(encoding="utf-8"))
    if not isinstance(result, dict) or type(result.get("ok")) is not bool:
        return denied("INVALID_RESPONSE")
    return result


def _process(exe, root, source, object_name, location, destination, expected_sha256):
    path = root / source
    if destination:
        output = root / destination
        if destination.casefold() == source.casefold() or os.path.lexists(output):
            return denied("OUTPUT_ALREADY_EXISTS")
    with tempfile.TemporaryDirectory(prefix=".bcu-", dir=root) as tmp:
        folder = Path(tmp)
        with (folder / "source.blend").open("xb") as copy:
            digest = _digest(path, copy)
        if expected_sha256 and digest != expected_sha256.lower():
            return denied("FILE_CHANGED")
        job = {"mode": "export" if destination else "preview",
               "object": object_name, "location": location}
        result = _run_job(exe, folder, job)
        if not result["ok"]:
            return result
        if _digest(path) != digest:
            return denied("FILE_CHANGED")
        data = {**result, "source": source, "sha256": digest, "object": object_name,
                "location": location, "preview": not destination}
        if not destination:
            return data
        verified = _location(result.get("verified_location"))
        if not all(math.isclose(x, y, rel_tol=1e-6, abs_tol=1e-7)
                   for x, y in zip(verified, location, strict=True)):
            return denied("LOCATION_READBACK_FAILED")
        staged = folder / "result.blend"
        output_hash = _digest(staged)
        # The Windows rename is exclusive, even if a competing file appeared
        # during the job. On POSIX use link for the same no-replace semantics.
        if os.name == "nt":
            os.rename(staged, output)
        else:
            os.link(staged, output)
        return {**data, "destination": destination, "output_sha256": output_hash}


def blender_location(source: str, object_name: str, location: list[float],
                     destination: str = "", expected_sha256: str = "") -> dict:
    """Preview or export one static object's local XYZ in a trusted .blend project."""
    try:
        _filename(source)
        if destination != "":
            _filename(destination)
        if not isinstance(expected_sha256, str) or (expected_sha256 or destination) and not (
                re.fullmatch("[0-9a-fA-F]{64}", expected_sha256)):
            return denied("PREVIEW_HASH_REQUIRED")
        if (not isinstance(object_name, str) or not object_name.strip()
                or len(object_name.encode("utf-8")) > 255
                or any(ord(char) < 32 for char in object_name)):
            return denied("EXPECTED_EXACT_OBJECT_NAME")
        coordinates = _location(location)
        root = configured_path("BCU_BLENDER_ROOT").resolve(strict=True)
        return _process(_executable(), root, source, object_name, coordinates,
                        destination, expected_sha256)
    except subprocess.TimeoutExpired:
        return denied("BLENDER_TIMEOUT")
    except FileExistsError:
        return denied("OUTPUT_ALREADY_EXISTS")
    except (json.JSONDecodeError, UnicodeError):
        return denied("INVALID_DATA")
    except ValueError as exc:
        return denied(str(exc))
    except OSError:
        return denied("FILE_OR_BLENDER_UNAVAILABLE")


def _foreground_watch(ready, stop, stats):
    """The observer records counts only. Do not inspect other windows' contents."""
    import ctypes as ct
    from ctypes import wintypes as wt
    import win32gui

    user = ct.WinDLL("user32")
    callback_type = ct.WINFUNCTYPE(None, wt.HANDLE, wt.DWORD, wt.HWND, wt.LONG,
                                 wt.LONG, wt.DWORD, wt.DWORD)
    user.SetWinEventHook.argtypes = [
        wt.DWORD, wt.DWORD, wt.HMODULE, callback_type, wt.DWORD, wt.DWORD, wt.DWORD
    ]
    user.SetWinEventHook.restype = wt.HANDLE
    user.UnhookWinEvent.argtypes = [wt.HANDLE]
    initial = win32gui.GetForegroundWindow()

    @callback_type
    def on_change(_hook, _event, hwnd, *_args):
        if hwnd != initial:
            stats["foreground_changes_seen"] += 1

    hook = user.SetWinEventHook(3, 3, None, on_change, 0, 0, 0) if initial else None
    stats["monitor_started"] = bool(hook)
    ready.set()
    if hook:
        try:
            while not stop.is_set():
                win32gui.PumpWaitingMessages()
                if win32gui.GetForegroundWindow() != initial:
                    stats["samples_away"] += 1
                stop.wait(0.015)
            win32gui.PumpWaitingMessages()
        finally:
            user.UnhookWinEvent(hook)


def _probe(exe, root):
    folder = root / "generate"
    folder.mkdir()
    setup = _run_job(exe, folder, {"mode": "fixture"})
    if not setup["ok"]:
        return setup
    source, target = "source.blend", "output.blend"
    (folder / source).rename(root / source)
    name, xyz = "BCU Probe", [1.25, -2.5, 3.75]
    preview = _process(exe, root, source, name, xyz, "", "")
    if not preview["ok"]:
        return preview
    export = _process(exe, root, source, name, xyz, target, preview["sha256"])
    if not export["ok"]:
        return export
    verify = _process(exe, root, target, name, xyz, "", export["output_sha256"])
    if not verify["ok"]:
        return verify
    if (preview["before"] != [0, 0, 0] or verify["before"] != xyz
            or preview["sha256"] != _digest(root / source)):
        return denied("PROBE_READBACK_FAILED")
    return {"ok": True, "version": setup["version"], "before": preview["before"],
            "reopened_location": verify["before"], "source_unchanged": True}


def self_test() -> dict:
    """Test only a synthetic project in a fresh temp directory, never the configured root."""
    if sys.platform != "win32":
        return denied("WINDOWS_REQUIRED")
    ready, stop = threading.Event(), threading.Event()
    stats = {"foreground_changes_seen": 0, "samples_away": 0}
    watch = threading.Thread(target=_foreground_watch, args=(ready, stop, stats), daemon=True)
    watch.start()
    try:
        if not ready.wait(3) or not stats["monitor_started"]:
            return denied("FOREGROUND_MONITOR_UNAVAILABLE")
        with tempfile.TemporaryDirectory(prefix="bcu-blender-") as folder:
            result = _probe(_executable(), Path(folder))
        time.sleep(0.05)
        if not watch.is_alive():
            return denied("FOREGROUND_MONITOR_STOPPED")
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return denied("CHECK_BLENDER_EXE_AND_TEMP_DIRECTORY")
    finally:
        stop.set()
        watch.join(timeout=1)
    if stats["foreground_changes_seen"] or stats["samples_away"]:
        result.update(denied("FOREGROUND_CHANGED"))
    return {**result, **stats}


if __name__ == "__main__":
    report = self_test()
    print(json.dumps(report))
    sys.exit(0 if report["ok"] else 1)
