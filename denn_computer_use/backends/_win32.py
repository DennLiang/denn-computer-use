"""Win32 helpers: top-level window enumeration + synthesized input.

Pure ctypes (no pywin32 / comtypes). Used by the UIA backend for things UIA
does not cover well: window discovery, window-message clicks on classic
controls, and real keyboard/mouse input via SendInput.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as w
import os
import time
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
try:
    dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)
except OSError:  # pragma: no cover - non-Windows
    dwmapi = None

GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
DWMWA_CLOAKED = 14
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
SW_RESTORE = 9

WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
MK_LBUTTON = 0x0001

# Shell/desktop helper windows that are not actionable app windows
_SKIP_CLASSES = {
    "Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd",
    "Windows.UI.Core.CoreWindow", "ApplicationManager_DesktopShellWindow",
    "EdgeUiInputTopWndClass", "ForegroundStaging",
}

# ---------------------------------------------------------------- prototypes

user32.IsWindowVisible.argtypes = [w.HWND]
user32.IsWindowVisible.restype = w.BOOL
user32.IsWindow.argtypes = [w.HWND]
user32.IsWindow.restype = w.BOOL
user32.IsIconic.argtypes = [w.HWND]
user32.IsIconic.restype = w.BOOL
user32.GetWindowTextLengthW.argtypes = [w.HWND]
user32.GetWindowTextLengthW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = [w.HWND, w.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.restype = ctypes.c_int
user32.GetClassNameW.argtypes = [w.HWND, w.LPWSTR, ctypes.c_int]
user32.GetClassNameW.restype = ctypes.c_int
user32.GetWindowThreadProcessId.argtypes = [w.HWND, ctypes.POINTER(w.DWORD)]
user32.GetWindowThreadProcessId.restype = w.DWORD
user32.GetWindowLongW.argtypes = [w.HWND, ctypes.c_int]
user32.GetWindowLongW.restype = ctypes.c_long
user32.GetWindowRect.argtypes = [w.HWND, ctypes.POINTER(w.RECT)]
user32.GetWindowRect.restype = w.BOOL
user32.GetForegroundWindow.restype = w.HWND
user32.SetForegroundWindow.argtypes = [w.HWND]
user32.SetForegroundWindow.restype = w.BOOL
user32.BringWindowToTop.argtypes = [w.HWND]
user32.BringWindowToTop.restype = w.BOOL
user32.ShowWindow.argtypes = [w.HWND, ctypes.c_int]
user32.ShowWindow.restype = w.BOOL
user32.AttachThreadInput.argtypes = [w.DWORD, w.DWORD, w.BOOL]
user32.AttachThreadInput.restype = w.BOOL
user32.WindowFromPoint.argtypes = [w.POINT]
user32.WindowFromPoint.restype = w.HWND
user32.ScreenToClient.argtypes = [w.HWND, ctypes.POINTER(w.POINT)]
user32.ScreenToClient.restype = w.BOOL
user32.PostMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
user32.PostMessageW.restype = w.BOOL
user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
user32.SetCursorPos.restype = w.BOOL
user32.GetCursorPos.argtypes = [ctypes.POINTER(w.POINT)]
user32.GetCursorPos.restype = w.BOOL
user32.mouse_event.argtypes = [w.DWORD, w.DWORD, w.DWORD, w.DWORD, ctypes.c_void_p]

kernel32.GetCurrentThreadId.restype = w.DWORD
kernel32.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
kernel32.OpenProcess.restype = w.HANDLE
kernel32.QueryFullProcessImageNameW.argtypes = [
    w.HANDLE, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD)]
kernel32.QueryFullProcessImageNameW.restype = w.BOOL
kernel32.CloseHandle.argtypes = [w.HANDLE]
kernel32.CloseHandle.restype = w.BOOL

if dwmapi is not None:
    dwmapi.DwmGetWindowAttribute.argtypes = [w.HWND, w.DWORD, ctypes.c_void_p, w.DWORD]
    dwmapi.DwmGetWindowAttribute.restype = ctypes.c_long


# ---------------------------------------------------------------- INPUT structs

ULONG_PTR = ctypes.c_void_p


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", w.LONG),
        ("dy", w.LONG),
        ("mouseData", w.DWORD),
        ("dwFlags", w.DWORD),
        ("time", w.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", w.WORD),
        ("wScan", w.WORD),
        ("dwFlags", w.DWORD),
        ("time", w.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", w.DWORD), ("wParamL", w.WORD), ("wParamH", w.WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", w.DWORD), ("u", _INPUTUNION)]


user32.SendInput.argtypes = [w.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
user32.SendInput.restype = w.UINT

INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004


# ---------------------------------------------------------------- window queries

def _text_of(hwnd: int) -> str:
    length = user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value


def window_title(hwnd: int) -> str:
    return _text_of(int(hwnd))


def window_class(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(int(hwnd), buf, 256)
    return buf.value


def window_rect(hwnd: int) -> Optional[Tuple[int, int, int, int]]:
    rect = w.RECT()
    if not user32.GetWindowRect(int(hwnd), ctypes.byref(rect)):
        return None
    width = int(rect.right - rect.left)
    height = int(rect.bottom - rect.top)
    if width <= 0 or height <= 0:
        return None
    return (int(rect.left), int(rect.top), width, height)


def is_window(hwnd: int) -> bool:
    return bool(hwnd) and bool(user32.IsWindow(int(hwnd)))


def process_name(pid: int) -> str:
    """Executable stem (e.g. ``Notepad``); empty if the process is not readable."""
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not handle:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = w.DWORD(1024)
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return os.path.splitext(os.path.basename(buf.value))[0]
        return ""
    finally:
        kernel32.CloseHandle(handle)


def is_cloaked(hwnd: int) -> bool:
    if dwmapi is None:
        return False
    cloaked = w.DWORD(0)
    hr = dwmapi.DwmGetWindowAttribute(int(hwnd), DWMWA_CLOAKED,
                                      ctypes.byref(cloaked), ctypes.sizeof(cloaked))
    return hr == 0 and cloaked.value != 0


def list_windows(exclude_pids: Iterable[int] = ()) -> List[Dict[str, Any]]:
    """Visible top-level application windows (empty titles / tool windows skipped)."""
    excluded = {int(pid) for pid in exclude_pids}
    rows: List[Dict[str, Any]] = []

    @ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    def _callback(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        title = _text_of(hwnd)
        if not title:
            return True
        pid = w.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value in excluded:
            return True
        exstyle = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        if exstyle & WS_EX_TOOLWINDOW:
            return True
        cls = window_class(hwnd)
        if cls in _SKIP_CLASSES:
            return True
        if is_cloaked(hwnd):
            return True
        rect = window_rect(hwnd)
        if rect is None or rect[2] < 60 or rect[3] < 30:
            return True
        rows.append({
            "hwnd": int(hwnd),
            "title": title,
            "class_name": cls,
            "pid": int(pid.value),
            "app": process_name(pid.value) or cls,
            "bounds": rect,
        })
        return True

    user32.EnumWindows(_callback, 0)
    rows.sort(key=lambda item: (item["app"].lower(), item["title"].lower()))
    return rows


# ---------------------------------------------------------------- window ids

def format_window_id(hwnd: int) -> str:
    return "w:%x" % int(hwnd)


def parse_window_id(window_id: str) -> int:
    text = str(window_id or "").strip().lower()
    if text.startswith("w:"):
        text = text[2:]
    if text.startswith("0x"):
        text = text[2:]
    if not text:
        raise ValueError("empty window_id")
    try:
        return int(text, 16)
    except ValueError as error:
        raise ValueError("malformed window_id %r (expected 'w:<hex>')" % (window_id,)) from error


# ---------------------------------------------------------------- foreground

def _foreground_hwnd() -> int:
    fg = user32.GetForegroundWindow()
    return int(fg) if fg else 0


def force_foreground(hwnd: int) -> bool:
    """Bring ``hwnd`` to the foreground (attaching input threads as needed)."""
    target_hwnd = int(hwnd)
    target = w.HWND(target_hwnd)
    if not user32.IsWindow(target):
        return False
    if _foreground_hwnd() == target_hwnd:
        return True
    if user32.IsIconic(target):
        user32.ShowWindow(target, SW_RESTORE)
    fg = w.HWND(_foreground_hwnd())
    cur = kernel32.GetCurrentThreadId()
    attached: List[int] = []
    for tid in (user32.GetWindowThreadProcessId(target, None),
                user32.GetWindowThreadProcessId(fg, None) if fg.value else 0):
        if tid and tid != cur and tid not in attached:
            if user32.AttachThreadInput(cur, tid, True):
                attached.append(int(tid))
    try:
        user32.BringWindowToTop(target)
        user32.SetForegroundWindow(target)
    finally:
        for tid in attached:
            user32.AttachThreadInput(cur, tid, False)
    time.sleep(0.05)
    return _foreground_hwnd() == target_hwnd


# ---------------------------------------------------------------- input

def _key_input(vk: int, up: bool) -> INPUT:
    item = INPUT()
    item.type = INPUT_KEYBOARD
    item.u.ki = KEYBDINPUT(wVk=int(vk), wScan=0,
                           dwFlags=KEYEVENTF_KEYUP if up else 0,
                           time=0, dwExtraInfo=None)
    return item


def _unicode_input(unit: int, up: bool) -> INPUT:
    item = INPUT()
    item.type = INPUT_KEYBOARD
    flags = KEYEVENTF_UNICODE | (KEYEVENTF_KEYUP if up else 0)
    item.u.ki = KEYBDINPUT(wVk=0, wScan=int(unit), dwFlags=flags, time=0, dwExtraInfo=None)
    return item


def _send_inputs(items: Sequence[INPUT]) -> bool:
    count = len(items)
    if count == 0:
        return True
    array = (INPUT * count)(*items)
    sent = user32.SendInput(count, array, ctypes.sizeof(INPUT))
    return sent == count


_VK = {
    "ctrl": 0x11, "control": 0x11, "alt": 0x12, "shift": 0x10, "win": 0x5B,
    "enter": 0x0D, "return": 0x0D, "tab": 0x09, "esc": 0x1B, "escape": 0x1B,
    "space": 0x20, "backspace": 0x08, "delete": 0x2E, "del": 0x2E,
    "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27,
    "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22,
}
for _index in range(1, 13):
    _VK["f%d" % _index] = 0x6F + _index


def _keys_parts(keys: Any) -> List[str]:
    if isinstance(keys, str):
        text = keys.strip()
        if "+" in text:
            parts = [part.strip() for part in text.split("+") if part.strip()]
        elif " " in text:
            parts = [part.strip() for part in text.split() if part.strip()]
        else:
            parts = [text]
    elif isinstance(keys, (list, tuple)):
        parts = [str(part).strip() for part in keys if str(part).strip()]
    else:
        raise ValueError("keys must be a string or a list of strings")
    if not parts:
        raise ValueError("no keys given")
    return parts


def _parse_keys(keys: Any) -> List[int]:
    out: List[int] = []
    for part in _keys_parts(keys):
        name = part.lower()
        if name in _VK:
            out.append(_VK[name])
        elif len(name) == 1 and name.isalnum():
            out.append(ord(name.upper()))
        else:
            raise ValueError("unknown key %r" % part)
    return out


_KEY_DISPLAY = {
    "ctrl": "Ctrl", "control": "Ctrl", "alt": "Alt", "shift": "Shift", "win": "Win",
    "enter": "Enter", "return": "Enter", "tab": "Tab", "esc": "Esc", "escape": "Esc",
    "space": "Space", "backspace": "Backspace", "delete": "Del", "del": "Del",
    "up": "↑", "down": "↓", "left": "←", "right": "→",
    "home": "Home", "end": "End", "pageup": "PgUp", "pagedown": "PgDn",
}


def keys_display(keys: Any) -> str:
    """Human-readable key chord for the HUD keycap pill (e.g. ``Ctrl + S``)."""
    try:
        parts = _keys_parts(keys)
    except Exception:  # noqa: BLE001 - display helper must never raise
        return str(keys)
    out: List[str] = []
    for part in parts:
        low = part.lower()
        if low in _KEY_DISPLAY:
            out.append(_KEY_DISPLAY[low])
        elif len(part) == 1:
            out.append(part.upper())
        else:
            out.append(part.capitalize())
    return " + ".join(out)


def typing_display(text: str, limit: int = 22) -> str:
    """Short typing pill label, e.g. ``"hello world" · 11 chars``."""
    raw = str(text)
    flat = raw.replace("\r\n", "\n").replace("\r", "\n").replace("\n", " ⏎ ")
    flat = " ".join(flat.split())
    if len(flat) > limit:
        flat = flat[: limit - 1] + "…"
    return '"%s" · %d chars' % (flat, len(raw))


_INPUT_OBSERVER = None
_KEY_OBSERVER = None


def set_input_observer(callback) -> None:
    """Register ``callback(kind, x, y)`` for REAL mouse/keyboard input.

    Called only from ``real_click`` (kind="click"), ``send_keys`` and
    ``send_text`` (kind="keys").  Semantic / window-message actions never
    trigger it, so the HUD can show a dot only when the pointer or keyboard
    was actually used.  Exceptions in the callback are swallowed.
    """
    global _INPUT_OBSERVER
    _INPUT_OBSERVER = callback


def set_key_observer(callback) -> None:
    """Register ``callback(kind, label, x, y)`` for keycap / typing pills.

    ``kind`` is ``"keys"`` (label like ``"Ctrl + S"``) or ``"typing"`` (label
    like ``'"hello" · 5 chars'``).  Same real-input-only contract as the ripple
    observer.
    """
    global _KEY_OBSERVER
    _KEY_OBSERVER = callback


def _observe_input(kind: str, screen_x: Optional[int] = None,
                   screen_y: Optional[int] = None) -> None:
    callback = _INPUT_OBSERVER
    if callback is None:
        return
    try:
        if screen_x is None or screen_y is None:
            point = w.POINT()
            if user32.GetCursorPos(ctypes.byref(point)):
                screen_x, screen_y = int(point.x), int(point.y)
        if screen_x is not None and screen_y is not None:
            callback(kind, int(screen_x), int(screen_y))
    except Exception:  # noqa: BLE001 - visual feedback must never break input
        pass


def _observe_key(kind: str, label: str) -> None:
    callback = _KEY_OBSERVER
    if callback is None:
        return
    try:
        point = w.POINT()
        x, y = 0, 0
        if user32.GetCursorPos(ctypes.byref(point)):
            x, y = int(point.x), int(point.y)
        callback(kind, label, x, y)
    except Exception:  # noqa: BLE001 - visual feedback must never break input
        pass


def send_keys(keys: Any) -> None:
    """Send a key chord, e.g. ``["ctrl", "s"]`` or ``"enter"``."""
    vks = _parse_keys(keys)
    mods, main = vks[:-1], vks[-1]
    items = [_key_input(vk, False) for vk in mods]
    items.append(_key_input(main, False))
    items.append(_key_input(main, True))
    items.extend(_key_input(vk, True) for vk in reversed(mods))
    if not _send_inputs(items):
        raise OSError("SendInput failed for keys (error=%s)" % ctypes.get_last_error())
    _observe_input("keys")
    _observe_key("keys", keys_display(keys))


def send_text(text: str) -> None:
    """Type arbitrary Unicode text into the foreground window."""
    data = str(text).encode("utf-16-le")
    items: List[INPUT] = []
    for offset in range(0, len(data), 2):
        unit = data[offset] | (data[offset + 1] << 8)
        if unit == 0x000A:  # newline -> Enter
            items.append(_key_input(0x0D, False))
            items.append(_key_input(0x0D, True))
            continue
        if unit == 0x000D:
            continue
        items.append(_unicode_input(unit, False))
        items.append(_unicode_input(unit, True))
    _observe_input("keys")
    _observe_key("typing", typing_display(text))
    for start in range(0, len(items), 64):
        if not _send_inputs(items[start:start + 64]):
            raise OSError("SendInput failed while typing (error=%s)" % ctypes.get_last_error())
        time.sleep(0.002)


def post_click(hwnd: int, screen_x: int, screen_y: int) -> Optional[Tuple[int, int]]:
    """Post WM_LBUTTONDOWN/UP to the deepest child window at a screen point.

    Classic Win32 / Qt windows process these messages, so it works without
    moving the user's physical cursor. Returns client coords on success.
    """
    pt = w.POINT(int(screen_x), int(screen_y))
    child = user32.WindowFromPoint(pt)
    if not child:
        return None
    local = w.POINT(int(screen_x), int(screen_y))
    if not user32.ScreenToClient(child, ctypes.byref(local)):
        return None
    lparam = ((int(local.y) & 0xFFFF) << 16) | (int(local.x) & 0xFFFF)
    user32.PostMessageW(child, WM_LBUTTONDOWN, MK_LBUTTON, lparam)
    time.sleep(0.02)
    user32.PostMessageW(child, WM_LBUTTONUP, 0, lparam)
    return (int(local.x), int(local.y))


def move_cursor_eased(screen_x: int, screen_y: int, duration: float = 0.12,
                      steps: int = 8) -> bool:
    """Glide the real cursor along an ease-out cubic path.

    Only used by explicit pointer mode (``pointer_click``): semantic actions
    (Invoke / Value / SelectionItem ...) never touch the cursor at all. A
    single-frame jump looks robotic and can miss hover-sensitive targets;
    ``steps`` intermediate positions over ``duration`` seconds behave like a
    quick human flick.
    """
    point = w.POINT()
    if not user32.GetCursorPos(ctypes.byref(point)):
        return bool(user32.SetCursorPos(int(screen_x), int(screen_y)))
    x0, y0 = int(point.x), int(point.y)
    dx, dy = int(screen_x) - x0, int(screen_y) - y0
    if dx == 0 and dy == 0:
        return True
    steps = max(1, int(steps))
    if duration <= 0 or steps == 1:
        return bool(user32.SetCursorPos(int(screen_x), int(screen_y)))
    for index in range(1, steps + 1):
        t = index / float(steps)
        eased = 1.0 - (1.0 - t) ** 3
        x = x0 + int(round(dx * eased))
        y = y0 + int(round(dy * eased))
        if not user32.SetCursorPos(x, y):
            return False
        if index < steps:
            time.sleep(duration / steps)
    return True


def real_click(screen_x: int, screen_y: int, *, duration: float = 0.12,
               ease: bool = True) -> bool:
    """Move the real cursor (eased) and click (headed fallback for pointer_click)."""
    if ease and duration > 0:
        if not move_cursor_eased(screen_x, screen_y, duration):
            return False
    else:
        if not user32.SetCursorPos(int(screen_x), int(screen_y)):
            return False
    time.sleep(0.02)
    user32.mouse_event(0x0002, 0, 0, 0, None)  # MOUSEEVENTF_LEFTDOWN
    time.sleep(0.02)
    user32.mouse_event(0x0004, 0, 0, 0, None)  # MOUSEEVENTF_LEFTUP
    _observe_input("click", int(screen_x), int(screen_y))
    return True


# ---------------------------------------------------------------- user activity

class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", w.UINT), ("dwTime", w.DWORD)]


user32.GetLastInputInfo.argtypes = [ctypes.POINTER(LASTINPUTINFO)]
user32.GetLastInputInfo.restype = w.BOOL
kernel32.GetTickCount.argtypes = []
kernel32.GetTickCount.restype = w.DWORD


def last_input_tick() -> int:
    """Tick (ms since boot, 32-bit) of the last physical mouse/keyboard input.

    GetLastInputInfo is session-wide, so it also counts our own SendInput
    (the system sees it as real input).  Compare against a recorded floor to
    tell "the person touched the desktop since" — see consent.py.
    """
    info = LASTINPUTINFO()
    info.cbSize = ctypes.sizeof(LASTINPUTINFO)
    if not user32.GetLastInputInfo(ctypes.byref(info)):
        return 0
    return int(info.dwTime)


def tick_now() -> int:
    """GetTickCount() — same 32-bit ms clock as last_input_tick()."""
    return int(kernel32.GetTickCount())