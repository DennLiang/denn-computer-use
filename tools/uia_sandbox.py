"""Win32 component sandbox: a real window for denn-computer-use / MCP integration tests.

Contains classic Win32 controls: Static, Edit, Button, CheckBox, RadioButton,
ComboBox, and ListBox. Every interaction updates the status text at the top and
writes ``status.json`` (when --status-file is given) so tests can verify the
result through a UIA snapshot.

Usage:
    python tools/uia_sandbox.py [--auto-close 60] [--status-file var/sandbox_status.json]
"""
from __future__ import annotations

import argparse
import ctypes
import ctypes.wintypes as w
import json
import os
import sys
import time

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

LRESULT = ctypes.c_ssize_t
WPARAM = ctypes.c_size_t
LPARAM = ctypes.c_ssize_t

WNDPROC = ctypes.WINFUNCTYPE(LRESULT, w.HWND, w.UINT, WPARAM, LPARAM)

user32.DefWindowProcW.argtypes = [w.HWND, w.UINT, WPARAM, LPARAM]
user32.DefWindowProcW.restype = LRESULT
user32.PostQuitMessage.argtypes = [ctypes.c_int]
user32.DestroyWindow.argtypes = [w.HWND]
user32.ShowWindow.argtypes = [w.HWND, ctypes.c_int]
user32.UpdateWindow.argtypes = [w.HWND]
user32.GetMessageW.argtypes = [ctypes.POINTER(w.MSG), w.HWND, w.UINT, w.UINT]
user32.TranslateMessage.argtypes = [ctypes.POINTER(w.MSG)]
user32.DispatchMessageW.argtypes = [ctypes.POINTER(w.MSG)]
user32.SendMessageW.argtypes = [w.HWND, w.UINT, WPARAM, LPARAM]
user32.SendMessageW.restype = LRESULT
user32.GetWindowTextW.argtypes = [w.HWND, w.LPWSTR, ctypes.c_int]
user32.SetWindowTextW.argtypes = [w.HWND, w.LPCWSTR]
user32.GetDlgItem.argtypes = [w.HWND, ctypes.c_int]
user32.GetDlgItem.restype = w.HWND
user32.LoadCursorW.argtypes = [w.HINSTANCE, ctypes.c_void_p]
user32.LoadCursorW.restype = ctypes.c_void_p
user32.PostMessageW.argtypes = [w.HWND, w.UINT, WPARAM, LPARAM]
user32.PostMessageW.restype = w.BOOL

kernel32.GetModuleHandleW.argtypes = [w.LPCWSTR]
kernel32.GetModuleHandleW.restype = w.HINSTANCE

gdi32.GetStockObject.argtypes = [ctypes.c_int]
gdi32.GetStockObject.restype = w.HGDIOBJ


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", w.UINT), ("style", w.UINT), ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
        ("hInstance", w.HINSTANCE), ("hIcon", w.HICON), ("hCursor", ctypes.c_void_p),
        ("hbrBackground", w.HBRUSH), ("lpszMenuName", w.LPCWSTR),
        ("lpszClassName", w.LPCWSTR), ("hIconSm", w.HICON),
    ]


user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
user32.RegisterClassExW.restype = w.ATOM
user32.CreateWindowExW.argtypes = [
    w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    w.HWND, w.HMENU, w.HINSTANCE, ctypes.c_void_p,
]
user32.CreateWindowExW.restype = w.HWND

WS_OVERLAPPEDWINDOW = 0x00CF0000
WS_VISIBLE = 0x10000000
WS_CHILD = 0x40000000
WS_TABSTOP = 0x00010000
WS_GROUP = 0x00020000
WS_BORDER = 0x00800000
WS_VSCROLL = 0x00200000
ES_AUTOHSCROLL = 0x0080
ES_MULTILINE = 0x0004
BS_AUTOCHECKBOX = 0x00000003
BS_AUTORADIOBUTTON = 0x00000009
CBS_DROPDOWNLIST = 0x0003
CBS_HASSTRINGS = 0x0200
LBS_NOTIFY = 0x0001
LBS_NOINTEGRALHEIGHT = 0x0100
SS_LEFT = 0x0000

WM_COMMAND = 0x0111
WM_DESTROY = 0x0002
WM_CLOSE = 0x0010
BN_CLICKED = 0
CBN_SELCHANGE = 1
LBN_SELCHANGE = 1
CB_ADDSTRING = 0x0143
CB_SETCURSEL = 0x014E
CB_GETCURSEL = 0x0147
CB_GETLBTEXT = 0x0148
LB_ADDSTRING = 0x0180
LB_SETCURSEL = 0x0186
LB_GETCURSEL = 0x0188
LB_GETTEXT = 0x0189
LB_GETTEXTLEN = 0x018A
LB_DELETESTRING = 0x0182
LB_RESETCONTENT = 0x0184

