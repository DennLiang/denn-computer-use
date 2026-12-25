"""Translucent always-on-top HUD in the top-right corner of the screen.

Shows which mode/backend is currently driving the desktop and the latest
observe/act/result events, so the person watching knows what is happening.

Lifecycle: the panel is **hidden when idle**.  It appears on the first HUD
event, stays visible while an action is running, lingers for a moment after
the result (``DENN_HUD_LINGER_MS``, default 2500 ms) and then disappears on
its own -- an MCP server process can live for hours without leaving a window
on screen.

Visual layers (all click-through, never take focus, and all excluded from
screen capture with ``WDA_EXCLUDEFROMCAPTURE`` so screenshots stay clean):
  - Panel        top-right translucent card, more transparent by default
                 (``alpha=0.66`` / ``DENN_HUD_ALPHA``), accent-tinted per
                 session / vdesk (``identity``, ``accent``, ``DENN_HUD_LABEL``,
                 ``DENN_HUD_ACCENT``) so parallel conversations are easy to tell
                 apart.
  - Glow         soft rainbow "breathing" gradient around the whole screen
                 edge while the panel is active (``DENN_HUD_GLOW=0`` to disable).
  - Ripple       ``ripple(x, y, kind)``  soft dot + multi-layer halo at the
                 pointer for REAL mouse/keyboard input only (``click`` = cyan,
                 ``keys`` = amber).  Semantic UIA actions never trigger it.
  - Keycap       ``keycap(text, kind, x, y)``  keycap pill for ``press``/``key``
                 or a typing line for keyboard ``type`` right next to the
                 pointer (``DENN_HUD_KEYCAP=0`` to disable).
  - Highlight    ``highlight(bounds, kind)``  glowing outline around the target
                 element of a semantic action, fades out quickly.
  - Capture      ``capture_frame(True/False)``  yellow gradient border around
                 the whole screen while a screen capture / recording is active;
                 ``flash_capture(ms)`` shows it briefly for one screenshot.

Implementation: stdlib Tk in a daemon thread + Win32 extended styles for
click-through (WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE |
WS_EX_TOOLWINDOW). It never takes focus and never receives mouse input.
No display / no Tk -> emit() becomes a no-op.
"""
from __future__ import annotations

import colorsys
import gc
import math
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
_SWP_NOSIZE = 0x0001
_SWP_NOMOVE = 0x0002
_SWP_NOACTIVATE = 0x0010
_SWP_SHOWWINDOW = 0x0040
_SM_XVIRTUALSCREEN = 76
_SM_YVIRTUALSCREEN = 77
_SM_CXVIRTUALSCREEN = 78
_SM_CYVIRTUALSCREEN = 79
_WDA_EXCLUDEFROMCAPTURE = 0x00000011

TRANSPARENT_KEY = "#010203"      # color-keyed away by Tk (-transparentcolor)
RIPPLE_COLORS = {"click": "#38bdf8", "keys": "#fbbf24"}
RIPPLE_SIZE = 120
RIPPLE_FRAMES = 16
RIPPLE_INTERVAL_MS = 24

# Yellow capture border: 16px total, solid bright outer band fading inward
# through progressively sparser stipple patterns (true alpha-like gradient
# because the holes show the color-keyed transparent background).
FRAME_COLOR = "#facc15"
FRAME_OUTER = "#fde047"
FRAME_THICKNESS = 16
FRAME_BANDS = (
    (4, FRAME_OUTER, ""),
    (3, FRAME_COLOR, "gray75"),
    (3, FRAME_COLOR, "gray50"),
    (3, FRAME_COLOR, "gray25"),
    (3, FRAME_COLOR, "gray12"),
)

# Rainbow breathing edge glow while the agent is driving.
GLOW_THICKNESS = 15
GLOW_BANDS = (
    (3, ""),        # outer solid
    (3, "gray75"),
    (4, "gray50"),
    (5, "gray25"),  # fades toward the screen interior
)
GLOW_INTERVAL_MS = 90

LEVEL_COLORS = {
    "info": "#cbd5e1",
    "ok": "#86efac",
    "warn": "#fcd34d",
    "error": "#fca5a5",
}
MODE_COLORS = {
    "Demo Fake": "#93c5fd",
    "UIA tree": "#93c5fd",
    "CDP tree": "#5eead4",
    "Win32 messages": "#fcd34d",
    "Vision fallback": "#fdba74",
}

# Distinct accent colours for parallel conversations / vdesk hosts.
ACCENT_PALETTE = (
    "#38bdf8",  # sky
    "#a78bfa",  # violet
    "#34d399",  # emerald
    "#fbbf24",  # amber
    "#fb7185",  # rose
    "#2dd4bf",  # teal
    "#f97316",  # orange
    "#e879f9",  # fuchsia
    "#60a5fa",  # blue
)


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


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, "").strip() or default)
    except (TypeError, ValueError):
        return default


def _stable_hash(text: str) -> int:
    value = 0
    for ch in str(text):
        value = (value * 131 + ord(ch)) & 0xFFFFFFFF
    return value


