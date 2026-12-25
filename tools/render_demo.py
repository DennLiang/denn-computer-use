"""Render docs/assets/demo.mp4, demo.gif and demo-poster.png from var/demo_raw.mp4.

Pipeline:
  1. Cut the raw capture after the demo window is on screen, crop out the
     Windows taskbar, add dark padding and burn in per-step captions from the
     recorder timeline -> var/demo_body.mp4
  2. Render gradient intro / outro cards with the measured benchmark numbers.
  3. Cross-fade intro -> body -> outro -> docs/assets/demo.mp4 (1920x1080).
  4. Make a compact 880px-wide GIF of the Observe -> Act -> Verify highlight
     and extract a poster frame.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(ROOT, "docs", "assets")
TXT = os.path.join(ROOT, "var", "demo_txt")
FONTS = os.path.join(ROOT, "var", "fonts")

FONT_FILES = {
    "bold": ("C:/Windows/Fonts/segoeuib.ttf", "segui-bold.ttf"),
    "semi": ("C:/Windows/Fonts/seguisb.ttf", "segui-semi.ttf"),
    "regular": ("C:/Windows/Fonts/segoeui.ttf", "segui.ttf"),
    "mono": ("C:/Windows/Fonts/consola.ttf", "consola.ttf"),
    "monobold": ("C:/Windows/Fonts/consolab.ttf", "consolab.ttf"),
}

# Caption groups: (timeline event indices, title, detail)
CAPTIONS = [
    ([0], "01  Observe", "snapshot returns the compact UIA tree with snapshot-scoped refs"),
    ([1], "02  Set value", "ValuePattern writes text directly - no keyboard, no focus steal"),
    ([2, 3], "03  Select priority", "ExpandCollapse + SelectionItem patterns drive the ComboBox - no mouse"),
    ([4], "04  Toggle", "TogglePattern flips the checkbox in place"),
    ([5], "05  Select mode", "SelectionItemPattern selects Engineering"),
    ([6], "06  Act + verify", "One call: InvokePattern + fresh snapshot + diff"),
    ([7], "07  Second task", "Same loop - still zero mouse movement"),
    ([8], "08  Act + verify", "List, status line and task count update in one verified step"),
    ([9], "09  Verify", "The returned tree shows both tasks and the new status"),
    ([10], "10  Reset", "Clear via InvokePattern - HUD auto-hides after idle"),
]

INTRO = {
    "duration": 3.0,
    "texts": [
        ("mono", 24, "0x38BDF8", 160, 150, "OPEN SOURCE  /  MIT  /  WINDOWS 10 & 11"),
        ("bold", 112, "0xF8FAFC", 178, 215, "denn-computer-use"),
        ("regular", 40, "0xCBD5E1", 160, 365, "Accessibility-tree-first desktop control for AI agents"),
        ("bold", 80, "0xF8FAFC", 150, 540, "~0.2 s"),
        ("regular", 26, "0x94A3B8", 150, 640, "median snapshot"),
        ("regular", 20, "0x64748B", 150, 680, "23-node Win32 window"),
        ("bold", 80, "0xF8FAFC", 740, 540, "~0.35 s"),
        ("regular", 26, "0x94A3B8", 740, 640, "semantic act + verify"),
        ("regular", 20, "0x64748B", 740, 680, "fresh snapshot + diff included"),
        ("bold", 80, "0xF8FAFC", 1360, 540, "0"),
        ("regular", 26, "0x94A3B8", 1360, 640, "mouse moves"),
        ("regular", 20, "0x64748B", 1360, 680, "semantic actions stay headless"),
        ("semi", 30, "0xE2E8F0", 150, 820, "Observe -> Act -> Verify, one MCP call at a time."),
        ("regular", 26, "0x93C5FD", 150, 892, "UIA control tree  /  Mouse-free  /  Snapshot-scoped refs  /  Zero dependencies"),
        ("mono", 24, "0x64748B", 150, 1000, "github.com/DennLiang/denn-computer-use"),
    ],
    "boxes": [
        (146, 190, 8, 250, "0x38BDF8"),
        (150, 445, 150, 5, "0x38BDF8"),
        (680, 535, 2, 180, "0x1E3A5F"),
        (1300, 535, 2, 180, "0x1E3A5F"),
        (0, 0, 1920, 6, "0x38BDF8"),
    ],
}

OUTRO = {
    "duration": 4.0,
    "texts": [
        ("mono", 24, "0x38BDF8", 150, 160, "READY TO TRY"),
        ("bold", 72, "0xF8FAFC", 146, 215, "Sub-second observe -> act -> verify"),
        ("regular", 34, "0xCBD5E1", 150, 335, "No model inside. No screenshots to interpret. No mouse to fight over."),
        ("semi", 30, "0xE2E8F0", 150, 470, "1.  Add the stdio MCP server to Claude Code, Codex, or any MCP host"),
        ("semi", 30, "0xE2F0F0", 150, 545, "2.  Snapshot -> act -> verify through the UIA control tree"),
        ("semi", 30, "0xE2F0F0", 150, 620, "3.  Pause anytime with Ctrl+Alt+P; real input always asks consent"),
        ("monobold", 38, "0xF8FAFC", 150, 760, "github.com/DennLiang/denn-computer-use"),
        ("regular", 28, "0x86EFAC", 150, 835, "MIT licensed  /  PRs welcome  /  good first issues tagged"),
        ("regular", 20, "0x64748B", 150, 990, "*Local benchmark: Windows 11, Python 3.9, 25 iterations, 23-node Win32 window. Reproduce with tools/benchmark.py."),
    ],
    "boxes": [
        (150, 405, 150, 5, "0x38BDF8"),
        (150, 725, 900, 2, "0x1E3A5F"),
        (0, 0, 1920, 6, "0x38BDF8"),
    ],
}


def run(cmd, **kw):
    proc = subprocess.run(cmd, cwd=ROOT, **kw)
    if proc.returncode != 0:
        raise SystemExit("command failed (%d): %s" % (proc.returncode, " ".join(cmd[:8])))


def prepare():
    os.makedirs(ASSETS, exist_ok=True)
    os.makedirs(TXT, exist_ok=True)
    os.makedirs(FONTS, exist_ok=True)
    for src, dst in FONT_FILES.values():
        target = os.path.join(FONTS, dst)
        if not os.path.exists(target):
            shutil.copyfile(src, target)


def write_text(name, text):
    rel = "var/demo_txt/%s.txt" % name
    with open(os.path.join(ROOT, rel), "w", encoding="utf-8", newline="") as fh:
        fh.write(text)
    return rel


def drawtext(font_key, size, color, x, y, textfile, enable=None, extra=""):
    parts = [
        "drawtext=fontfile=var/fonts/%s" % FONT_FILES[font_key][1],
        "textfile=%s" % textfile,
        "fontsize=%d" % size,
        "fontcolor=%s" % color,
        "x=%d" % x,
        "y=%d" % y,
        extra,
    ]
    if enable:
        parts.append("enable='%s'" % enable)
    return ":".join(p for p in parts if p)


def drawbox(x, y, w, h, color, enable=None):
    out = "drawbox=x=%d:y=%d:w=%d:h=%d:color=%s:t=fill" % (x, y, w, h, color)
    if enable:
        out += ":enable='%s'" % enable
    return out


def render_card(spec, out_path):
    filters = ["format=yuv420p"]
    for x, y, w, h, color in spec["boxes"]:
        filters.append(drawbox(x, y, w, h, color))
    for index, (font, size, color, x, y, text) in enumerate(spec["texts"]):
        rel = write_text("card_%s_%02d" % (os.path.basename(out_path).split(".")[0], index), text)
        filters.append(drawtext(font, size, color, x, y, rel))
    src = ("gradients=s=1920x1080:r=30:c0=0x0B1220:c1=0x16345C:"
           "x0=0:y0=0:x1=1920:y1=1080:d=%s:speed=0" % spec["duration"])
    cmd = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", src,
        "-vf", ",".join(filters), "-t", str(spec["duration"]), "-r", "30",
        "-c:v", "libx264", "-preset", "fast", "-crf", "18", "-pix_fmt", "yuv420p",
        out_path,
    ]
    run(cmd)


def caption_ranges(events, trim_start, body_duration, raw_offset=0.0):
    caps = []
    for group_index, (indices, title, detail) in enumerate(CAPTIONS):
        first = events[indices[0]]
        start = max(0.0, float(first["start"]) + raw_offset - trim_start - 0.10)
        if group_index + 1 < len(CAPTIONS):
            next_event = events[CAPTIONS[group_index + 1][0][0]]
            end = float(next_event["start"]) + raw_offset - trim_start - 0.08
        else:
            end = body_duration - 0.15
        end = min(end, body_duration - 0.1)
        if end <= start + 0.1:
            end = start + 1.2
        caps.append((start, end, title, detail))
    return caps


def render_body(timeline_path, out_path, trim_start, raw_offset=0.0):
    with open(timeline_path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    events = data["events"]
    raw_dur = probe_duration("var/demo_raw.mp4")
    last_end = max(float(ev["end"]) for ev in events) + raw_offset
    body_end = min(raw_dur - 0.15, last_end + 2.05)
    body_duration = body_end - trim_start

    filters = [
        "crop=1920:1032:0:0",
        "pad=1920:1080:0:0:color=0x0B1220",
        "fps=30",
        "format=yuv420p",
    ]
    for index, (start, end, title, detail) in enumerate(caption_ranges(events, trim_start, body_duration, raw_offset)):
        enable = "between(t,%.2f,%.2f)" % (start, end)
        title_txt = write_text("cap_%02d_title" % index, title)
        detail_txt = write_text("cap_%02d_detail" % index, detail)
        filters.append(drawbox(64, 936, 1460, 92, "0x0B1220@0.88", enable))
        filters.append(drawbox(64, 936, 6, 92, "0x38BDF8@1", enable))
        filters.append(drawtext("bold", 28, "0xF8FAFC", 92, 950, title_txt, enable))
        filters.append(drawtext("regular", 20, "0xCBD5E1", 92, 988, detail_txt, enable))
        tag_txt = write_text("cap_tag", "LIVE MCP  /  UIA")
        filters.append(drawtext("mono", 16, "0x38BDF8", 1368, 972, tag_txt, enable))

    cmd = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-ss", "%.3f" % trim_start, "-t", "%.3f" % body_duration,
        "-i", "var/demo_raw.mp4",
        "-vf", ",".join(filters),
        "-an", "-r", "30",
        "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-pix_fmt", "yuv420p",
        out_path,
    ]
    run(cmd)
    return body_duration


def probe_duration(path):
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=nw=1:nk=1", path], cwd=ROOT, text=True)
    return float(out.strip())


def compose_final(body_duration, out_path):
    intro_d = INTRO["duration"]
    outro_d = OUTRO["duration"]
    fade = 0.5
    total = intro_d + body_duration + outro_d - 2 * fade
    offset1 = intro_d - fade
    offset2 = offset1 + body_duration - fade
    graph = (
        "[0:v][1:v]xfade=transition=fade:duration=%.2f:offset=%.2f[v01];"
        "[v01][2:v]xfade=transition=fade:duration=%.2f:offset=%.2f,fade=t=out:st=%.2f:d=0.5[vout]"
        % (fade, offset1, fade, offset2, total - 0.5)
    )
    cmd = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-i", "var/demo_intro.mp4",
        "-i", "var/demo_body.mp4",
        "-i", "var/demo_outro.mp4",
        "-filter_complex", graph, "-map", "[vout]",
        "-an", "-c:v", "libx264", "-preset", "slow", "-crf", "21",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart",
        out_path,
    ]
    run(cmd)


def render_gif(body_duration, gif_seconds):
    seconds = min(gif_seconds, body_duration)
    graph = (
        "[0:v]fps=10,scale=880:-1:flags=lanczos,split[s0][s1];"
        "[s0]palettegen=max_colors=160:stats_mode=diff[p];"
        "[s1][p]paletteuse=dither=bayer:bayer_scale=3:diff_mode=rectangle"
    )
    cmd = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-ss", "0", "-t", "%.3f" % seconds, "-i", "var/demo_body.mp4",
        "-filter_complex", graph, "-loop", "0", "docs/assets/demo.gif",
    ]
    run(cmd)


def main():
    parser = argparse.ArgumentParser(description="Render demo video/GIF from the raw capture")
    parser.add_argument("--trim-start", type=float, default=4.2)
    parser.add_argument("--raw-offset", type=float, default=1.05,
                        help="seconds between timeline t0 and the raw video clock")
    parser.add_argument("--gif-seconds", type=float, default=13.6)
    parser.add_argument("--poster-at", type=float, default=11.45)
    args = parser.parse_args()

    prepare()
    raw = os.path.join(ROOT, "var", "demo_raw.mp4")
    timeline = os.path.join(ROOT, "var", "demo_timeline.json")
    if not os.path.exists(raw) or not os.path.exists(timeline):
        raise SystemExit("run tools/record_demo.py first (missing var/demo_raw.mp4 or timeline)")
    print("[1/5] cards")
    render_card(INTRO, "var/demo_intro.mp4")
    render_card(OUTRO, "var/demo_outro.mp4")
    print("[2/5] body with captions (trim=%.2fs)" % args.trim_start)
    body_duration = render_body(timeline, "var/demo_body.mp4", args.trim_start, args.raw_offset)
    print("      body duration %.2fs" % body_duration)
    print("[3/5] final mp4")
    compose_final(body_duration, "docs/assets/demo.mp4")
    print("[4/5] gif")
    render_gif(body_duration, args.gif_seconds)
    print("[5/5] poster")
    run([
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-ss", "%.2f" % args.poster_at, "-i", "var/demo_body.mp4",
        "-frames:v", "1", "docs/assets/demo-poster.png",
    ])
    for name in ("demo.mp4", "demo.gif", "demo-poster.png"):
        path = os.path.join(ASSETS, name)
        print("  %-16s %6.2f MB" % (name, os.path.getsize(path) / 1024.0 / 1024.0))
    print("  final video duration %.2fs" % probe_duration(os.path.join(ASSETS, "demo.mp4")))


if __name__ == "__main__":
    main()