"""Global hotkey (default ``Ctrl+Alt+P``) to toggle the pause flag.

RegisterHotKey on a dedicated thread with a PeekMessage loop — no low-level
keyboard hook.  The same loop polls ``control.json`` so a pause/resume made by
another process (CLI / another MCP) still reaches this process' HUD.

If the chord is already owned by another program, registration fails and the
listener just keeps polling; the hotkey then simply does nothing from here
(another process holding it will still toggle the shared state).
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import os
import threading
import time
from typing import Callable, Optional, Tuple

DEFAULT_HOTKEY = "ctrl+alt+p"
#: Tried in order when no explicit chord is configured (another app may own Ctrl+Alt+P).
DEFAULT_CANDIDATES = ("ctrl+alt+p", "ctrl+alt+shift+p", "ctrl+alt+f9", "ctrl+shift+f10")
WM_HOTKEY = 0x0312
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000
PM_REMOVE = 0x0001
_HOTKEY_ID = 0x44454E4E  # 'DENN'
_LABELS = {"ctrl": "Ctrl", "control": "Ctrl", "alt": "Alt", "shift": "Shift",
           "win": "Win", "super": "Win"}

# Last started listener's outcome (module-level so status can show it without wiring).
_ACTIVE = {"spec": "", "registered": False, "note": ""}


def display_hotkey(spec: str) -> str:
    """``'ctrl+alt+shift+p'`` -> ``'Ctrl+Alt+Shift+P'`` for logs / HUD / status."""
    parts = [p.strip() for p in (spec or "").split("+") if p.strip()]
    return "+".join(_LABELS.get(p.lower(), p.upper() if len(p) == 1 else p.capitalize()) for p in parts)


def active_status() -> str:
    """One line for ``status``: the chord actually registered (or why none is)."""
    if not _ACTIVE["spec"] and not _ACTIVE["note"]:
        return "not started"
    if _ACTIVE["registered"]:
        text = "%s (registered)" % display_hotkey(_ACTIVE["spec"])
        if _ACTIVE["note"]:
            text += " — " + _ACTIVE["note"]
        return text
    return "unavailable: %s" % (_ACTIVE["note"] or "not registered")


def parse_hotkey(spec: str) -> Tuple[int, int]:
    """``'ctrl+alt+p'`` -> (modifiers, virtual-key). Raises ValueError on bad specs."""
    text = (spec or "").strip().lower()
    if not text:
        raise ValueError("empty hotkey")
    mods = 0
    key: Optional[int] = None
    for part in [p.strip() for p in text.split("+") if p.strip()]:
        if part in ("ctrl", "control"):
            mods |= MOD_CONTROL
        elif part == "alt":
            mods |= MOD_ALT
        elif part == "shift":
            mods |= MOD_SHIFT
        elif part in ("win", "super"):
            mods |= MOD_WIN
        elif len(part) == 1 and part.isalnum():
            key = ord(part.upper())
        elif part.startswith("f") and part[1:].isdigit() and 1 <= int(part[1:]) <= 24:
            key = 0x70 + int(part[1:]) - 1
        else:
            raise ValueError("unknown hotkey part: %r" % part)
    if key is None:
        raise ValueError("hotkey needs a key: %r" % spec)
    return mods | MOD_NOREPEAT, key


class HotkeyListener:
    """Background thread: global hotkey -> ``callback()``; optional ``on_poll()`` tick."""

    def __init__(
        self,
        callback: Callable[[], None],
        spec: Optional[str] = None,
        on_poll: Optional[Callable[[], None]] = None,
        poll_interval: float = 0.1,
    ) -> None:
        self.callback = callback
        self.on_poll = on_poll
        env_spec = os.environ.get("DENN_PAUSE_HOTKEY", "").strip()
        if spec:
            self.candidates = [spec]
        elif env_spec:
            self.candidates = [env_spec]
        else:
            self.candidates = list(DEFAULT_CANDIDATES)
        self.spec = self.candidates[0]
        self.poll_interval = float(poll_interval)
        self.registered = False
        self.error = ""
        self.thread_id: Optional[int] = None
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self) -> "HotkeyListener":
        if os.name != "nt":
            return self
        if self._thread is not None and self._thread.is_alive():
            return self
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="denn-hotkey", daemon=True)
        self._thread.start()
        return self

    def stop(self, timeout: float = 1.0) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout)

    # -- thread body -----------------------------------------------------
    def _register(self, user32) -> str:
        """Register the first free candidate; returns a fallback note ('' if the first worked)."""
        first_error = ""
        for index, candidate in enumerate(self.candidates):
            try:
                mods, vk = parse_hotkey(candidate)
            except ValueError as exc:
                if not first_error:
                    first_error = str(exc)
                self.error = str(exc)
                continue
            try:
                ok = bool(user32.RegisterHotKey(None, _HOTKEY_ID, mods, vk))
                err = ctypes.get_last_error()
            except Exception as exc:  # pragma: no cover - defensive
                self.error = str(exc)
                return ""
            if ok:
                self.spec = candidate
                self.registered = True
                self.error = ""
                if index == 0:
                    return ""
                return "fallback: %s taken (%s)" % (self.candidates[0], first_error or "error 1409")
            if not first_error:
                first_error = "error %d" % err
            self.error = "RegisterHotKey failed for %s (error %d)" % (candidate, err)
        return ""

    def _run(self) -> None:
        try:
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            user32.PeekMessageW.argtypes = [
                ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT, wt.UINT]
            user32.PeekMessageW.restype = wt.BOOL
            user32.RegisterHotKey.argtypes = [wt.HWND, ctypes.c_int, wt.UINT, wt.UINT]
            user32.RegisterHotKey.restype = wt.BOOL
            user32.UnregisterHotKey.argtypes = [wt.HWND, ctypes.c_int]
            user32.UnregisterHotKey.restype = wt.BOOL
        except Exception as exc:  # pragma: no cover - non-Windows
            self.error = str(exc)
            self._poll_only()
            return

        self.thread_id = ctypes.WinDLL("kernel32").GetCurrentThreadId()
        note = self._register(user32)
        _ACTIVE.update(spec=self.spec if self.registered else "",
                       registered=self.registered, note=note or self.error)
        try:
            from . import control
            # Keep the pause banner honest: show the chord that actually works.
            control.set_hotkey_label(display_hotkey(self.spec) if self.registered else "denn-cu resume")
        except Exception:
            pass

        msg = wt.MSG()
        last_poll = 0.0
        try:
            while not self._stop.is_set():
                while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, PM_REMOVE):
                    if msg.message == WM_HOTKEY and int(msg.wParam) == _HOTKEY_ID:
                        try:
                            self.callback()
                        except Exception:
                            pass
                now = time.time()
                if self.on_poll is not None and (now - last_poll) >= self.poll_interval:
                    last_poll = now
                    try:
                        self.on_poll()
                    except Exception:
                        pass
                time.sleep(0.04)
        finally:
            if self.registered:
                try:
                    user32.UnregisterHotKey(None, _HOTKEY_ID)
                except Exception:
                    pass
                self.registered = False

    def _poll_only(self) -> None:
        while not self._stop.is_set():
            if self.on_poll is not None:
                try:
                    self.on_poll()
                except Exception:
                    pass
            time.sleep(max(self.poll_interval, 0.05))