def resolve_identity(identity: Optional[str] = None, label: Optional[str] = None,
                     accent: Optional[str] = None) -> tuple:
    """Return ``(short_label, accent_hex)`` for the HUD panel.

    Precedence for the label: explicit ``label`` -> ``DENN_HUD_LABEL`` -> vdesk
    env (``VDESK_NAME`` / ``VDESK_PORT``) -> last 4 chars of the session id ->
    ``demo``.  The accent colour comes from ``accent`` -> ``DENN_HUD_ACCENT`` ->
    a stable palette entry keyed by the identity string.
    """
    text = (label or os.environ.get("DENN_HUD_LABEL", "") or "").strip()
    if not text:
        vdesk_name = (os.environ.get("VDESK_NAME", "") or "").strip()
        vdesk_port = (os.environ.get("VDESK_PORT", "") or "").strip()
        if vdesk_name and vdesk_port:
            text = "vdesk:%s(%s)" % (vdesk_name, vdesk_port)
        elif vdesk_name:
            text = "vdesk:%s" % vdesk_name
        elif vdesk_port:
            text = "vdesk:%s" % vdesk_port
    if not text and identity:
        text = "#" + str(identity)[-4:]
    if not text:
        text = "demo"
    color = (accent or os.environ.get("DENN_HUD_ACCENT", "") or "").strip()
    if not color:
        seed = str(identity or text)
        color = ACCENT_PALETTE[_stable_hash(seed) % len(ACCENT_PALETTE)]
    return text[:18], color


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
        """Soft dot + halo at screen (x, y) for REAL mouse/keyboard input."""
        return None

    def keycap(self, text: str, kind: str = "keys", x: Optional[int] = None,
               y: Optional[int] = None) -> None:
        """Keycap pill (``kind="keys"``) or typing line (``kind="typing"``)."""
        return None

    def highlight(self, bounds: Any, kind: str = "click", label: str = "") -> None:
        """Glowing outline around (x, y, w, h) of a semantic action target."""
        return None

    def capture_frame(self, on: bool) -> None:
        """Yellow whole-screen border while capture/recording is active."""
        return None

    def flash_capture(self, ms: int = 350) -> None:
        """Show the yellow capture border briefly (one screenshot)."""
        return None

    def set_paused(self, on: bool, text: str = "") -> None:
        """Persistent pause banner (panel stays visible while ``on``)."""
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
        self.paused = False

    def emit(self, event: HudEvent) -> None:
        self.events.append(event)

    def ripple(self, x: int, y: int, kind: str = "click") -> None:
        self.effects.append(("ripple", int(x), int(y), str(kind)))

    def keycap(self, text: str, kind: str = "keys", x: Optional[int] = None,
               y: Optional[int] = None) -> None:
        self.effects.append(("keycap", str(kind), str(text)))

    def highlight(self, bounds: Any, kind: str = "click", label: str = "") -> None:
        values = tuple(int(v) for v in bounds)
        self.effects.append(("highlight",) + values + (str(kind),))

    def capture_frame(self, on: bool) -> None:
        self.frame_on = bool(on)
        self.effects.append(("frame", bool(on)))

    def flash_capture(self, ms: int = 350) -> None:
        self.effects.append(("flash", int(ms)))

    def set_paused(self, on: bool, text: str = "") -> None:
        self.paused = bool(on)
        self.effects.append(("paused", bool(on), str(text or "")))


