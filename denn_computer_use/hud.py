"""Translucent always-on-top HUD in the top-right corner of the screen.

Shows which mode/backend is currently driving the desktop and the latest
observe/act/result events, so the person watching knows what is happening.

Lifecycle: the panel is **hidden when idle**.  It appears on the first HUD
event, stays visible while an action is running, lingers for a moment after
the result (``DENN_HUD_LINGER_MS``, default 2500 ms) and then disappears on
its own -- an MCP server process can live for hours without leaving a window
on screen.

Effects on the same Tk thread (all click-through, never take focus):
  - ``ripple(x, y, kind)``  transient dot + expanding ring at the pointer
    position for REAL mouse/keyboard input only (``click`` = cyan,
    ``keys`` = amber).  Semantic UIA actions never trigger it.
  - ``capture_frame(True/False)``  yellow border around the whole screen
    while a screen capture / recording is active; ``flash_capture(ms)``
    shows it briefly for a single screenshot.

Implementation: stdlib Tk in a daemon thread + Win32 extended styles for
click-through (WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE |
WS_EX_TOOLWINDOW). It never takes focus and never receives mouse input.
No display / no Tk -> emit() becomes a no-op.
"""
from __future__ import annotations

import gc
import os
import queue
import threading
import time
from dataclasses import dataclass, field
from typing import Any, List, Optional

if os.name == "nt":
    import ctypes
    from ctypes import wintypes

    _user32 = ctypes.windll.user32
    _user32.SetWindowPos.argtypes = [
        wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
        ctypes.c_int, ctypes.c_int, ctypes.c_uint,
    ]
    _user32.SetWindowPos.restype = wintypes.BOOL
    _user32.GetSystemMetrics.argtypes = [ctypes.c_int]
    _user32.GetSystemMetrics.restype = ctypes.c_int
else:  # pragma: no cover - non-Windows
    _user32 = None

# Win32 constants for overlay placement / virtual screen metrics.
_HWND_TOPMOST = -1
_SWP_NOACTIVATE = 0x0010
_SWP_SHOWWINDOW = 0x0040
_SM_XVIRTUALSCREEN = 76
_SM_YVIRTUALSCREEN = 77
_SM_CXVIRTUALSCREEN = 78
_SM_CYVIRTUALSCREEN = 79

TRANSPARENT_KEY = "#010203"      # color-keyed away by Tk (-transparentcolor)
RIPPLE_COLORS = {"click": "#38bdf8", "keys": "#fbbf24"}
FRAME_COLOR = "#facc15"
FRAME_THICKNESS = 6
RIPPLE_SIZE = 76

LEVEL_COLORS = {
    "info": "#cbd5e1",
    "ok": "#86efac",
    "warn": "#fcd34d",
    "error": "#fca5a5",
}
MODE_COLORS = {
    "演示 Fake": "#93c5fd",
    "控件树 UIA": "#93c5fd",
    "控件树 CDP": "#5eead4",
    "窗口消息 Win32": "#fcd34d",
    "截屏视觉": "#fdba74",
}


def _env_flag(name: str, default: bool = True) -> bool:
    value = os.environ.get(name, "").strip().lower()
    if not value:
        return default
    return value not in ("0", "false", "off", "no")


def _env_int(name: str, default: int) -> int:
    try:
        return int(float(os.environ.get(name, "").strip() or default))
    except (TypeError, ValueError):
        return default


@dataclass(frozen=True)
class HudEvent:
    kind: str                  # "mode" | "action" | "result" | "note"
    text: str
    mode: Optional[str] = None
    level: str = "info"        # "info" | "ok" | "warn" | "error"
    ts: float = field(default_factory=time.time)


class Hud:
    """Base sink; subclasses override emit/close and optionally the effects."""

    def emit(self, event: HudEvent) -> None:
        raise NotImplementedError

    def close(self) -> None:
        pass

    # -- visual effects (no-ops by default) -----------------------------
    def ripple(self, x: int, y: int, kind: str = "click") -> None:
        """Transient dot/ring at screen (x, y) for REAL mouse/keyboard input."""
        return None

    def capture_frame(self, on: bool) -> None:
        """Yellow whole-screen border while capture/recording is active."""
        return None

    def flash_capture(self, ms: int = 350) -> None:
        """Show the yellow capture border briefly (one screenshot)."""
        return None


class NullHud(Hud):
    def emit(self, event: HudEvent) -> None:
        return None


