# -*- coding: utf-8 -*-
"""Standalone consent dialog — run as a child process:

    python -I consent_dialog.py <seconds> <action summary> <window>

Shown before the AI takes over the real mouse/keyboard (type / press / key /
pointer_click, or the keyboard fallback of set_value).  Two buttons: Allow / Deny;
closing the window counts as Deny; no choice within <seconds> exits as timeout
(the parent then decides: auto-allow only if the person did not touch the
mouse/keyboard during the countdown).

Exit codes: 10 = allow, 11 = deny, 12 = timeout.
Kept stdlib-only (tkinter) so the MCP process can spawn it with ``python -I``
on its own interpreter; a crash here can never take the MCP server down.
"""
import sys

EXIT_ALLOW = 10
EXIT_DENY = 11
EXIT_TIMEOUT = 12

BG = "#0f172a"
PANEL = "#1e293b"
FG = "#f8fafc"
DIM = "#94a3b8"
ACCENT = "#fbbf24"


def _dpi_aware():
    try:
        import ctypes
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def _font(size, weight="normal"):
    return ("Segoe UI", size, weight)


def _show(seconds, summary, window):
    import tkinter as tk

    _dpi_aware()
    root = tk.Tk()
    root.title("AI requests control of mouse / keyboard")
    root.attributes("-topmost", True)
    root.resizable(False, False)
    root.configure(bg=BG, padx=24, pady=18)
    holder = {"code": EXIT_TIMEOUT, "done": False}

    def finish(code):
        if holder["done"]:
            return
        holder["done"] = True
        holder["code"] = code
        try:
            root.destroy()
        except Exception:
            pass

    root.protocol("WM_DELETE_WINDOW", lambda: finish(EXIT_DENY))

    tk.Label(root, text="AI requests control of mouse / keyboard", bg=BG, fg=FG,
             font=_font(13, "bold"), anchor="w").pack(fill="x")
    if summary:
        tk.Label(root, text="Action: " + summary[:140], bg=BG, fg=FG, font=_font(10),
                 anchor="w", justify="left", wraplength=430).pack(fill="x", pady=(12, 0))
    if window:
        tk.Label(root, text="Window: " + window[:140], bg=BG, fg=DIM, font=_font(9),
                 anchor="w", justify="left", wraplength=430).pack(fill="x", pady=(4, 0))

    countdown = tk.Label(root, text="", bg=BG, fg=ACCENT, font=_font(11, "bold"),
                         anchor="w")
    countdown.pack(fill="x", pady=(14, 0))
    tk.Label(root, text="Using the mouse or keyboard during the countdown without choosing keeps control with you.", bg=BG, fg=DIM,
             font=_font(9), anchor="w", justify="left", wraplength=430).pack(fill="x", pady=(4, 0))

    buttons = tk.Frame(root, bg=BG)
    buttons.pack(fill="x", pady=(16, 0))
    # takefocus=0: answer by click only, so no key is still held when control begins.
    tk.Button(buttons, text="Allow", width=10, takefocus=0, font=_font(10, "bold"),
              bg=PANEL, fg=FG, activebackground="#334155", activeforeground=FG,
              relief="flat", cursor="hand2",
              command=lambda: finish(EXIT_ALLOW)).pack(side="left")
    tk.Button(buttons, text="Deny", width=10, takefocus=0, font=_font(10),
              bg=PANEL, fg=DIM, activebackground="#334155", activeforeground=FG,
              relief="flat", cursor="hand2",
              command=lambda: finish(EXIT_DENY)).pack(side="right")

    def tick(left):
        if holder["done"]:
            return
        if left <= 0:
            finish(EXIT_TIMEOUT)
            return
        countdown.configure(text="Auto-allow in %d s" % left)
        root.after(1000, tick, left - 1)

    tick(int(seconds))
    root.update_idletasks()
    x = max(0, (root.winfo_screenwidth() - root.winfo_reqwidth()) // 2)
    y = max(0, root.winfo_screenheight() // 4)
    root.geometry("+%d+%d" % (x, y))
    root.mainloop()
    return holder["code"]


def main(argv):
    try:
        seconds = int(round(float(argv[1]))) if len(argv) > 1 else 10
    except ValueError:
        seconds = 10
    if seconds <= 0:
        return EXIT_ALLOW
    summary = argv[2] if len(argv) > 2 else ""
    window = argv[3] if len(argv) > 3 else ""
    return _show(seconds, summary, window)


if __name__ == "__main__":
    sys.exit(main(sys.argv))