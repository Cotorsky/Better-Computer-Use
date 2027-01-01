"""Stand-alone standard ListView, no BCU-specific action handlers."""
import ctypes as c
from ctypes import wintypes as w
import json
import os
import threading
import time

u=c.WinDLL("user32",use_last_error=True)
dll=c.WinDLL("comctl32")
dll.InitCommonControls()
create=u.CreateWindowExW
create.argtypes=[w.DWORD,w.LPCWSTR,w.LPCWSTR,w.DWORD,c.c_int,c.c_int,c.c_int,c.c_int,
                 w.HWND,w.HMENU,w.HINSTANCE,c.c_void_p]
create.restype=w.HWND
send=u.SendMessageW
send.argtypes=[w.HWND,w.UINT,w.WPARAM,w.LPARAM]
send.restype=w.LPARAM
u.ShowWindow.argtypes=[w.HWND,c.c_int]
u.DestroyWindow.argtypes=[w.HWND]
root=create(0x08000080,"Static","Background report sample",0x80c00000,
            u.GetSystemMetrics(76)-1500,u.GetSystemMetrics(77),440,315,None,None,None,None)
try:
    report=create(0,"SysListView32","",0x50a00001,4,4,380,236,root,101,None,None)
    if not report:raise c.WinError(c.get_last_error())
    class Column(c.Structure):
        _fields_=[("mask",w.UINT),("fmt",c.c_int),("width",c.c_int),("rest",c.c_byte*128)]
    class Item(c.Structure):
        _fields_=[("mask",w.UINT),("index",c.c_int),("sub",c.c_int),("state",w.UINT),("mask2",w.UINT),
                  ("text",w.LPWSTR),("rest",c.c_byte*128)]
    # These two local-only structure messages exist solely to populate this sample.
    assert send(report,0x1061,0,c.addressof(Column(2,0,260)))==0
    for i in range(96):
        item=Item(9,i,0,2 if i==1 else 0,2,f"Sample {i}")
        assert send(report,0x104D,0,c.addressof(item))==i
    u.ShowWindow(root,4)
    print(json.dumps({"pid":os.getpid(),"hwnd":root,"child":report}),flush=True)
    stop=threading.Event()
    def owner():
        os.read(0,1)
        stop.set()
    threading.Thread(target=owner,daemon=True).start()
    deadline=time.monotonic()+30
    msg=w.MSG()
    while not stop.wait(.005) and time.monotonic()<deadline:
        while u.PeekMessageW(c.byref(msg),None,0,0,1):
            u.DispatchMessageW(c.byref(msg))
finally:
    if root:u.DestroyWindow(root)
