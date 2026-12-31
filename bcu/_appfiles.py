"""Small local files explicitly selected in service configuration."""

import os
import stat
from pathlib import Path, PureWindowsPath


def local_path(value: str) -> Path:
    if not isinstance(value, str) or not value or "\x00" in value:
        raise ValueError("Expected a nonempty file path")
    win = PureWindowsPath(value)
    # Reject UNC and device namespaces, relative drives, stream names and aliases.
    if (win.drive.startswith("\\") or (win.drive and not win.root)
            or any(p == ".." or p.endswith((" ", ".")) or ":" in p
                   for p in win.parts if p != win.anchor)
            or (os.path.isreserved(value) if hasattr(os.path, "isreserved") else win.is_reserved())):
        raise ValueError("Expected a local path without traversal or alternate streams")
    return Path(value)


def configured_path(variable: str) -> Path:
    value = os.environ.get(variable)
    if not value:
        raise ValueError(f"Set {variable} to opt in")
    path = local_path(value)
    if not path.is_absolute():
        raise ValueError(f"{variable} must be absolute")
    return path


def read_json_bytes(path: Path, limit: int) -> bytes:
    if path.suffix.lower() != ".json" or path.is_symlink() or not path.is_file():
        raise ValueError("Expected a regular JSON file")
    with path.open("rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("Expected a regular file without hard links")
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("JSON file exceeds the size limit")
    return data
