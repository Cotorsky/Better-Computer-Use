"""Bind an open local Codex thread to its installed Microsoft Store host without posting a turn."""
from __future__ import annotations

import ctypes as ct
import json
import os
from pathlib import Path
from queue import Queue, Empty
import subprocess
import threading

from . import catalog
from .control_native import NativeControls
from .scroll import _Stop

PACKAGE="OpenAI.Codex_2p2nqsd0c76g0"


def packaged_host(window):
    if os.name!="nt":
        raise _Stop("WINDOWS_REQUIRED")
    import win32api
    if (window.class_name!="Chrome_WidgetWin_1" or
            window.executable.casefold() not in ("chatgpt.exe","codex.exe")):
        raise _Stop("EXPECTED_CODEX_WINDOW")
    native=NativeControls()
    root=native.root(window.hwnd,window.pid)
    if root["thread"]!=window.tid or root["window_class"]!=window.class_name:
        raise _Stop("TARGET_CHANGED")
    handle=win32api.OpenProcess(0x1000,False,window.pid)
    try:
        fn=ct.WinDLL("kernel32").GetPackageFamilyName
        fn.argtypes=[ct.c_void_p,ct.POINTER(ct.c_uint32),ct.c_wchar_p]
        count=ct.c_uint32(512)
        buffer=ct.create_unicode_buffer(count.value)
        if fn(int(handle),ct.byref(count),buffer)!=0 or buffer.value!=PACKAGE:
            raise _Stop("UNVERIFIED_CODEX_PACKAGE")
    finally:
        handle.Close()
    image=Path(root["image"])
    if (image.name.lower()!=window.executable.casefold() or not image.is_absolute() or
            image.parent.name.casefold()!="app" or image.resolve(strict=True)!=image or
            not image.parent.parent.name.startswith("OpenAI.Codex_") or
            not image.parent.parent.name.endswith("__2p2nqsd0c76g0")):
        raise _Stop("UNVERIFIED_CODEX_INSTALL")
    detected=catalog.from_process(window.executable,window.pid)
    if not detected or detected.key!="codex":
        raise _Stop("UNVERIFIED_CODEX_PRODUCT")
    cli=image.parent/"resources"/"codex.exe"
    if not cli.is_file() or cli.resolve(strict=True)!=cli:
        raise _Stop("CODEX_CLI_UNAVAILABLE")
    return root,cli


def _matching(rows,title):
    if (type(rows) is not dict or type(rows.get("data")) is not list or
            rows.get("nextCursor") or len(rows["data"])>12):
        raise _Stop("THREAD_LIST_INCOMPLETE")
    if any(type(r) is not dict or type(r.get("id")) is not str or type(r.get("name")) is not str
           for r in rows["data"]):
        raise _Stop("THREAD_LIST_INCOMPLETE")
    return [r for r in rows["data"] if r["name"]==title]


def require_unique(rows,thread_id,title,archived):
    """Check the active title and reject conflicts even in archived local records."""
    matches=_matching(rows,title)
    if _matching(archived,title):
        raise _Stop("THREAD_TITLE_NOT_UNIQUE")
    if len(matches)!=1:
        raise _Stop("THREAD_TITLE_NOT_UNIQUE")
    if matches[0].get("id")!=thread_id:
        raise _Stop("THREAD_ID_MISMATCH")


def check_thread(cli,thread_id,title):
    """Use the local CLI's metadata-only list filter. No transcript or chat creation."""
    home=Path(os.environ.get("CODEX_HOME",Path.home()/".codex")).resolve(strict=True)
    proc=subprocess.Popen([str(cli),"app-server"],stdin=subprocess.PIPE,stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,cwd=home,creationflags=subprocess.CREATE_NO_WINDOW)
    queue=Queue(maxsize=4)
    def read():
        try:
            while True:
                line=proc.stdout.readline(2*1024*1024)
                if not line or not line.endswith(b"\n"):
                    break
                try:msg=json.loads(line)
                except (ValueError,UnicodeError):continue
                if type(msg) is dict and msg.get("id") in (1,2,3) and "method" not in msg:
                    queue.put_nowait(msg)
        except Exception:
            pass
        finally:
            if not queue.full():queue.put_nowait(None)
    def send(data):
        proc.stdin.write(json.dumps(data,ensure_ascii=True).encode("ascii")+b"\n")
        proc.stdin.flush()
    def ask(number,method,params):
        send(dict(id=number,method=method,params=params))
        answer=queue.get(timeout=7)
        if not answer or answer.get("id")!=number or "result" not in answer:
            raise _Stop("THREAD_METADATA_UNAVAILABLE")
        return answer["result"]
    reader=threading.Thread(target=read,daemon=True)
    reader.start()
    try:
        ask(1,"initialize",dict(clientInfo=dict(name="bcu_composer",version="1.1.0"),
                                 capabilities=dict(experimentalApi=True)))
        send({"method":"initialized","params":{}})
        rows=ask(2,"thread/list",dict(searchTerm=title,archived=False,limit=12))
        archived=ask(3,"thread/list",dict(searchTerm=title,archived=True,limit=12))
        require_unique(rows,thread_id,title,archived)
    except (OSError,Empty):
        raise _Stop("THREAD_METADATA_UNAVAILABLE") from None
    finally:
        try: proc.stdin.close()
        except OSError: pass
        try:proc.wait(timeout=1.2)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=3)
        reader.join(timeout=1)
        proc.stdout.close()