ID_STATUS = 201
ID_EDIT = 101
ID_SAVE = 102
ID_CLEAR = 103
ID_CHECK = 104
ID_RADIO_A = 105
ID_RADIO_B = 106
ID_COMBO = 107
ID_LIST = 108

_STATE = {"hwnd": 0, "status_file": "", "status": "Status: Ready"}
_WNDPROC_REF = None


def _set_status(text: str) -> None:
    _STATE["status"] = "Status: " + text
    hwnd = _STATE["hwnd"]
    status = user32.GetDlgItem(hwnd, ID_STATUS)
    if status:
        user32.SetWindowTextW(status, _STATE["status"])
    path = _STATE["status_file"]
    if path:
        try:
            with open(path, "w", encoding="utf-8") as fh:
                json.dump({"status": _STATE["status"]}, fh, ensure_ascii=False)
        except OSError:
            pass


def _control_text(hwnd: int, cid: int) -> str:
    ctrl = user32.GetDlgItem(hwnd, cid)
    if not ctrl:
        return ""
    buf = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(ctrl, buf, 512)
    return buf.value


def _combo_text(hwnd: int, cid: int) -> str:
    ctrl = user32.GetDlgItem(hwnd, cid)
    index = user32.SendMessageW(ctrl, CB_GETCURSEL, 0, 0)
    if index < 0:
        return ""
    buf = ctypes.create_unicode_buffer(256)
    user32.SendMessageW(ctrl, CB_GETLBTEXT, int(index), ctypes.cast(buf, ctypes.c_void_p).value)
    return buf.value


def _list_text(hwnd: int, cid: int) -> str:
    ctrl = user32.GetDlgItem(hwnd, cid)
    index = int(user32.SendMessageW(ctrl, LB_GETCURSEL, 0, 0))
    if index < 0:
        return ""
    length = int(user32.SendMessageW(ctrl, LB_GETTEXTLEN, int(index), 0))
    buf = ctypes.create_unicode_buffer(max(1, length + 1))
    user32.SendMessageW(ctrl, LB_GETTEXT, int(index), ctypes.cast(buf, ctypes.c_void_p).value)
    return buf.value


def _on_command(hwnd: int, wparam: int, lparam: int) -> None:
    cid = int(wparam) & 0xFFFF
    code = (int(wparam) >> 16) & 0xFFFF
    if cid == ID_SAVE and code == BN_CLICKED:
        text = _control_text(hwnd, ID_EDIT).strip()
        ctrl = user32.GetDlgItem(hwnd, ID_LIST)
        item = "Saved: " + (text or "(empty)")
        buf = ctypes.create_unicode_buffer(item)
        user32.SendMessageW(ctrl, LB_ADDSTRING, 0, ctypes.cast(buf, ctypes.c_void_p).value)
        count = int(user32.SendMessageW(ctrl, 0x018B, 0, 0))  # LB_GETCOUNT
        user32.SendMessageW(ctrl, LB_SETCURSEL, max(0, count - 1), 0)
        _set_status("Saved " + (text or "(empty)"))
    elif cid == ID_CLEAR and code == BN_CLICKED:
        edit = user32.GetDlgItem(hwnd, ID_EDIT)
        user32.SetWindowTextW(edit, "")
        _set_status("Cleared")
    elif cid == ID_CHECK and code == BN_CLICKED:
        checked = user32.SendMessageW(lparam, 0x00F0, 0, 0)  # BM_GETCHECK
        _set_status("Notifications enabled" if checked == 1 else "Notifications disabled")
    elif cid in (ID_RADIO_A, ID_RADIO_B) and code == BN_CLICKED:
        _set_status("Mode " + ("A" if cid == ID_RADIO_A else "B"))
    elif cid == ID_COMBO and code == CBN_SELCHANGE:
        _set_status("Priority " + _combo_text(hwnd, ID_COMBO))
    elif cid == ID_LIST and code == LBN_SELCHANGE:
        _set_status("Selected " + _list_text(hwnd, ID_LIST))


def _wndproc(hwnd, msg, wparam, lparam):
    if msg == WM_COMMAND:
        _on_command(hwnd, int(wparam), int(lparam))
        return 0
    if msg == WM_CLOSE:
        user32.DestroyWindow(hwnd)
        return 0
    if msg == WM_DESTROY:
        user32.PostQuitMessage(0)
        return 0
    return user32.DefWindowProcW(hwnd, msg, wparam, lparam)


def _child(hwnd, cls, text, style, x, y, width, height, cid, exstyle=0):
    return user32.CreateWindowExW(
        exstyle, cls, text, WS_CHILD | WS_VISIBLE | style,
        x, y, width, height, hwnd, w.HMENU(cid), None, None)


