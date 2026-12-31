"""Read names from a trusted Blender library without opening it as a scene."""
from pathlib import Path
import json
import stat
import subprocess

from ._appfiles import configured_path, local_path
from .policy import denied


def inspect_library(file: str) -> dict:
    try:
        requested = local_path(file)
        if requested.name != file or requested.suffix.lower() != ".blend":
            return denied("EXPECTED_BLEND_FILENAME")
        exe = configured_path("BCU_BLENDER_EXE")
        root = configured_path("BCU_BLENDER_ROOT").resolve(strict=True)
        if exe.name.lower() != "blender.exe" or not exe.is_file():
            return denied("BLENDER_NOT_CONFIGURED")
        target = root / requested
        info = target.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                or target.resolve(strict=True).parent != root):
            return denied("UNSAFE_FILE")
        worker = Path(__file__).resolve().with_name("_blend_inspect.py")
        # A single fixed script. No user Python, no opening the library as a project.
        proc = subprocess.run(
            [str(exe), "--background", "--factory-startup", "--disable-autoexec",
             "--offline-mode", "--python-exit-code", "7", "--python", str(worker),
             "--", str(target)], cwd=exe.parent, timeout=30, capture_output=True,
            stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if proc.returncode:
            return denied("BLENDER_FAILED")
        after = target.stat()
        if (info.st_ino, info.st_size, info.st_mtime_ns) != (
                after.st_ino, after.st_size, after.st_mtime_ns):
            return denied("FILE_CHANGED")
        for line in proc.stdout.splitlines():
            if line.startswith(b"BCU_DATA="):
                return {"ok": True, "file": file, "library": json.loads(line[9:])}
        return denied("NO_LIBRARY_RESULT")
    except subprocess.TimeoutExpired:
        return denied("BLENDER_TIMEOUT")
    except ValueError as exc:
        return denied(str(exc))
    except OSError:
        return denied("FILE_OR_BLENDER_UNAVAILABLE")
