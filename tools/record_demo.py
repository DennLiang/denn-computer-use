"""Record the real stdio MCP demo used for docs/assets/demo.mp4.

Starts ``tools/demo_app.ps1`` (a small WPF task board with rich UIA patterns),
records the primary work area with ffmpeg gdigrab, drives the app through the
bundled stdio MCP server with the HUD visible (DENN_HUD_EXCLUDE=0), and writes
a timeline JSON so ``tools/render_demo.py`` can add captions and cards.

Usage:
    python -X utf8 tools/record_demo.py [--raw var/demo_raw.mp4]
                                        [--timeline var/demo_timeline.json]
"""
from __future__ import annotations

import argparse
import ctypes
import ctypes.wintypes
import json
import os
import re
import shutil
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

from mcp_e2e import Driver, StdioMcpClient, NODE_RE, one_line  # noqa: E402

APP_SCRIPT = os.path.join(ROOT, "tools", "demo_app.ps1")
STATE_DIR = os.path.join(ROOT, "var", "demo_state")


def work_area():
    user32 = ctypes.windll.user32
    rect = ctypes.wintypes.RECT()
    user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0)  # SPI_GETWORKAREA
    return rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top


def node_ref(snapshot, role, name=None, need_action=None):
    for line in snapshot.splitlines():
        m = NODE_RE.search(line)
        if not m or m.group(2) != role:
            continue
        if name is not None and (m.group(3) or "") != name:
            continue
        if need_action and ("actions=" not in line or need_action not in line.split("actions=", 1)[1]):
            continue
        return m.group(1)
    raise AssertionError("node not found: role=%s name=%r action=%r\n%s"
                         % (role, name, need_action, snapshot[:2000]))


def find_hwnd(title, pid):
    user32 = ctypes.windll.user32
    found = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def cb(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        n = user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        if buf.value == title:
            p = ctypes.c_ulong()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(p))
            if not pid or p.value == pid:
                found.append(int(hwnd))
        return True

    user32.EnumWindows(cb, 0)
    return found[0] if found else 0


def raise_window(hwnd):
    user32 = ctypes.windll.user32
    user32.ShowWindow(hwnd, 5)
    user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040)  # topmost, show
    user32.BringWindowToTop(hwnd)
    user32.SetForegroundWindow(hwnd)