class RecordingHud(Hud):
    """Test double: keeps every event (and effect) in order."""

    def __init__(self) -> None:
        self.events: List[HudEvent] = []
        self.effects: List[Any] = []
        self.frame_on = False

    def emit(self, event: HudEvent) -> None:
        self.events.append(event)

    def ripple(self, x: int, y: int, kind: str = "click") -> None:
        self.effects.append(("ripple", int(x), int(y), str(kind)))

    def capture_frame(self, on: bool) -> None:
        self.frame_on = bool(on)
        self.effects.append(("frame", bool(on)))

    def flash_capture(self, ms: int = 350) -> None:
        self.effects.append(("flash", int(ms)))


class TkHud(Hud):
    """Top-right translucent panel (380px wide, click-through, no focus)."""

    WIDTH = 380
    MARGIN = 18
    MAX_LINES = 5

    def __init__(
        self,
        *,
        alpha: float = 0.86,
        width: int = WIDTH,
        margin: int = MARGIN,
        max_lines: int = MAX_LINES,
        linger_ms: Optional[int] = None,
        effects: bool = True,
    ) -> None:
        self._alpha = alpha
        self._width = width
        self._margin = margin
        self._max_lines = max_lines
        if linger_ms is None:
            linger_ms = _env_int("DENN_HUD_LINGER_MS", 2500)
        self._linger_ms = max(200, int(linger_ms))
        self._busy_timeout_ms = max(self._linger_ms, 8000)
        self._effects_enabled = bool(effects) and _env_flag("DENN_HUD_EFFECTS", True)
        self._ripple_enabled = self._effects_enabled and _env_flag("DENN_HUD_RIPPLE", True)
        self._frame_enabled = self._effects_enabled and _env_flag("DENN_HUD_FRAME", True)
        self._q: "queue.Queue[Any]" = queue.Queue()
        self._ready = threading.Event()
        self._closed = threading.Event()
        self._root = None
        self._visible = False
        self._hide_job: Any = None
        self._ripples: List[dict] = []
        self._frame_windows: Optional[List[Any]] = None
        self._frame_visible = False
        self._frame_flash_job: Any = None
        self._effect_error: Optional[str] = None
        self._pump_error: Optional[str] = None
        self._log_lines: List[HudEvent] = []
        self._thread = threading.Thread(target=self._run, name="denn-hud", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=2.0)

    # -- public (any thread) ------------------------------------------
    def emit(self, event: HudEvent) -> None:
        if self._closed.is_set():
            return
        self._q.put(event)

    def ripple(self, x: int, y: int, kind: str = "click") -> None:
        if self._closed.is_set() or not self._ripple_enabled:
            return
        self._q.put(("ripple", int(x), int(y), str(kind or "click")))

    def capture_frame(self, on: bool) -> None:
        if self._closed.is_set() or not self._frame_enabled:
            return
        self._q.put(("frame", bool(on)))

    def flash_capture(self, ms: int = 350) -> None:
        if self._closed.is_set() or not self._frame_enabled:
            return
        self._q.put(("flash", max(50, int(ms))))

    def close(self) -> None:
        if self._closed.is_set():
            return
        self._closed.set()
        self._q.put(None)
        self._thread.join(timeout=2.0)

    # -- Tk thread ------------------------------------------------------
    def _run(self) -> None:
        try:
            import tkinter as tk
        except Exception:
            return
        try:
            root = tk.Tk()
        except Exception:
            return
        try:
            self._build(root, tk)
        except Exception:
            try:
                root.destroy()
            except Exception:
                pass
            return
        self._ready.set()
        try:
            root.mainloop()
        except Exception:
            pass
        finally:
            # Tk objects must be released on the thread that created them,
            # otherwise Tcl_AsyncDelete aborts the process at exit.
            try:
                root.destroy()
            except Exception:
                pass
            self._root = None
            self._status_label = None
            self._mode_label = None
            self._now_label = None
            self._log = None
            self._ripples = []
            self._frame_windows = None
            self._frame_flash_job = None
            self._hide_job = None
            del root
            gc.collect()

    def _build(self, root, tk) -> None:
        self._root = root
        root.withdraw()
        root.overrideredirect(True)
        try:
            root.attributes("-topmost", True)
            root.attributes("-alpha", self._alpha)
        except Exception:
            pass
        bg = "#0f172a"
        root.configure(bg=bg)
        frame = tk.Frame(root, bg=bg, highlightbackground="#334155",
                         highlightthickness=1, padx=12, pady=10)
        frame.pack(fill="both", expand=True)

        header = tk.Frame(frame, bg=bg)
        header.pack(fill="x")
        tk.Label(header, text="denn-computer-use", bg=bg, fg="#e2e8f0",
                 font=("Microsoft YaHei UI", 10, "bold")).pack(side="left")
        self._status_label = tk.Label(header, text="● 待命", bg=bg, fg="#94a3b8",
                                      font=("Microsoft YaHei UI", 9))
        self._status_label.pack(side="right")

        mode_row = tk.Frame(frame, bg=bg)
        mode_row.pack(fill="x", pady=(8, 0))
        tk.Label(mode_row, text="当前模式", bg=bg, fg="#94a3b8",
                 font=("Microsoft YaHei UI", 9)).pack(side="left")
        self._mode_label = tk.Label(mode_row, text="—", bg="#1e293b", fg="#93c5fd",
                                    font=("Microsoft YaHei UI", 9, "bold"), padx=8, pady=1)
        self._mode_label.pack(side="left", padx=(8, 0))

        now_row = tk.Frame(frame, bg=bg)
        now_row.pack(fill="x", pady=(6, 0))
        tk.Label(now_row, text="操作", bg=bg, fg="#94a3b8",
                 font=("Microsoft YaHei UI", 9)).pack(side="left", anchor="n")
        self._now_label = tk.Label(now_row, text="—", bg=bg, fg="#f8fafc",
                                   font=("Microsoft YaHei UI", 10), anchor="w",
                                   justify="left", wraplength=self._width - 90)
        self._now_label.pack(side="left", padx=(8, 0), fill="x", expand=True)

        tk.Frame(frame, bg="#1e293b", height=1).pack(fill="x", pady=(8, 6))

        self._log = tk.Text(frame, height=self._max_lines, width=48, bg=bg,
                            fg=LEVEL_COLORS["info"], bd=0, highlightthickness=0,
                            font=("Microsoft YaHei UI", 9), wrap="none", cursor="arrow")
        self._log.pack(fill="x")
        for level, color in LEVEL_COLORS.items():
            self._log.tag_configure(level, foreground=color)
        self._log.configure(state="disabled")

        tk.Label(frame, text="只读 HUD · 不接收点击 · 不抢焦点", bg=bg, fg="#64748b",
                 font=("Microsoft YaHei UI", 8)).pack(anchor="w", pady=(6, 0))

        root.update_idletasks()
        screen_width = root.winfo_screenwidth()
        self._x = max(0, screen_width - self._width - self._margin)
        self._y = self._margin
        self._fit()
        # Stay hidden until the first event: MCP servers are long-lived, the
        # panel should only appear while something is actually happening.
        root.after(40, self._pump)

    def _fit(self) -> None:
        """Resize the panel to its content (anchored at the top-right corner)."""
        try:
            root = self._root
            root.update_idletasks()
            height = max(120, root.winfo_reqheight())
            root.geometry("%dx%d+%d+%d" % (self._width, height, self._x, self._y))
        except Exception:
            pass

    def _make_click_through(self, root) -> None:
        if os.name != "nt":
            return
        try:
            import ctypes
            user32 = ctypes.windll.user32
            hwnd = user32.GetParent(root.winfo_id()) or root.winfo_id()
            gwl_exstyle = -20
            ex = user32.GetWindowLongW(hwnd, gwl_exstyle)
            for flag in (0x80000, 0x20, 0x80, 0x08000000):
                # LAYERED | TRANSPARENT | TOOLWINDOW | NOACTIVATE
                ex |= flag
            user32.SetWindowLongW(hwnd, gwl_exstyle, ex)
        except Exception:
            pass

    def _pump(self) -> None:
        try:
            while True:
                item = self._q.get_nowait()
                if item is None:
                    try:
                        self._root.quit()
                    except Exception:
                        pass
                    return
                if isinstance(item, HudEvent):
                    try:
                        self._apply(item)
                    except Exception as exc:  # noqa: BLE001 - keep pumping
                        self._pump_error = "%s: %s" % (type(exc).__name__, exc)
                else:
                    self._apply_effect(item)
        except queue.Empty:
            pass
        try:
            self._root.after(40, self._pump)
        except Exception:
            pass

    # -- panel show / auto-hide -----------------------------------------
    def _show(self) -> None:
        if self._visible:
            return
        try:
            root = self._root
            root.attributes("-alpha", self._alpha)
            root.deiconify()
            root.lift()
            self._make_click_through(root)
        except Exception:
            pass
        self._visible = True

    def _arm_hide(self, delay_ms: int) -> None:
        try:
            root = self._root
            if self._hide_job is not None:
                root.after_cancel(self._hide_job)
            self._hide_job = root.after(max(50, int(delay_ms)), self._hide_panel)
        except Exception:
            pass

    def _hide_panel(self) -> None:
        self._hide_job = None
        if not self._visible:
            return
        self._visible = False
        try:
            self._root.withdraw()
        except Exception:
            pass

    def _apply(self, event: HudEvent) -> None:
        self._show()
        if event.mode:
            color = MODE_COLORS.get(event.mode, "#93c5fd")
            self._mode_label.configure(text=event.mode, fg=color)
        if event.kind == "mode":
            self._status_label.configure(text="● 观察中", fg="#93c5fd")
            self._now_label.configure(text=event.text)
        elif event.kind == "action":
            self._status_label.configure(text="● 执行中", fg="#fbbf24")
            self._now_label.configure(text=event.text)
        elif event.kind == "result":
            if event.level == "ok":
                self._status_label.configure(text="● 完成", fg=LEVEL_COLORS["ok"])
            elif event.level in ("error", "warn"):
                self._status_label.configure(text="● 拒绝", fg=LEVEL_COLORS["error"])
            else:
                self._status_label.configure(text="● 就绪", fg="#94a3b8")
            self._now_label.configure(text=event.text)
        self._log_lines.append(event)
        if len(self._log_lines) > self._max_lines:
            self._log_lines = self._log_lines[-self._max_lines:]
        self._log.configure(state="normal")
        self._log.delete("1.0", "end")
        for index, ev in enumerate(self._log_lines):
            if index:
                self._log.insert("end", "\n")
            stamp = time.strftime("%H:%M:%S", time.localtime(ev.ts))
            self._log.insert("end", "%s  %s" % (stamp, ev.text), ev.level)
        self._log.configure(state="disabled")
        self._fit()
        # Linger after the result, then vanish.  While an action is running
        # use a longer safety timeout; the result event resets it.
        if event.kind == "action":
            self._arm_hide(self._busy_timeout_ms)
        else:
            self._arm_hide(self._linger_ms)

    # -- effects: real-input dot/ring + capture border -------------------
    def _apply_effect(self, item: Any) -> None:
        tag = item[0] if item else ""
        try:
            if tag == "ripple":
                self._show_ripple(item[1], item[2], item[3])
            elif tag == "frame":
                self._set_frame(bool(item[1]))
            elif tag == "flash":
                self._set_frame(True)
                if self._frame_flash_job is not None:
                    self._root.after_cancel(self._frame_flash_job)
                self._frame_flash_job = self._root.after(
                    int(item[1]), self._end_capture_flash)
        except Exception as exc:  # noqa: BLE001 - effects must never break the HUD
            self._effect_error = "%s: %s" % (type(exc).__name__, exc)

    def _end_capture_flash(self) -> None:
        self._frame_flash_job = None
        self._set_frame(False)

    def _place_window(self, win: Any, x: int, y: int, w: int, h: int) -> Optional[int]:
        """Map a borderless Toplevel at exact virtual-screen coordinates."""
        hwnd = None
        try:
            win.geometry("%dx%d+%d+%d" % (w, h, max(0, int(x)), max(0, int(y))))
            win.deiconify()
            win.update_idletasks()
        except Exception:
            return None
        try:
            hwnd = _user32.GetParent(win.winfo_id()) or win.winfo_id()
            _user32.SetWindowPos(
                hwnd, _HWND_TOPMOST, int(x), int(y), int(w), int(h),
                _SWP_NOACTIVATE | _SWP_SHOWWINDOW,
            )
        except Exception:
            pass
        return hwnd

    def _show_ripple(self, x: int, y: int, kind: str) -> None:
        if not self._ripple_enabled:
            return
        now = time.time()
        # Coalesce bursts at the same spot (e.g. ctrl+a then typed text).
        for state in list(self._ripples):
            if (state.get("alive") and state.get("kind") == kind
                    and abs(state.get("x", -9999) - x) <= 4
                    and abs(state.get("y", -9999) - y) <= 4
                    and now - state.get("start", 0.0) < 0.18):
                return
        try:
            import tkinter as tk
        except Exception:
            return
        try:
            color = RIPPLE_COLORS.get(kind, RIPPLE_COLORS["click"])
            win = tk.Toplevel(self._root)
            win.withdraw()
            win.overrideredirect(True)
            try:
                win.attributes("-topmost", True)
            except Exception:
                pass
            win.configure(bg=TRANSPARENT_KEY)
            try:
                win.attributes("-transparentcolor", TRANSPARENT_KEY)
            except Exception:
                pass
            canvas = tk.Canvas(win, width=RIPPLE_SIZE, height=RIPPLE_SIZE,
                               bg=TRANSPARENT_KEY, highlightthickness=0, bd=0)
            canvas.pack()
            self._place_window(win, int(x) - RIPPLE_SIZE // 2,
                               int(y) - RIPPLE_SIZE // 2, RIPPLE_SIZE, RIPPLE_SIZE)
            self._make_click_through(win)
            center = RIPPLE_SIZE // 2
            # Solid dot ("原点") + expanding ring.
            canvas.create_oval(center - 3, center - 3, center + 3, center + 3,
                               fill="#ffffff", outline=color, width=1)
            ring = canvas.create_oval(center - 5, center - 5, center + 5, center + 5,
                                      outline=color, width=3)
            state = {
                "win": win, "canvas": canvas, "ring": ring,
                "cx": center, "cy": center, "kind": kind, "x": int(x), "y": int(y),
                "step": 0, "start": now, "alive": True,
            }
            self._ripples.append(state)
            self._animate_ripple(state)
        except Exception:
            pass

    def _animate_ripple(self, state: dict) -> None:
        try:
            canvas = state["canvas"]
            c = state["cx"]
            radius = 6 + state["step"] * 3.2
            width = max(1, 3 - state["step"] // 3)
            canvas.coords(state["ring"], c - radius, c - radius, c + radius, c + radius)
            canvas.itemconfigure(state["ring"], width=width)
            state["step"] += 1
            if state["step"] > 9:
                state["alive"] = False
                try:
                    state["win"].destroy()
                except Exception:
                    pass
                try:
                    self._ripples.remove(state)
                except ValueError:
                    pass
                return
            self._root.after(28, lambda: self._animate_ripple(state))
        except Exception:
            state["alive"] = False
            try:
                state["win"].destroy()
            except Exception:
                pass

    def _screen_rect(self):
        try:
            w = int(_user32.GetSystemMetrics(_SM_CXVIRTUALSCREEN))
            h = int(_user32.GetSystemMetrics(_SM_CYVIRTUALSCREEN))
            if w > 0 and h > 0:
                return (int(_user32.GetSystemMetrics(_SM_XVIRTUALSCREEN)),
                        int(_user32.GetSystemMetrics(_SM_YVIRTUALSCREEN)), w, h)
        except Exception:
            pass
        try:
            return 0, 0, int(self._root.winfo_screenwidth()), int(self._root.winfo_screenheight())
        except Exception:
            return None

    def _set_frame(self, on: bool) -> None:
        if not self._frame_enabled:
            return
        if not on:
            self._frame_visible = False
            for win in (self._frame_windows or []):
                try:
                    win.withdraw()
                except Exception:
                    pass
            return
        rect = self._screen_rect()
        if not rect:
            return
        try:
            import tkinter as tk
        except Exception:
            return
        if self._frame_windows is None:
            self._frame_windows = []
            for _ in range(4):
                win = tk.Toplevel(self._root)
                win.withdraw()
                win.overrideredirect(True)
                win.configure(bg=FRAME_COLOR)
                try:
                    win.attributes("-topmost", True)
                except Exception:
                    pass
                self._frame_windows.append(win)
        x, y, w, h = rect
        t = FRAME_THICKNESS
        boxes = (
            (x, y, w, t),               # top
            (x, y + h - t, w, t),       # bottom
            (x, y, t, h),               # left
            (x + w - t, y, t, h),       # right
        )
        for win, (bx, by, bw, bh) in zip(self._frame_windows, boxes):
            try:
                self._place_window(win, bx, by, bw, bh)
                win.lift()
                self._make_click_through(win)
            except Exception:
                pass
        self._frame_visible = True