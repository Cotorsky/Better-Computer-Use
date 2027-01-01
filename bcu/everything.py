"""Opt-in, read-only filename search via Everything's bounded Unicode Query2 IPC."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import unicodedata

if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    __package__ = "bcu"


class _Refused(Exception):
    pass


_QUERY2W = 18
_NAME = 1
_SORT_NAME_ASCENDING = 1
_MAX_NAMES = 10
_MAX_UNITS = 128
_LIST = struct.Struct("<5I")
_ITEM = struct.Struct("<2I")
_QUERY = struct.Struct("<7I")
_MAX_REPLY = _LIST.size + _MAX_NAMES * (_ITEM.size + 4 + 256 * 2 + 3)


def _plain(query, limit):
    if type(limit) is not int or not 0 <= limit <= _MAX_NAMES:
        raise _Refused("INVALID_EVERYTHING_LIMIT")
    if type(query) is not str or not 1 <= len(query) <= _MAX_UNITS or query.strip() != query:
        raise _Refused("LITERAL_FILENAME_REQUIRED")
    # The caller cannot supply Everything expressions, paths, operators, quotes,
    # bidi controls or invisible separators. Validate compatibility forms too.
    for value in (query, unicodedata.normalize("NFKC", query)):
        if (not value or not any(c.isalnum() for c in value) or ".." in value
                or any(not (c.isalnum() or c in " _-." or unicodedata.category(c) in
                            ("Mn", "Mc")) for c in value)):
            raise _Refused("LITERAL_FILENAME_REQUIRED")
    if len(query.encode("utf-16-le")) > _MAX_UNITS * 2:
        raise _Refused("LITERAL_FILENAME_REQUIRED")


def _packet(query, limit, reply_hwnd, token):
    _plain(query, limit)
    if not 0 < reply_hwnd <= 0xffffffff or not 0 < token <= 0xffffffff:
        raise _Refused("INVALID_REPLY_IDENTITY")
    # File-only and one quoted literal. No match-path, wildcard or regex mode.
    expression = ('file: "' + query + '"\0').encode("utf-16-le")
    return _QUERY.pack(reply_hwnd, token, 0, 0, limit, _NAME, _SORT_NAME_ASCENDING) + expression


def _fold(value):
    return "".join(ch for ch in unicodedata.normalize("NFKD", value.casefold())
                   if not unicodedata.combining(ch))


def _leaf(name, query):
    return (type(name) is str and name.isprintable() and name.strip() == name
            and name not in (".", "..") and not any(c in name for c in '\\/:*?"<>|')
            and len(name.encode("utf-16-le")) <= 510 and _fold(query) in _fold(name))


def _parse_reply(data, query, limit):
    """Decode a bounded LIST2. Never return unrequested fields or partial malformed data."""
    _plain(query, limit)
    if not _LIST.size <= len(data) <= _MAX_REPLY:
        raise _Refused("INVALID_EVERYTHING_REPLY")
    total, returned, offset, flags, sort = _LIST.unpack_from(data)
    if (offset or flags != _NAME or sort != _SORT_NAME_ASCENDING or total == 0xffffffff
            or returned != min(limit, total)):
        raise _Refused("INVALID_EVERYTHING_REPLY")
    cursor = _LIST.size + _ITEM.size * returned
    if cursor > len(data):
        raise _Refused("INVALID_EVERYTHING_REPLY")
    names = []
    for i in range(returned):
        kind, pos = _ITEM.unpack_from(data, _LIST.size + i * _ITEM.size)
        if (kind != 0 or not cursor <= pos <= cursor + 3 or pos + 4 > len(data)
                or any(data[cursor:pos])):
            raise _Refused("INVALID_EVERYTHING_REPLY")
        units, = struct.unpack_from("<I", data, pos)
        end = pos + 4 + 2 * units
        if not 1 <= units <= 255 or data[end:end + 2] != b"\0\0":
            raise _Refused("INVALID_EVERYTHING_REPLY")
        try:
            name = data[pos + 4:end].decode("utf-16-le", errors="strict")
        except UnicodeError:
            raise _Refused("INVALID_EVERYTHING_REPLY") from None
        if not _leaf(name, query):
            raise _Refused("UNEXPECTED_EVERYTHING_NAME")
        names.append(name)
        cursor = end + 2
    if len(data) - cursor > 3 or any(data[cursor:]):
        raise _Refused("INVALID_EVERYTHING_REPLY")
    return {"ok": True, "count": total, **({"names": names} if limit else {})}


def _worker(query, limit):
    try:
        _plain(query, limit)
        from .everything_native import search
        return search(query, limit)
    except _Refused as exc:
        return {"ok": False, "error": str(exc)}
    except Exception:
        # Never include a filename, command line, query, credential or file path in an error.
        return {"ok": False, "error": "EVERYTHING_UNAVAILABLE"}


def everything_search(query: str, limit: int = 0) -> dict:
    """For an explicit literal filename request only. No paths or content searches."""
    try:
        _plain(query, limit)
    except _Refused as exc:
        return {"ok": False, "error": str(exc)}
    if not os.getenv("BCU_EVERYTHING_EXE"):
        return {"ok": False, "error": "EVERYTHING_NOT_CONFIGURED"}
    if sys.platform != "win32":
        return {"ok": False, "error": "WINDOWS_REQUIRED"}
    try:
        # Only start our own isolated Python worker. The configured executable
        # is an identity constraint, never a command. Use stdin, not argv.
        process = subprocess.run(
            [getattr(sys, "_base_executable", sys.executable), "-I", "-S",
             str(Path(__file__).resolve()), "--worker"],
            input=json.dumps([query, limit], ensure_ascii=True).encode("ascii"),
            capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW, timeout=7, check=True)
        reply = json.loads(process.stdout)
        if type(reply) is not dict or type(reply.get("ok")) is not bool:
            raise ValueError
        if not reply["ok"]:
            code = reply.get("error")
            if type(code) is str and re.fullmatch(r"[A-Z_]{1,64}", code):
                return {"ok": False, "error": code}
            raise ValueError
        count = reply.get("count")
        if type(count) is not int or not 0 <= count < 0xffffffff:
            raise ValueError
        if not limit:
            return {"ok": True, "count": count}
        names = reply.get("names")
        if (type(names) is not list or len(names) != min(count, limit)
                or not all(_leaf(name, query) for name in names)):
            raise ValueError
        return {"ok": True, "count": count, "names": names}
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "EVERYTHING_TIMEOUT"}
    except (ValueError, subprocess.SubprocessError, OSError):
        return {"ok": False, "error": "EVERYTHING_WORKER_FAILED"}


if __name__ == "__main__" and sys.argv[1:] == ["--worker"]:
    # Use the same exception type when this module runs as an isolated script.
    sys.modules["bcu.everything"] = sys.modules[__name__]
    print(json.dumps(_worker(*json.load(sys.stdin.buffer)), ensure_ascii=True))
