"""Standalone application using only user32/comctl32 and local GDI drawing.

There is no BCU code in the application, no custom action handler and no IPC
for control operations. A private pipe reports fixture setup and final counts.
"""
from __future__ import annotations

from contextlib import contextmanager
import ctypes as c
from ctypes import wintypes as w
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
from unittest.mock import patch

_ROOT_CLASS = "BCU.OwnerDrawSample"


def _sample():
    u = c.WinDLL("user32", use_last_error=True)
    controls = c.WinDLL("comctl32", winmode=0x800)
    kernel = c.WinDLL("kernel32")
    controls.InitCommonControls()
    callback = c.WINFUNCTYPE(w.LPARAM, w.HWND, w.UINT, w.WPARAM, w.LPARAM)

    class WC(c.Structure):
        _fields_ = [("style", w.UINT), ("wndproc", callback), ("cbcls", c.c_int),
                    ("cbwnd", c.c_int), ("instance", w.HINSTANCE), ("icon", w.HANDLE),
                    ("cursor", w.HANDLE), ("background", w.HANDLE), ("menu", w.LPCWSTR),
                    ("class_name", w.LPCWSTR)]

    class Measure(c.Structure):
        _fields_ = [("kind", w.UINT), ("id", w.UINT), ("row", w.UINT),
                    ("width", w.UINT), ("height", w.UINT), ("data", c.c_size_t)]

    class Drawing(c.Structure):
        _fields_ = [("kind", w.UINT), ("id", w.UINT), ("row", w.UINT),
                    ("action", w.UINT), ("state", w.UINT), ("child", w.HWND),
                    ("dc", w.HDC), ("area", w.RECT), ("data", c.c_size_t)]

    class Notification(c.Structure):
        _fields_ = [("control", w.HWND), ("id", c.c_size_t), ("code", c.c_int)]

    class LVColumn(c.Structure):
        _fields_ = [("mask", w.UINT), ("format", c.c_int), ("width", c.c_int),
                    ("padding", c.c_ubyte * 128)]

    class LVItem(c.Structure):
        _fields_ = [("mask", w.UINT), ("index", c.c_int), ("column", c.c_int),
                    ("state", w.UINT), ("state_mask", w.UINT), ("name", w.LPWSTR),
                    ("padding", c.c_ubyte * 128)]

    class TVItem(c.Structure):
        _fields_ = [("mask", w.UINT), ("handle", w.HANDLE), ("state", w.UINT),
                    ("state_mask", w.UINT), ("name", w.LPWSTR), ("padding", c.c_ubyte * 128)]

    class Insert(c.Structure):
        _fields_ = [("parent", w.HANDLE), ("after", w.HANDLE), ("item", TVItem)]

    def bind(lib, api, result, *params):
        f = getattr(lib, api)
        f.argtypes, f.restype = params, result
        return f

    default = bind(u, "DefWindowProcW", w.LPARAM, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
    brush = bind(u, "GetSysColorBrush", w.HBRUSH, c.c_int)
    fill = bind(u, "FillRect", c.c_int, w.HDC, c.POINTER(w.RECT), w.HBRUSH)
    draw = bind(u, "DrawTextW", c.c_int, w.HDC, w.LPCWSTR, c.c_int, c.POINTER(w.RECT), w.UINT)
    gdi = c.WinDLL("gdi32")
    transparent = bind(gdi, "SetBkMode", c.c_int, w.HDC, c.c_int)
    color = bind(gdi, "SetTextColor", w.DWORD, w.HDC, w.DWORD)
    counts = {"measure_list": 0, "measure_report": 0, "draw_list": 0, "draw_report": 0,
              "parent_commands": 0, "tree_expansion_callbacks": 0}
    tracking = False

    @callback
    def handle(hwnd, msg, wp, lp):
        if msg == 0x0021:  # WM_MOUSEACTIVATE
            return 3
        if msg == 0x002C and lp:  # WM_MEASUREITEM
            measure = Measure.from_address(lp)
            if measure.id in (101, 102):
                counts["measure_list" if measure.id == 101 else "measure_report"] += 1
                measure.height = 22
                return 1
        if msg == 0x002B and lp:  # WM_DRAWITEM
            entry = Drawing.from_address(lp)
            if entry.id in (101, 102) and entry.row != 0xffffffff:
                counts["draw_list" if entry.id == 101 else "draw_report"] += 1
                highlight = bool(entry.state & 1)
                fill(entry.dc, c.byref(entry.area), brush(13 if highlight else 5))
                old_bk = transparent(entry.dc, 1)
                old_color = color(entry.dc, 0xffffff if highlight else 0x53412f)
                box = w.RECT(entry.area.left + 7, entry.area.top, entry.area.right, entry.area.bottom)
                draw(entry.dc, f"Entry {entry.row + 1:02}", -1, c.byref(box), 0x24)
                color(entry.dc, old_color)
                transparent(entry.dc, old_bk)
                return 1
        if tracking and msg == 0x0111:  # WM_COMMAND
            counts["parent_commands"] += 1
        if tracking and msg == 0x004E and lp:  # WM_NOTIFY
            note = Notification.from_address(lp)
            if note.id == 103 and note.code in (-405, -406, -454, -455):
                counts["tree_expansion_callbacks"] += 1
        return default(hwnd, msg, wp, lp)

    instance = bind(kernel, "GetModuleHandleW", w.HMODULE, w.LPCWSTR)(None)
    cls = WC(0, handle, 0, 0, instance, None, None, 6, None, _ROOT_CLASS)
    if not bind(u, "RegisterClassW", w.WORD, c.POINTER(WC))(c.byref(cls)):
        raise c.WinError(c.get_last_error())
    create = bind(u, "CreateWindowExW", w.HWND, w.DWORD, w.LPCWSTR, w.LPCWSTR,
                  w.DWORD, c.c_int, c.c_int, c.c_int, c.c_int, w.HWND, w.HMENU, w.HINSTANCE, c.c_void_p)
    send = bind(u, "SendMessageW", w.LPARAM, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
    # Never activate or enter the visible display area.
    root = create(0x08000080, _ROOT_CLASS, "Owner-draw sample", 0x82c00000,
                  u.GetSystemMetrics(76) - 1700, u.GetSystemMetrics(77), 960, 336,
                  None, None, instance, None)
    if not root:
        raise c.WinError(c.get_last_error())
    try:
        children = {}
        for cid, kind, style, x in ((101, "ListBox", 0x10, 8),
                                    (102, "SysListView32", 0x401, 320),
                                    (103, "SysTreeView32", 0x7, 630)):
            child = create(0, kind, "", 0x50a00000 | style, x, 8, 290, 258,
                           root, cid, instance, None)
            if not child:
                raise c.WinError(c.get_last_error())
            children[str(cid)] = child
        box, report, tree = children.values()
        # Setup messages below are exclusively in this sample's own process.
        column = LVColumn(2, 0, 240)
        if send(report, 0x1061, 0, c.addressof(column)) != 0:
            raise RuntimeError("Column creation failed")
        for i in range(96):
            if send(box, 0x180, 0, i + 1) != i:  # owner data, no strings
                raise RuntimeError("List creation failed")
            item = LVItem(9, i, 0, 2 if i == 1 else 0, 2, f"Row {i}")
            if send(report, 0x104D, 0, c.addressof(item)) != i:
                raise RuntimeError("Report creation failed")
        send(box, 0x186, 1, 0)

        def add(parent, title):
            node = Insert(parent, -65534, TVItem(1, None, 0, 0, title))
            value = send(tree, 0x1132, 0, c.addressof(node))
            if not value:
                raise RuntimeError("Tree creation failed")
            return value

        branch = add(None, "Established")
        nested = add(branch, "Child")
        add(nested, "Grandchild")
        add(branch, "Leaf")
        cold = add(None, "New")
        add(cold, "Child")
        # Populate and warm two branches before giving the observer any identity.
        for node, action in ((branch, 2), (nested, 2), (nested, 1), (branch, 1)):
            if not send(tree, 0x1102, action, node):
                raise RuntimeError("Tree initialization failed")
        bind(u, "ShowWindow", w.BOOL, w.HWND, c.c_int)(root, 4)  # SW_SHOWNOACTIVATE
        redraw = bind(u, "RedrawWindow", w.BOOL, w.HWND, c.c_void_p, w.HANDLE, w.UINT)
        redraw(root, None, None, 0x185)
        for view in (box, report):
            redraw(view, None, None, 0x185)
        tracking = True
        print(json.dumps({"pid": os.getpid(), "hwnd": root, "children": children}), flush=True)
        done = threading.Event()

        def wait_owner():
            try:
                os.read(sys.stdin.fileno(), 1)
            finally:
                done.set()

        threading.Thread(target=wait_owner, daemon=True).start()
        msg = w.MSG()
        pump = bind(u, "PeekMessageW", w.BOOL, c.POINTER(w.MSG), w.HWND, w.UINT, w.UINT, w.UINT)
        dispatch = bind(u, "DispatchMessageW", w.LPARAM, c.POINTER(w.MSG))
        deadline = time.monotonic() + 40
        while not done.wait(.005) and time.monotonic() < deadline:
            while pump(c.byref(msg), None, 0, 0, 1):
                dispatch(c.byref(msg))
        redraw(root, None, None, 0x185)
        send(report, 0x1015, 0, 95)  # LVM_REDRAWITEMS, fixture only
        redraw(report, None, None, 0x185)
        style = bind(u, "GetWindowLongW", w.DWORD, w.HWND, c.c_int)
        print(json.dumps({**counts, "list_style": bool(style(box, -16) & 0x10),
                          "report_style": bool(style(report, -16) & 0x400),
                          "list_first": send(box, 0x18e, 0, 0),
                          "selection": send(box, 0x188, 0, 0),
                          "report_first": send(report, 0x1027, 0, 0),
                          "branch_open": bool(send(tree, 0x1127, branch, 0xe0) & 0x20),
                          "child_open": bool(send(tree, 0x1127, nested, 0xe0) & 0x20)}), flush=True)
    finally:
        bind(u, "DestroyWindow", w.BOOL, w.HWND)(root)


def rules_for(executable):
    common = dict(executable=executable, window_class=_ROOT_CLASS)
    return {"version": 1, "rules": [
        dict(**common, control_id=101, action="owner.scroll", max_lines=8),
        dict(**common, control_id=101, action="owner.select", indices=[1, 5, 9]),
        dict(**common, control_id=102, action="owner.reveal", indices=[0, 70]),
        dict(**common, control_id=103, action="owner.expand", paths=[[0], [1], [0, 0], [0, 1]]),
        dict(**common, control_id=103, action="owner.collapse", paths=[[0], [0, 0]]),
    ]}


@contextmanager
def fixture():
    command = [sys._base_executable, "-I", "-S", str(Path(__file__).resolve()), "--sample"]
    identity = {}
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          creationflags=subprocess.CREATE_NO_WINDOW) as child:
        try:
            identity = json.loads(child.stdout.readline())
            if identity["pid"] != child.pid:
                raise RuntimeError("Unexpected fixture PID")
            with tempfile.TemporaryDirectory(prefix="bcu-owner-sample-") as temp:
                path = Path(temp) / "rules.json"
                rules = rules_for(str(Path(sys._base_executable).resolve()))
                path.write_text(json.dumps(rules), encoding="utf-8")
                actions = ",".join(rule["action"] for rule in rules["rules"])
                with patch.dict(os.environ, BCU_OWNER_RULES=str(path), BCU_WINDOW_ACTIONS=actions):
                    yield identity
        finally:
            child.stdin.close()
            try:
                child.wait(timeout=3)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(timeout=2)
                raise
            if child.returncode == 0:
                identity["final"] = json.loads(child.stdout.readline())


if __name__ == "__main__" and sys.argv[1:] == ["--sample"]:
    _sample()