def run(auto_close: float = 0.0, status_file: str = "") -> int:
    global _WNDPROC_REF
    _STATE["status_file"] = status_file
    hinstance = kernel32.GetModuleHandleW(None)
    _WNDPROC_REF = WNDPROC(_wndproc)
    wc = WNDCLASSEXW()
    wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
    wc.style = 0x0003  # CS_HREDRAW | CS_VREDRAW
    wc.lpfnWndProc = _WNDPROC_REF
    wc.hInstance = hinstance
    wc.hCursor = user32.LoadCursorW(None, ctypes.c_void_p(32512))  # IDC_ARROW
    wc.hbrBackground = w.HBRUSH(gdi32.GetStockObject(0))  # WHITE_BRUSH? 0=WHITE_BRUSH
    wc.lpszClassName = "DennSandboxWnd"
    user32.RegisterClassExW(ctypes.byref(wc))

    hwnd = user32.CreateWindowExW(
        0, "DennSandboxWnd", "Denn Sandbox", WS_OVERLAPPEDWINDOW | WS_VISIBLE,
        160, 120, 620, 460, None, None, hinstance, None)
    _STATE["hwnd"] = int(hwnd or 0)
    if not hwnd:
        print("failed to create window", file=sys.stderr)
        return 1

    font = gdi32.GetStockObject(17)  # DEFAULT_GUI_FONT
    controls = [
        ("Static", "Status: Ready", SS_LEFT, 20, 16, 560, 24, ID_STATUS),
        ("Edit", "", ES_AUTOHSCROLL | WS_BORDER, 20, 52, 360, 26, ID_EDIT),
        ("Button", "Save", 0, 400, 50, 80, 30, ID_SAVE),
        ("Button", "Clear", 0, 492, 50, 80, 30, ID_CLEAR),
        ("Button", "Enable notifications", BS_AUTOCHECKBOX, 20, 96, 120, 24, ID_CHECK),
        ("Button", "Mode A", BS_AUTORADIOBUTTON | WS_GROUP, 160, 96, 90, 24, ID_RADIO_A),
        ("Button", "Mode B", BS_AUTORADIOBUTTON, 256, 96, 90, 24, ID_RADIO_B),
        ("Static", "Priority", SS_LEFT, 20, 142, 70, 22, 202),
        ("ComboBox", "", CBS_DROPDOWNLIST | WS_VSCROLL, 96, 138, 140, 140, ID_COMBO),
        ("Static", "Items", SS_LEFT, 20, 186, 70, 22, 203),
        ("ListBox", "", LBS_NOTIFY | LBS_NOINTEGRALHEIGHT | WS_BORDER | WS_VSCROLL, 96, 182, 200, 120, ID_LIST),
    ]
    for cls, text, style, x, y, width, height, cid in controls:
        ctrl = _child(hwnd, cls, text, style, x, y, width, height, cid)
        if ctrl:
            user32.SendMessageW(ctrl, 0x0030, int(font), 0)  # WM_SETFONT

    combo = user32.GetDlgItem(hwnd, ID_COMBO)
    for item in ("Low", "Medium", "High"):
        buf = ctypes.create_unicode_buffer(item)
        user32.SendMessageW(combo, CB_ADDSTRING, 0, ctypes.cast(buf, ctypes.c_void_p).value)
    user32.SendMessageW(combo, CB_SETCURSEL, 0, 0)

    lst = user32.GetDlgItem(hwnd, ID_LIST)
    for item in ("Item A", "Item B", "Item C"):
        buf = ctypes.create_unicode_buffer(item)
        user32.SendMessageW(lst, LB_ADDSTRING, 0, ctypes.cast(buf, ctypes.c_void_p).value)

    user32.ShowWindow(hwnd, 5)  # SW_SHOW
    user32.UpdateWindow(hwnd)
    print("ready pid=%d hwnd=%d" % (os.getpid(), int(hwnd)), flush=True)

    if auto_close and auto_close > 0:
        deadline = time.time() + float(auto_close)

        def _close_timer():
            while time.time() < deadline:
                time.sleep(0.2)
            user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)

        import threading
        threading.Thread(target=_close_timer, daemon=True).start()

    msg = w.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        user32.TranslateMessage(ctypes.byref(msg))
        user32.DispatchMessageW(ctypes.byref(msg))
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="denn-computer-use Win32 component sandbox")
    parser.add_argument("--auto-close", type=float, default=0.0)
    parser.add_argument("--status-file", default="")
    args = parser.parse_args(argv)
    return run(auto_close=args.auto_close, status_file=args.status_file)


if __name__ == "__main__":
    sys.exit(main())