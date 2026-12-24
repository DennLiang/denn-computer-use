"""Translucent always-on-top HUD in the top-right corner of the screen.

Shows which mode/backend is currently driving the desktop and the latest
observe/act/result events, so the person watching knows what is happening.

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
from typing import List, Optional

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


@dataclass(frozen=True)
class HudEvent:
    kind: str                  # "mode" | "action" | "result" | "note"
    text: str
    mode: Optional[str] = None
    level: str = "info"        # "info" | "ok" | "warn" | "error"
    ts: float = field(default_factory=time.time)


class Hud:
    """Base sink; subclasses override emit/close."""

    def emit(self, event: HudEvent) -> None:
        raise NotImplementedError

    def close(self) -> None:
        pass


class NullHud(Hud):
    def emit(self, event: HudEvent) -> None:
        return None


class RecordingHud(Hud):
    """Test double: keeps every event in order."""

    def __init__(self) -> None:
        self.events: List[HudEvent] = []

    def emit(self, event: HudEvent) -> None:
        self.events.append(event)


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
    ) -> None:
        self._alpha = alpha
        self._width = width
        self._margin = margin
        self._max_lines = max_lines
        self._q: "queue.Queue[Optional[HudEvent]]" = queue.Queue()
        self._ready = threading.Event()
        self._closed = threading.Event()
        self._root = None
        self._log_lines: List[HudEvent] = []
        self._thread = threading.Thread(target=self._run, name="denn-hud", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=2.0)

    # -- public (any thread) ------------------------------------------
    def emit(self, event: HudEvent) -> None:
        if self._closed.is_set():
            return
        self._q.put(event)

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
        root.deiconify()
        self._make_click_through(root)
        root.after(60, self._pump)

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
                event = self._q.get_nowait()
                if event is None:
                    try:
                        self._root.quit()
                    except Exception:
                        pass
                    return
                self._apply(event)
        except queue.Empty:
            pass
        try:
            self._root.after(60, self._pump)
        except Exception:
            pass

    def _apply(self, event: HudEvent) -> None:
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