"""A native RichEdit sample on a private test desktop. No app-side command handler."""
import ctypes as c
from ctypes import wintypes as w
import sys


class CharFormat(c.Structure):
    _fields_ = [
        ("size", w.DWORD), ("mask", w.DWORD), ("effects", w.DWORD),
        ("height", w.LONG), ("offset", w.LONG), ("color", w.DWORD),
        ("charset", c.c_byte), ("pitch", c.c_byte), ("face", c.c_wchar * 32),
    ]


def main(kind, initial):
    user = c.WinDLL("user32", use_last_error=True)
    c.windll.ole32.OleInitialize(None)
    engine = c.WinDLL({"RichEdit20W": "riched20.dll", "RICHEDIT50W": "msftedit.dll"}[kind])
    create = user.CreateWindowExW
    create.argtypes = [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, c.c_int, c.c_int, c.c_int,
                       c.c_int, w.HWND, w.HMENU, w.HINSTANCE, c.c_void_p]
    create.restype = w.HWND
    send = user.SendMessageW
    send.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
    send.restype = w.LPARAM
    root = create(0x08000080, "Static", "Example", 0x80C00000, 100, 100,
                  640, 340, None, None, None, None)
    content = "开始 Bold 斜体\r\n结尾" if initial != "empty" else ""
    style = 0x50B00044 | (0x800 if initial == "readonly" else 0)
    edit = create(0, kind, content, style, 15, 15, 560, 240, root, 731, None, None)
    if not root or not edit or not engine:
        raise c.WinError(c.get_last_error())
    # Set a contrasting font weight, italic, underlining and color within this
    # process only. The external controller cannot send these formatting messages.
    if content:
        for start, end, effect, color in [(0, 13, 0, 0x302010), (3, 7, 1, 0x0000C0), (8, 10, 2|4, 0xA00000)]:
            fmt = CharFormat()
            fmt.size = c.sizeof(fmt)
            fmt.mask, fmt.effects, fmt.color = 0x40000017, effect, color
            if initial=="protected" and start==3:
                fmt.effects |= 0x10
            send(edit, 0xB1, start, end)  # EM_SETSEL
            if not send(edit, 0x400+68, 1, c.addressof(fmt)):  # EM_SETCHARFORMAT
                raise RuntimeError("Cannot create mixed-format fixture")
    begin, end = {"middle": (2,2), "selection": (3,7)}.get(initial, (65535,65535))
    send(edit, 0xB1, begin, end)
    user.ShowWindow.argtypes = [w.HWND, c.c_int]
    user.ShowWindow(root, 4)
    message = w.MSG()
    while user.GetMessageW(c.byref(message), None, 0, 0) > 0:
        user.DispatchMessageW(c.byref(message))


if __name__ == "__main__":
    main(*sys.argv[1:])