def main():
    parser = argparse.ArgumentParser(description="Record the denn-computer-use MCP demo")
    parser.add_argument("--raw", default=os.path.join(ROOT, "var", "demo_raw.mp4"))
    parser.add_argument("--timeline", default=os.path.join(ROOT, "var", "demo_timeline.json"))
    parser.add_argument("--fps", type=int, default=15)
    parser.add_argument("--capture", choices=("ddagrab", "gdigrab"), default="ddagrab")
    args = parser.parse_args()

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise SystemExit("ffmpeg is required for recording (not found on PATH)")
    os.makedirs(os.path.dirname(args.raw), exist_ok=True)
    os.makedirs(os.path.dirname(args.timeline), exist_ok=True)
    shutil.rmtree(STATE_DIR, ignore_errors=True)

    left, top, width, height = work_area()
    print("[area] %dx%d at %d,%d" % (width, height, left, top), flush=True)
    # Desktop Duplication (ddagrab) is GPU-backed and far cheaper than gdigrab;
    # gdigrab stays as a fallback for machines where DXGI duplication is busy.
    if args.capture == "ddagrab":
        rec_cmd = [
            ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "ddagrab=output_idx=0:framerate=%d" % args.fps,
            "-vf", "hwdownload,format=bgra,crop=%d:%d:%d:%d" % (width, height, left, top),
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "14",
            "-pix_fmt", "yuv420p", args.raw,
        ]
    else:
        rec_cmd = [
            ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
            "-f", "gdigrab", "-framerate", str(args.fps),
            "-offset_x", str(left), "-offset_y", str(top),
            "-video_size", "%dx%d" % (width, height), "-i", "desktop",
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "14",
            "-pix_fmt", "yuv420p", args.raw,
        ]
    rec = subprocess.Popen(rec_cmd, stdin=subprocess.PIPE)
    time.sleep(0.8)  # let the capture pipeline start producing frames
    t0 = time.perf_counter()

    app = subprocess.Popen(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", APP_SCRIPT,
         "-Width", str(width), "-Height", str(height)],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    pid = None
    while True:
        line = app.stdout.readline()
        if not line:
            raise RuntimeError("demo app exited before ready")
        print("[app]", line.strip(), flush=True)
        m = re.search(r"ready pid=(\d+)", line)
        if m:
            pid = int(m.group(1))
            break
    time.sleep(0.9)
    hwnd = find_hwnd("Denn Task Board", pid)
    if hwnd:
        raise_window(hwnd)
    time.sleep(0.5)

    timeline = []
    captures = {}
    client = None
    try:
        env = {
            "DENN_HUD": "1",
            "DENN_HUD_EXCLUDE": "0",      # include the real HUD in the recording
            "DENN_HUD_LINGER_MS": "2200",
            "DENN_HUD_EFFECTS": "1",
            "DENN_HUD_GLOW": "0",     # glow is pretty but costs ~200 ms/op while capturing
            "DENN_HUD_LABEL": "denn",
            "DENN_HUD_ACCENT": "#38bdf8",
            "DENN_CONSENT": "0",
            "DENN_STATE_DIR": STATE_DIR,
        }
        client = StdioMcpClient(extra_env=env)
        d = Driver(client)

        def now():
            return round(time.perf_counter() - t0, 3)

        def event(kind, title, detail, start, end, **extra):
            item = {"kind": kind, "title": title, "detail": detail,
                    "start": round(start, 3), "end": round(end, 3)}
            item.update(extra)
            timeline.append(item)
            print("[event] %s %s %.2f-%.2f" % (kind, title, start, end), flush=True)

        def snap():
            s0 = now()
            t = time.perf_counter()
            text = d.snap(window_id=wid, max_nodes=200)
            s1 = now()
            print("[snapshot] %.0fms %s" % ((time.perf_counter() - t) * 1000, text.splitlines()[0]), flush=True)
            return text, s0, s1

        def act(kind, ref, title, detail, hold=1.15, **kw):
            s0 = now()
            t = time.perf_counter()
            out = d.act(kind, ref, **kw)
            ms = (time.perf_counter() - t) * 1000
            s1 = now()
            print("[act] %s %.0fms -> %s" % (kind, ms, one_line(out, 180)), flush=True)
            if not out.startswith("ok:"):
                raise AssertionError("act failed: " + out)
            event("act", title, detail, s0, s1, ms=round(ms), action=kind)
            time.sleep(hold)
            return out, ms

        status = d.call("status")
        print("[status]", one_line(status, 240), flush=True)
        listing = d.call("list_windows", {"app": "Denn Task Board"})
        m = None
        for line in listing.splitlines():
            if "Denn Task Board" in line and "w:" in line:
                m = re.search(r"(w:[0-9a-f]+).*?pid=(\d+)", line)
                if m and int(m.group(2)) == pid:
                    break
        if not m:
            raise AssertionError("demo window not found in list_windows: " + listing)
        wid = m.group(1)
        print("[window]", wid, flush=True)

        time.sleep(0.5)
        text, s0, s1 = snap()
        edit = node_ref(text, "edit", "Task title")
        combo = node_ref(text, "combobox", "Priority")
        notify = node_ref(text, "checkbox", "Notify team")
        engineering = node_ref(text, "radiobutton", "Engineering")
        add_btn = node_ref(text, "button", "Add task")
        clear_btn = node_ref(text, "button", "Clear")
        event("step", "Observe", "snapshot returns the compact UIA tree with snapshot-scoped refs", s0, s1)
        time.sleep(0.85)

        act("set_value", edit, "Set value",
            "ValuePattern writes text directly - no keyboard, no focus steal", hold=1.05,
            text="Ship English README")

        text, _, _ = snap()
        edit = node_ref(text, "edit", "Task title")
        combo = node_ref(text, "combobox", "Priority")
        out, _ = act("expand", combo, "Select priority",
                     "ExpandCollapse + SelectionItem patterns drive the ComboBox - no mouse", hold=0.6)
        text, _, _ = snap()
        high = node_ref(text, "listitem", "High", need_action="select")
        act("select", high, "Select priority",
             "High selected through SelectionItemPattern", hold=0.7)
        text, _, _ = snap()
        notify = node_ref(text, "checkbox", "Notify team")
        act("click", notify, "Toggle",
             "TogglePattern flips the checkbox in place", hold=0.6)
        text, _, _ = snap()
        engineering = node_ref(text, "radiobutton", "Engineering")
        act("click", engineering, "Select mode",
             "SelectionItemPattern selects Engineering", hold=0.6)
        text, _, _ = snap()
        add_btn = node_ref(text, "button", "Add task")
        act("click", add_btn, "Act + verify",
             "One call: InvokePattern + fresh snapshot + diff - sub-second loop", hold=1.15)
        text, _, _ = snap()
        edit = node_ref(text, "edit", "Task title")
        add_btn = node_ref(text, "button", "Add task")
        act("set_value", edit, "Second task",
             "Same loop, next task - still zero mouse movement", hold=0.65,
            text="Write launch post")
        text, _, _ = snap()
        add_btn = node_ref(text, "button", "Add task")
        act("click", add_btn, "Act + verify",
             "List, status line and count update in one verified step", hold=1.1)

        # Final proof: the control tree sees the new tasks.
        text, s0, s1 = snap()
        assert "Ship English README" in text and "Write launch post" in text, text
        assert "Status: Added Write launch post" in text, text
        event("step", "Verify", "the returned tree shows both tasks and the new status", s0, s1)
        time.sleep(0.8)

        text, _, _ = snap()
        clear_btn = node_ref(text, "button", "Clear")
        act("click", clear_btn, "Reset", "Clear runs through InvokePattern; HUD auto-hides after idle",
             hold=0.45)
        captures["snapshot"] = None
        time.sleep(2.8)  # let HUD linger out + glow fade for a clean ending

        print("[result] actions=%d snapshots=%d" % (d.acts, d.snapshots), flush=True)
        timeline_meta = {
            "width": width, "height": height, "duration": now(),
            "actions": d.acts, "snapshots": d.snapshots,
            "raw": args.raw,
        }
    finally:
        if client is not None:
            try:
                client.close()
            except Exception:
                pass
        try:
            app.terminate()
            app.wait(timeout=3)
        except Exception:
            try:
                app.kill()
            except Exception:
                pass
        try:
            rec.stdin.write(b"q")
            rec.stdin.flush()
            rec.wait(timeout=8)
        except Exception:
            rec.terminate()

    with open(args.timeline, "w", encoding="utf-8") as fh:
        json.dump({"meta": timeline_meta, "events": timeline}, fh, indent=2)
    print("[done] raw=%s timeline=%s" % (args.raw, args.timeline), flush=True)


if __name__ == "__main__":
    main()