class TkHud(Hud):
    """Top-right translucent panel (380px wide, click-through, no focus)."""

    WIDTH = 380
    MARGIN = 18
    MAX_LINES = 5

    def __init__(
        self,
        *,
        alpha: Optional[float] = None,
        width: int = WIDTH,
        margin: int = MARGIN,
        max_lines: int = MAX_LINES,
        linger_ms: Optional[int] = None,
        effects: bool = True,
        identity: Optional[str] = None,
        label: Optional[str] = None,
        accent: Optional[str] = None,
        glow: Optional[bool] = None,
    ) -> None:
        if alpha is None:
            alpha = _env_float("DENN_HUD_ALPHA", 0.66)
        self._alpha = min(0.95, max(0.35, float(alpha)))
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
        self._keycap_enabled = self._effects_enabled and _env_flag("DENN_HUD_KEYCAP", True)
        self._highlight_enabled = self._effects_enabled and _env_flag("DENN_HUD_HIGHLIGHT", True)
        # WDA_EXCLUDEFROMCAPTURE keeps every overlay out of screenshots and
        # screen recordings; DENN_HUD_EXCLUDE=0 is only for visual previews.
        self._exclude_enabled = _env_flag("DENN_HUD_EXCLUDE", True)
        if glow is None:
            self._glow_enabled = self._effects_enabled and _env_flag("DENN_HUD_GLOW", True)
        else:
            self._glow_enabled = self._effects_enabled and bool(glow)
        self.label, self.accent = resolve_identity(identity, label, accent)

        self._q: "queue.Queue[Any]" = queue.Queue()
        self._ready = threading.Event()
        self._closed = threading.Event()
        self._root = None
        self._visible = False
        self._last_fg = None
        self._paused = False
        self._hide_job: Any = None
        self._ripples: List[dict] = []
        self._highlights: List[dict] = []
        self._frame_windows: Optional[List[Any]] = None
        self._frame_boxes: List[Any] = []
        self._frame_visible = False
        self._frame_hold = False
        self._frame_alpha = 0.0
        self._frame_fade_gen = 0
        self._frame_flash_job: Any = None
        self._glow_windows: Optional[List[Any]] = None
        self._glow_items: List[Any] = []
        self._glow_boxes: List[Any] = []
        self._glow_job: Any = None
        self._glow_alpha = 0.0
        self._glow_start = 0.0
        self._keycap: Optional[dict] = None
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

    def keycap(self, text: str, kind: str = "keys", x: Optional[int] = None,
               y: Optional[int] = None) -> None:
        if self._closed.is_set() or not self._keycap_enabled:
            return
        self._q.put(("keycap", str(text), str(kind or "keys"),
                     None if x is None else int(x), None if y is None else int(y)))

    def highlight(self, bounds: Any, kind: str = "click", label: str = "") -> None:
        if self._closed.is_set() or not self._highlight_enabled:
            return
        try:
            values = [int(v) for v in bounds]
        except (TypeError, ValueError):
            return
        if len(values) != 4:
            return
        self._q.put(("highlight",) + tuple(values) + (str(kind or "click"), str(label or "")))

    def capture_frame(self, on: bool) -> None:
        if self._closed.is_set() or not self._frame_enabled:
            return
        self._q.put(("frame", bool(on)))

    def flash_capture(self, ms: int = 350) -> None:
        if self._closed.is_set() or not self._frame_enabled:
            return
        self._q.put(("flash", max(50, int(ms))))

    def set_paused(self, on: bool, text: str = "") -> None:
        if self._closed.is_set():
            return
        self._q.put(("paused", bool(on), str(text or "")))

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
            self._identity_label = None
            self._log = None
            self._ripples = []
            self._highlights = []
            self._frame_windows = None
            self._frame_boxes = []
            self._glow_windows = None
            self._glow_items = []
            self._glow_boxes = []
            self._keycap = None
            self._frame_flash_job = None
            self._hide_job = None
            self._glow_job = None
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
        accent = self.accent
        root.configure(bg=bg)
        frame = tk.Frame(root, bg=bg, highlightbackground=accent,
                         highlightthickness=1, padx=12, pady=10)
        frame.pack(fill="both", expand=True)

        header = tk.Frame(frame, bg=bg)
        header.pack(fill="x")
        tk.Label(header, text="denn-computer-use", bg=bg, fg="#f8fafc",
                 font=("Segoe UI", 10, "bold")).pack(side="left")
        self._identity_label = tk.Label(
            header, text=self.label, bg="#1e293b", fg=accent,
            font=("Segoe UI", 8, "bold"), padx=6, pady=0)
        self._identity_label.pack(side="left", padx=(7, 0))
        self._status_label = tk.Label(header, text="● Idle", bg=bg, fg="#94a3b8",
                                      font=("Segoe UI", 9))
        self._status_label.pack(side="right")

        mode_row = tk.Frame(frame, bg=bg)
        mode_row.pack(fill="x", pady=(8, 0))
        tk.Label(mode_row, text="Mode", bg=bg, fg="#94a3b8",
                 font=("Segoe UI", 9)).pack(side="left")
        self._mode_label = tk.Label(mode_row, text="—", bg="#1e293b", fg="#93c5fd",
                                    font=("Segoe UI", 9, "bold"), padx=8, pady=1,
                                    highlightbackground=accent, highlightthickness=1)
        self._mode_label.pack(side="left", padx=(8, 0))

        now_row = tk.Frame(frame, bg=bg)
        now_row.pack(fill="x", pady=(6, 0))
        tk.Label(now_row, text="Action", bg=bg, fg="#94a3b8",
                 font=("Segoe UI", 9)).pack(side="left", anchor="n")
        self._now_label = tk.Label(now_row, text="—", bg=bg, fg="#f8fafc",
                                   font=("Segoe UI", 10), anchor="w",
                                   justify="left", wraplength=self._width - 90)
        self._now_label.pack(side="left", padx=(8, 0), fill="x", expand=True)

        tk.Frame(frame, bg="#334155", height=1).pack(fill="x", pady=(8, 6))

        self._log = tk.Text(frame, height=self._max_lines, width=48, bg=bg,
                            fg=LEVEL_COLORS["info"], bd=0, highlightthickness=0,
                            font=("Segoe UI", 9), wrap="none", cursor="arrow")
        self._log.pack(fill="x")
        for level, color in LEVEL_COLORS.items():
            self._log.tag_configure(level, foreground=color)
        self._log.configure(state="disabled")

        tk.Label(frame, text="Read-only HUD · click-through · never steals focus", bg=bg, fg="#94a3b8",
                 font=("Segoe UI", 8)).pack(anchor="w", pady=(6, 0))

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
            height = max(120, root.winfo_reqheight() + 6)
            root.geometry("%dx%d+%d+%d" % (self._width, height, self._x, self._y))
        except Exception:
            pass

    def _make_click_through(self, root) -> None:
        if os.name != "nt":
            return
        try:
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

    def _exclude_from_capture(self, win) -> None:
        """Keep overlay windows out of screenshots / screen recordings."""
        if os.name != "nt" or not self._exclude_enabled:
            return
        try:
            user32 = ctypes.windll.user32
            hwnd = user32.GetParent(win.winfo_id()) or win.winfo_id()
            user32.SetWindowDisplayAffinity(hwnd, _WDA_EXCLUDEFROMCAPTURE)
        except Exception:
            pass

    def _pump(self) -> None:
        try:
            # Keep the panel above topmost applications: any focus change can
            # raise an activated topmost window above the overlay, so put the
            # panel back at the top of the topmost band when that happens.
            if self._visible and os.name == "nt":
                try:
                    fg = ctypes.windll.user32.GetForegroundWindow()
                    if fg != self._last_fg:
                        self._last_fg = fg
                        self._reassert_topmost()
                except Exception:
                    pass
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

    def _reassert_topmost(self) -> None:
        if os.name != "nt" or not self._visible or self._root is None:
            return
        try:
            user32 = ctypes.windll.user32
            hwnd = user32.GetParent(self._root.winfo_id()) or self._root.winfo_id()
            user32.SetWindowPos(
                hwnd, _HWND_TOPMOST, 0, 0, 0, 0,
                _SWP_NOMOVE | _SWP_NOSIZE | _SWP_NOACTIVATE | _SWP_SHOWWINDOW)
        except Exception:
            pass

    # -- panel show / auto-hide -----------------------------------------
    def _show(self) -> None:
        if not self._visible:
            try:
                root = self._root
                root.attributes("-alpha", self._alpha)
                root.deiconify()
                root.lift()
                self._make_click_through(root)
                self._exclude_from_capture(root)
            except Exception:
                pass
            self._visible = True
            self._last_fg = None
            # Re-assert topmost after deiconify: Tk can place a re-shown
            # window below another topmost window (e.g. a fullscreen app
            # launched before the MCP server), hiding the HUD panel while
            # freshly-created effect windows still appear above it.
            self._reassert_topmost()
            self._start_glow()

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
        if self._paused or not self._visible:
            return
        self._visible = False
        try:
            self._root.withdraw()
        except Exception:
            pass
        # The glow tick notices self._visible is False and fades itself out.

    def _set_paused(self, on: bool, text: str = "") -> None:
        """Persistent pause banner: the panel stays visible until resumed,
        but the rainbow driving glow is stopped (paused means AI is idle)."""
        self._paused = bool(on)
        if on:
            self._show()
            try:
                if self._hide_job is not None:
                    self._root.after_cancel(self._hide_job)
                self._hide_job = None
                self._status_label.configure(text="● Paused · AI idle", fg="#fbbf24")
                self._now_label.configure(text=text or "⏸ Desktop control paused · press Ctrl+Alt+P to resume")
            except Exception:
                pass
            self._fit()
        else:
            try:
                self._status_label.configure(text="● Ready", fg="#94a3b8")
                self._now_label.configure(text=text or "Desktop control resumed")
            except Exception:
                pass
            self._fit()
            if self._visible:
                self._start_glow()
                self._arm_hide(self._linger_ms)

    def _apply(self, event: HudEvent) -> None:
        self._show()
        if event.mode:
            color = MODE_COLORS.get(event.mode, self.accent)
            self._mode_label.configure(text=event.mode, fg=color)
        if self._paused:
            # Keep the persistent "● Paused" banner; still show the latest text.
            if event.kind == "result":
                self._now_label.configure(text=event.text)
        elif event.kind == "mode":
            self._status_label.configure(text="● Observing", fg=self.accent)
            self._now_label.configure(text=event.text)
        elif event.kind == "action":
            self._status_label.configure(text="● Acting", fg="#fbbf24")
            self._now_label.configure(text=event.text)
        elif event.kind == "result":
            if event.level == "ok":
                self._status_label.configure(text="● Done", fg=LEVEL_COLORS["ok"])
            elif event.level in ("error", "warn"):
                self._status_label.configure(text="● Refused", fg=LEVEL_COLORS["error"])
            else:
                self._status_label.configure(text="● Ready", fg="#94a3b8")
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
        self._reassert_topmost()
        if self._paused:
            return  # stay visible while paused; resume re-arms the hide timer
        # Linger after the result, then vanish.  While an action is running
        # use a longer safety timeout; the result event resets it.
        if event.kind == "action":
            self._arm_hide(self._busy_timeout_ms)
        else:
            self._arm_hide(self._linger_ms)

    # -- effects dispatch -------------------------------------------------
    def _apply_effect(self, item: Any) -> None:
        tag = item[0] if item else ""
        try:
            if tag == "ripple":
                self._show_ripple(item[1], item[2], item[3])
            elif tag == "keycap":
                self._show_keycap(item[1], item[2], item[3], item[4])
            elif tag == "highlight":
                self._show_highlight(item[1], item[2], item[3], item[4], item[5], item[6])
            elif tag == "frame":
                on = bool(item[1])
                self._frame_hold = on
                if self._frame_flash_job is not None:
                    try:
                        self._root.after_cancel(self._frame_flash_job)
                    except Exception:
                        pass
                    self._frame_flash_job = None
                if on:
                    self._frame_show()
                else:
                    self._frame_hide_animated()
            elif tag == "flash":
                if not self._frame_hold:
                    self._frame_show()
                    if self._frame_flash_job is not None:
                        try:
                            self._root.after_cancel(self._frame_flash_job)
                        except Exception:
                            pass
                    self._frame_flash_job = self._root.after(
                        int(item[1]), self._end_capture_flash)
            elif tag == "paused":
                self._set_paused(bool(item[1]), str(item[2]))
        except Exception as exc:  # noqa: BLE001 - effects must never break the HUD
            self._effect_error = "%s: %s" % (type(exc).__name__, exc)

    def _end_capture_flash(self) -> None:
        self._frame_flash_job = None
        if not self._frame_hold:
            self._frame_hide_animated()

    # -- shared window placement ------------------------------------------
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

    # -- real-input soft ripple -------------------------------------------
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
            self._exclude_from_capture(win)
            center = RIPPLE_SIZE // 2
            r0 = 4.0
            # Soft multi-layer halo (stipple fades to transparent) + crisp core.
            halo = canvas.create_oval(center - r0 - 7, center - r0 - 7, center + r0 + 7, center + r0 + 7,
                                      outline=color, width=10, stipple="gray12")
            ring2 = canvas.create_oval(center - r0 - 4, center - r0 - 4, center + r0 + 4, center + r0 + 4,
                                       outline=color, width=7, stipple="gray25")
            ring1 = canvas.create_oval(center - r0 - 1, center - r0 - 1, center + r0 + 1, center + r0 + 1,
                                       outline=color, width=5, stipple="gray50")
            core = canvas.create_oval(center - r0, center - r0, center + r0, center + r0,
                                      outline=color, width=3)
            dot_glow = canvas.create_oval(center - 7, center - 7, center + 7, center + 7,
                                          fill=color, outline="", stipple="gray50")
            dot = canvas.create_oval(center - 4, center - 4, center + 4, center + 4,
                                     fill="#ffffff", outline=color, width=1)
            state = {
                "win": win, "canvas": canvas,
                "halo": halo, "ring2": ring2, "ring1": ring1, "core": core,
                "dot_glow": dot_glow, "dot": dot,
                "c": center, "kind": kind, "x": int(x), "y": int(y),
                "step": 0, "start": now, "alive": True,
            }
            self._ripples.append(state)
            self._animate_ripple(state)
        except Exception:
            pass

    def _animate_ripple(self, state: dict) -> None:
        try:
            canvas = state["canvas"]
            c = state["c"]
            step = int(state["step"])
            t = min(1.0, step / float(RIPPLE_FRAMES))
            ease = 1.0 - (1.0 - t) ** 2            # fast start, gentle end
            radius = 5.0 + ease * 39.0
            shrink = 1.0 - 0.62 * t
            layers = (
                ("halo", 7.5, 10, 3),
                ("ring2", 4.2, 7, 2),
                ("ring1", 1.6, 5, 1),
                ("core", 0.0, 3, 1),
            )
            for key, extra, base_width, min_width in layers:
                r = radius + extra
                canvas.coords(state[key], c - r, c - r, c + r, c + r)
                canvas.itemconfigure(state[key], width=max(min_width, int(round(base_width * shrink))))
            dot_r = max(2.0, 4.6 - 2.4 * t)
            glow_r = dot_r + 4.0
            canvas.coords(state["dot_glow"], c - glow_r, c - glow_r, c + glow_r, c + glow_r)
            canvas.coords(state["dot"], c - dot_r, c - dot_r, c + dot_r, c + dot_r)
            alpha = (1.0 - t) ** 1.5
            try:
                state["win"].attributes("-alpha", max(0.0, alpha))
            except Exception:
                pass
            state["step"] = step + 1
            if step >= RIPPLE_FRAMES:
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
            self._root.after(RIPPLE_INTERVAL_MS, lambda: self._animate_ripple(state))
        except Exception:
            state["alive"] = False
            try:
                state["win"].destroy()
            except Exception:
                pass

    # -- keycap / typing pill ---------------------------------------------
    def _cursor_pos(self) -> tuple:
        try:
            if _user32 is not None:
                point = wintypes.POINT()
                if _user32.GetCursorPos(ctypes.byref(point)):
                    return int(point.x), int(point.y)
        except Exception:
            pass
        rect = self._screen_rect()
        if rect:
            return rect[0] + rect[2] // 2, rect[1] + rect[3] // 2
        return 40, 40

    def _show_keycap(self, text: str, kind: str, x: Optional[int], y: Optional[int]) -> None:
        if not self._keycap_enabled:
            return
        try:
            import tkinter as tk
        except Exception:
            return
        if x is None or y is None:
            x, y = self._cursor_pos()
        try:
            text = str(text)
            if kind not in ("keys", "typing"):
                kind = "keys"
            # Recreate the pill each time so its size is measured from the
            # packed body (a withdrawn Toplevel's own reqwidth can be stale).
            self._destroy_keycap()
            win = tk.Toplevel(self._root)
            win.withdraw()
            win.overrideredirect(True)
            try:
                win.attributes("-topmost", True)
                win.attributes("-alpha", 0.9)
            except Exception:
                pass
            win.configure(bg="#0b1220", highlightbackground=self.accent,
                          highlightthickness=1)
            body = tk.Frame(win, bg="#0b1220", padx=8, pady=5)
            body.pack()
            if kind == "typing":
                tk.Label(body, text="⌨", bg="#0b1220", fg="#fbbf24",
                         font=("Segoe UI Symbol", 10, "bold")).pack(side="left")
                tk.Label(body, text=text, bg="#0b1220", fg="#f8fafc",
                         font=("Segoe UI", 9)).pack(side="left", padx=(6, 0))
            else:
                parts = [part.strip() for part in text.split(" + ") if part.strip()]
                if not parts:
                    parts = [text]
                for index, part in enumerate(parts):
                    if index:
                        tk.Label(body, text="+", bg="#0b1220", fg="#94a3b8",
                                 font=("Segoe UI", 9)).pack(side="left", padx=3)
                    tk.Label(body, text=part, bg="#1e293b", fg="#f8fafc",
                             font=("Segoe UI", 10, "bold"), padx=7, pady=1,
                             highlightbackground="#475569", highlightthickness=1).pack(side="left")
            body.update_idletasks()
            width = max(28, int(body.winfo_reqwidth()) + 4)
            height = max(20, int(body.winfo_reqheight()) + 4)
            rect = self._screen_rect() or (0, 0, 1920, 1080)
            sx, sy, sw, sh = rect
            pos_x = max(sx + 6, min(int(x) + 18, sx + sw - width - 6))
            pos_y = max(sy + 6, min(int(y) + 22, sy + sh - height - 6))
            self._place_window(win, pos_x, pos_y, width, height)
            self._make_click_through(win)
            self._exclude_from_capture(win)
            win.lift()
            state = {"win": win, "body": body, "timer": None}
            state["timer"] = self._root.after(1100, self._hide_keycap)
            self._keycap = state
        except Exception:
            pass

    def _destroy_keycap(self) -> None:
        state = self._keycap
        self._keycap = None
        if not state:
            return
        timer = state.get("timer")
        if timer is not None:
            try:
                self._root.after_cancel(timer)
            except Exception:
                pass
        try:
            state["win"].destroy()
        except Exception:
            pass

    def _hide_keycap(self) -> None:
        self._destroy_keycap()

    # -- semantic action target highlight ---------------------------------
    def _show_highlight(self, x: int, y: int, w: int, h: int,
                        kind: str, label: str) -> None:
        if not self._highlight_enabled or w <= 0 or h <= 0:
            return
        try:
            import tkinter as tk
        except Exception:
            return
        rect = self._screen_rect() or (0, 0, 1920, 1080)
        sx, sy, sw, sh = rect
        x0 = max(sx, int(x))
        y0 = max(sy, int(y))
        x1 = min(sx + sw, int(x) + int(w))
        y1 = min(sy + sh, int(y) + int(h))
        w = x1 - x0
        h = y1 - y0
        if w < 4 or h < 4:
            return
        pad = 12
        try:
            win = tk.Toplevel(self._root)
            win.withdraw()
            win.overrideredirect(True)
            try:
                win.attributes("-topmost", True)
                win.attributes("-alpha", 0.95)
            except Exception:
                pass
            win.configure(bg=TRANSPARENT_KEY)
            try:
                win.attributes("-transparentcolor", TRANSPARENT_KEY)
            except Exception:
                pass
            cw = w + 2 * pad
            ch = h + 2 * pad
            canvas = tk.Canvas(win, width=cw, height=ch, bg=TRANSPARENT_KEY,
                               highlightthickness=0, bd=0)
            canvas.pack()
            accent = self.accent
            outer = canvas.create_rectangle(pad - 3, pad - 3, cw - pad + 3, ch - pad + 3,
                                            outline=accent, width=7, stipple="gray25")
            mid = canvas.create_rectangle(pad - 1, pad - 1, cw - pad + 1, ch - pad + 1,
                                          outline=accent, width=4, stipple="gray50")
            core = canvas.create_rectangle(pad, pad, cw - pad, ch - pad,
                                           outline="#ffffff", width=2)
            self._place_window(win, x0 - pad, y0 - pad, cw, ch)
            self._make_click_through(win)
            self._exclude_from_capture(win)
            state = {"win": win, "canvas": canvas, "outer": outer, "mid": mid, "core": core,
                     "pad": pad, "cw": cw, "ch": ch, "step": 0, "frames": 18, "alive": True}
            self._highlights.append(state)
            self._animate_highlight(state)
        except Exception:
            pass

    def _animate_highlight(self, state: dict) -> None:
        try:
            step = int(state["step"])
            frames = int(state["frames"])
            hold = 4
            if step <= hold:
                alpha = 0.95
                grow = 0.0
            else:
                k = min(1.0, (step - hold) / float(frames - hold))
                alpha = 0.95 * (1.0 - k) ** 1.6
                grow = k * 4.0
            pad = state["pad"]
            cw, ch = state["cw"], state["ch"]
            canvas = state["canvas"]
            canvas.coords(state["outer"], pad - 3 - grow, pad - 3 - grow,
                          cw - pad + 3 + grow, ch - pad + 3 + grow)
            canvas.coords(state["mid"], pad - 1 - grow, pad - 1 - grow,
                          cw - pad + 1 + grow, ch - pad + 1 + grow)
            canvas.coords(state["core"], pad, pad, cw - pad, ch - pad)
            try:
                state["win"].attributes("-alpha", max(0.0, alpha))
            except Exception:
                pass
            state["step"] = step + 1
            if step >= frames:
                state["alive"] = False
                try:
                    state["win"].destroy()
                except Exception:
                    pass
                try:
                    self._highlights.remove(state)
                except ValueError:
                    pass
                return
            self._root.after(24, lambda: self._animate_highlight(state))
        except Exception:
            state["alive"] = False
            try:
                state["win"].destroy()
            except Exception:
                pass

    # -- capture border: gradient bands + soft fade ------------------------
    def _build_frame_windows(self, rect) -> None:
        import tkinter as tk
        x, y, wide, tall = rect
        t = FRAME_THICKNESS
        boxes = (
            ("top", (x, y, wide, t)),
            ("bottom", (x, y + tall - t, wide, t)),
            ("left", (x, y, t, tall)),
            ("right", (x + wide - t, y, t, tall)),
        )
        windows: List[Any] = []
        for edge, (bx, by, bw, bh) in boxes:
            win = tk.Toplevel(self._root)
            win.withdraw()
            win.overrideredirect(True)
            win.configure(bg=TRANSPARENT_KEY)
            try:
                win.attributes("-topmost", True)
                win.attributes("-transparentcolor", TRANSPARENT_KEY)
                win.attributes("-alpha", 0.0)
            except Exception:
                pass
            canvas = tk.Canvas(win, width=bw, height=bh, bg=TRANSPARENT_KEY,
                               highlightthickness=0, bd=0)
            canvas.pack()
            cursor = 0
            for thick, color, stipple in FRAME_BANDS:
                if edge == "top":
                    coords = (0, cursor, bw, cursor + thick)
                elif edge == "bottom":
                    coords = (0, t - cursor - thick, bw, t - cursor)
                elif edge == "left":
                    coords = (cursor, 0, cursor + thick, bh)
                else:
                    coords = (t - cursor - thick, 0, t - cursor, bh)
                kwargs = {"fill": color, "outline": ""}
                if stipple:
                    kwargs["stipple"] = stipple
                canvas.create_rectangle(*coords, **kwargs)
                cursor += thick
            windows.append(win)
        self._frame_windows = windows
        self._frame_boxes = [box for _, box in boxes]

    def _frame_show(self) -> None:
        if not self._frame_enabled:
            return
        rect = self._screen_rect()
        if not rect:
            return
        if self._frame_windows is None:
            self._build_frame_windows(rect)
        for win, (bx, by, bw, bh) in zip(self._frame_windows or [], self._frame_boxes):
            try:
                self._place_window(win, bx, by, bw, bh)
                win.lift()
                self._make_click_through(win)
                self._exclude_from_capture(win)
            except Exception:
                pass
        self._frame_visible = True
        self._frame_fade(0.9, 4, hide_at_end=False)

    def _frame_hide_animated(self) -> None:
        self._frame_visible = False
        if self._frame_windows is None:
            return
        self._frame_fade(0.0, 7, hide_at_end=True)

    def _frame_fade(self, target_alpha: float, steps: int, hide_at_end: bool) -> None:
        try:
            self._frame_fade_gen += 1
            gen = self._frame_fade_gen
            start = self._frame_alpha
            steps = max(1, int(steps))

            def step(index: int) -> None:
                if gen != self._frame_fade_gen or not self._frame_windows:
                    return
                ratio = index / float(steps)
                alpha = max(0.0, min(1.0, start + (target_alpha - start) * ratio))
                self._frame_alpha = alpha
                for win in self._frame_windows:
                    try:
                        win.attributes("-alpha", alpha)
                    except Exception:
                        pass
                if index >= steps:
                    if hide_at_end:
                        for win in self._frame_windows:
                            try:
                                win.withdraw()
                            except Exception:
                                pass
                        self._frame_alpha = 0.0
                    return
                self._root.after(20, lambda: step(index + 1))

            step(1)
        except Exception:
            pass

    def _set_frame(self, on: bool) -> None:
        """Compatibility helper (used by tests / direct calls)."""
        if on:
            self._frame_hold = True
            self._frame_show()
        else:
            self._frame_hold = False
            self._frame_hide_animated()

    # -- rainbow breathing edge glow while driving ------------------------
    def _build_glow(self) -> bool:
        try:
            import tkinter as tk
        except Exception:
            return False
        rect = self._screen_rect()
        if not rect:
            return False
        x, y, wide, tall = rect
        t = GLOW_THICKNESS
        boxes = (
            ("top", (x, y, wide, t)),
            ("right", (x + wide - t, y, t, tall)),
            ("bottom", (x, y + tall - t, wide, t)),
            ("left", (x, y, t, tall)),
        )
        windows: List[Any] = []
        items_per_window: List[Any] = []
        for edge_index, (edge, (bx, by, bw, bh)) in enumerate(boxes):
            win = tk.Toplevel(self._root)
            win.withdraw()
            win.overrideredirect(True)
            win.configure(bg=TRANSPARENT_KEY)
            try:
                win.attributes("-topmost", True)
                win.attributes("-transparentcolor", TRANSPARENT_KEY)
                win.attributes("-alpha", 0.0)
            except Exception:
                pass
            canvas = tk.Canvas(win, width=bw, height=bh, bg=TRANSPARENT_KEY,
                               highlightthickness=0, bd=0)
            canvas.pack()
            horizontal = edge in ("top", "bottom")
            length = bw if horizontal else bh
            # One colour per edge (offset along the hue wheel) + 4 stipple
            # bands per edge: only 16 canvas items to recolour per tick, which
            # keeps the Tk thread responsive for the rest of the HUD.
            items = []
            cursor = 0
            for thick, stipple in GLOW_BANDS:
                if horizontal:
                    if edge == "top":
                        coords = (0, cursor, length, cursor + thick)
                    else:
                        coords = (0, t - cursor - thick, length, t - cursor)
                else:
                    if edge == "left":
                        coords = (cursor, 0, cursor + thick, length)
                    else:
                        coords = (t - cursor - thick, 0, t - cursor, length)
                kwargs = {"fill": "#38bdf8", "outline": ""}
                if stipple:
                    kwargs["stipple"] = stipple
                items.append(canvas.create_rectangle(*coords, **kwargs))
                cursor += thick
            windows.append(win)
            items_per_window.append((canvas, items, edge_index))
        self._glow_windows = windows
        self._glow_items = items_per_window
        self._glow_boxes = [box for _, box in boxes]
        self._glow_start = time.time()
        return True

    def _place_glow(self) -> None:
        if self._glow_windows is None:
            return
        for win, (bx, by, bw, bh) in zip(self._glow_windows, getattr(self, "_glow_boxes", [])):
            try:
                self._place_window(win, bx, by, bw, bh)
                self._make_click_through(win)
                self._exclude_from_capture(win)
            except Exception:
                pass

    def _start_glow(self) -> None:
        if not self._glow_enabled or self._paused:
            return
        if self._glow_windows is None and not self._build_glow():
            return
        self._place_glow()
        self._glow_start = time.time()
        if self._glow_job is None:
            try:
                self._glow_job = self._root.after(20, self._glow_tick)
            except Exception:
                pass

    def _glow_tick(self) -> None:
        self._glow_job = None
        try:
            if not self._glow_windows:
                return
            if not self._visible or self._paused:
                self._glow_alpha = max(0.0, self._glow_alpha - 0.10)
                if self._glow_alpha <= 0.01:
                    for win in self._glow_windows:
                        try:
                            win.withdraw()
                        except Exception:
                            pass
                    return
            else:
                elapsed = time.time() - self._glow_start
                breath = 0.5 + 0.5 * math.sin(2.0 * math.pi * elapsed / 1.5)
                self._glow_alpha = 0.26 + 0.46 * breath
            elapsed = time.time() - self._glow_start
            for canvas, items, edge_index in self._glow_items:
                # Four edges spread around the hue wheel, cycling over time
                # (~2.8s per loop) -> flowing rainbow; alpha breathes ~1.5s.
                hue = (elapsed * 0.36 + edge_index * 0.25) % 1.0
                r, g, b = colorsys.hsv_to_rgb(hue, 0.95, 1.0)
                color = "#%02x%02x%02x" % (int(r * 255), int(g * 255), int(b * 255))
                for item in items:
                    canvas.itemconfigure(item, fill=color)
            for win in self._glow_windows:
                try:
                    win.attributes("-alpha", self._glow_alpha)
                except Exception:
                    pass
            self._glow_job = self._root.after(GLOW_INTERVAL_MS, self._glow_tick)
        except Exception as exc:  # noqa: BLE001 - glow must never break the HUD
            self._effect_error = "%s: %s" % (type(exc).__name__, exc)