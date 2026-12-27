"""CLI entry: ``denn-cu`` (also ``python -m denn_computer_use``)."""
from __future__ import annotations

import argparse
import json
import sys
import time
from typing import Any, Dict, List, Optional, Sequence

from . import __version__
from .backends import create_backend
from .backends.fake import FakeBackend
from .errors import DennError, ErrorCode
from .models import ActResult, Snapshot
from .session import Session, describe_action

BACKENDS = [
    {"name": "fake", "available": True, "surface": "fake", "note": "in-memory demo"},
    {"name": "uia", "available": True, "surface": "uia", "note": "Windows UI Automation control tree (M1)"},
    {"name": "cdp", "available": False, "surface": "cdp", "note": "Chrome DevTools backend (M2, planned)"},
    {"name": "win32", "available": False, "surface": "win32", "note": "window messages (planned)"},
    {"name": "vision", "available": False, "surface": "vision", "note": "screenshot fallback (planned)"},
]


def _envelope(ok: bool, command: str, data: Any = None, error: Optional[DennError] = None) -> Dict[str, Any]:
    out: Dict[str, Any] = {"ok": ok, "command": command}
    if ok:
        out["data"] = data
    else:
        out["error"] = error.to_dict() if error else {"code": "INTERNAL", "message": "unknown error"}
    return out


def _print_snapshot(snap: Snapshot) -> None:
    print("snapshot %s  surface=%s  app=%r  window=%s"
          % (snap.snapshot_id, snap.surface.value, snap.app, snap.window_id))
    for line in snap.tree_lines():
        print("  " + line)


def _print_result(result: ActResult) -> None:
    head = "→ act %s" % describe_action(result.action)
    if result.ok:
        print("%s ... ok" % head)
        for effect in result.effects:
            print("   effect: %s" % effect)
        if result.diff is not None:
            print("   diff: %s" % result.diff.summary())
    else:
        err = result.error
        print("%s ... refused: %s (%s)"
              % (head, err.code.value if err else "INTERNAL", err.message if err else ""))


def _say(text: str, human: bool) -> None:
    if human:
        print(text)


def cmd_demo(args: argparse.Namespace) -> int:
    hud = None
    if args.hud:
        from .hud import TkHud
        hud = TkHud()
    session = Session(FakeBackend(), hud=hud)
    human = not args.json
    pause = float(args.pause) if args.hud else 0.0
    steps: List[Dict[str, Any]] = []
    ok_count = 0
    refused_count = 0

    def wait() -> None:
        if pause > 0:
            time.sleep(pause)

    def do_act(action: Dict[str, Any]) -> ActResult:
        nonlocal ok_count, refused_count
        result = session.act(action)
        steps.append({"step": "act", "result": result.to_dict()})
        if result.ok:
            ok_count += 1
        else:
            refused_count += 1
        if human:
            _print_result(result)
        wait()
        return result

    try:
        snap = session.snapshot(app="Demo Notes")
        steps.append({"step": "snapshot", "snapshot": snap.to_dict()})
        first_snapshot_id = snap.snapshot_id
        if human:
            print("[demo] backend=fake (in-memory demo, no real desktop access)")
            _print_snapshot(snap)
        wait()

        do_act({"kind": "set_value", "ref": "e2", "text": "buy milk"})
        do_act({"kind": "click", "ref": "e3"})
        # Refs from an old snapshot must be rejected; take a fresh snapshot instead
        do_act({"kind": "click", "ref": "@%s:e4" % first_snapshot_id})
        # Non-interactive nodes (status text) do not support click
        do_act({"kind": "click", "ref": "e5"})
        do_act({"kind": "wait", "ms": 50})

        summary = {
            "ok_count": ok_count,
            "refused_count": refused_count,
            "final_snapshot_id": session.current.snapshot_id if session.current else None,
        }
        if human:
            print("[demo] done: %d ok, %d refused (expected); final snapshot %s"
                  % (ok_count, refused_count, summary["final_snapshot_id"]))
        if args.json:
            print(json.dumps(_envelope(True, "demo", data={"steps": steps, "summary": summary}),
                             ensure_ascii=False))
    finally:
        if hud is not None:
            if args.hold and args.hold > 0:
                time.sleep(float(args.hold))
            hud.close()
    return 0


def cmd_snapshot(args: argparse.Namespace) -> int:
    backend = create_backend("fake" if args.backend == "fake" else args.backend)
    session = Session(backend)
    snap = session.snapshot(window_id=args.window, app=args.app, interactive_only=args.interactive,
                            max_nodes=args.max_nodes)
    if args.json:
        print(json.dumps(_envelope(True, "snapshot", data=snap.to_dict()), ensure_ascii=False))
    else:
        _print_snapshot(snap)
    return 0


def cmd_windows(args: argparse.Namespace) -> int:
    backend = create_backend(args.backend)
    windows = backend.list_windows()
    needle = str(args.app or "").strip().lower()
    if needle:
        windows = [w for w in windows
                   if needle in (w.app or "").lower() or needle in (w.title or "").lower()]
    if args.json:
        print(json.dumps(_envelope(True, "windows", data={"windows": [w.to_dict() for w in windows]}),
                         ensure_ascii=False))
    else:
        for win in windows:
            bounds = win.bounds or (0, 0, 0, 0)
            print("%s  [%s]  %s  pid=%s  bounds=%d,%d,%d,%d"
                  % (win.window_id, win.app, win.title, win.pid,
                     bounds[0], bounds[1], bounds[2], bounds[3]))
    return 0


def cmd_mcp(args: argparse.Namespace) -> int:
    from . import mcp_server
    return mcp_server.main(list(args.mcp_args or []))


def cmd_backends(args: argparse.Namespace) -> int:
    if args.json:
        print(json.dumps(_envelope(True, "backends", data={"backends": BACKENDS}), ensure_ascii=False))
    else:
        for item in BACKENDS:
            state = "available" if item["available"] else "planned"
            print("%-8s %-10s %s" % (item["name"], state, item["note"]))
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    from .doctor import format_report, run_doctor
    report = run_doctor()
    if args.json:
        payload: Dict[str, Any] = {
            "ok": bool(report.get("healthy")),
            "command": "doctor",
            "data": report,
        }
        if not report.get("healthy"):
            failed = [item.get("name") for item in report.get("checks", [])
                      if item.get("status") == "fail"]
            payload["error"] = {
                "code": "DOCTOR_FAILED",
                "message": "one or more required checks failed: %s" % ", ".join(str(x) for x in failed),
                "details": {"failed": failed},
                "retry_safe": False,
            }
        print(json.dumps(payload, ensure_ascii=False))
    else:
        print(format_report(report))
    return 0 if report.get("healthy") else 1


def cmd_hud_preview(args: argparse.Namespace) -> int:
    from .hud import HudEvent, TkHud
    # Keep the panel on screen for the whole preview, then let it auto-hide.
    linger_ms = int(max(float(args.seconds), 0.0) * 1000) + 1500
    hud = TkHud(linger_ms=linger_ms, identity="preview", label="preview")
    script = [
        (0.0, HudEvent(kind="mode", mode="UIA tree", text="snapshot s1a2b3c4d · 57 nodes")),
        (0.9, HudEvent(kind="action", text="click @s1a2b3c4d:e12")),
        (0.4, HudEvent(kind="result", level="ok", text='✓ click @s1a2b3c4d:e12 · ~1 change: name "Ready" → "Saved"')),
        (0.9, HudEvent(kind="action", text='set_value @s1a2b3c4d:e7 "hello"')),
        (0.4, HudEvent(kind="result", level="ok", text="✓ set_value · ~2 changes")),
        (0.9, HudEvent(kind="mode", mode="CDP tree", text="snapshot s2c4d6e8f · 128 nodes")),
        (0.4, HudEvent(kind="action", text="click @s2c4d6e8f:d18")),
        (0.4, HudEvent(kind="result", level="error", text="✗ REF_OUT_OF_SNAPSHOT: ref belongs to an old snapshot")),
    ]
    try:
        for delay, event in script:
            if delay > 0:
                time.sleep(delay)
            hud.emit(event)
        if args.effects:
            # Demo every visual layer at once: soft click/keys ripples, keycap
            # + typing pill, semantic target highlight, gradient yellow border
            # (the rainbow breathing glow shows automatically while active).
            try:
                import ctypes
                sw = int(ctypes.windll.user32.GetSystemMetrics(0))
                sh = int(ctypes.windll.user32.GetSystemMetrics(1))
            except Exception:
                sw, sh = 1920, 1080
            time.sleep(0.15)
            cx, cy = sw // 2, sh // 2
            hud.ripple(cx - 120, cy, "click")
            hud.ripple(cx + 140, cy - 40, "keys")
            hud.keycap("Ctrl + S", "keys", cx + 180, cy + 30)
            hud.keycap('"hello world" · 11 chars', "typing", cx + 180, cy + 96)
            hud.highlight((cx - 230, cy - 96, 420, 46), kind="click", label="Save")
            hud.flash_capture(max(500, int(float(args.seconds) * 1000)))
        time.sleep(max(0.0, float(args.seconds)))
    finally:
        hud.close()
    return 0


def cmd_screenshot(args: argparse.Namespace) -> int:
    from .capture import capture_screen
    saved, width, height = capture_screen(args.out)
    if args.json:
        print(json.dumps(_envelope(True, "screenshot",
                                   data={"path": saved, "width": width, "height": height}),
                         ensure_ascii=False))
    else:
        print("screenshot saved %s  size=%dx%d" % (saved, width, height))
    return 0


def _say_control(command: str, state: Dict[str, Any], as_json: bool) -> int:
    from . import control
    if as_json:
        print(json.dumps(_envelope(True, command, data=state), ensure_ascii=False))
    else:
        print("%s: %s" % (command, control.describe(state)))
    return 0


def cmd_pause(args: argparse.Namespace) -> int:
    from . import control
    state = control.set_paused(True, by="user:cli", reason=args.reason or "", seconds=args.seconds)
    return _say_control("pause", state, args.json)


def cmd_resume(args: argparse.Namespace) -> int:
    from . import control
    state = control.set_paused(False, by="user:cli")
    return _say_control("resume", state, args.json)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="denn-cu",
        description="denn-computer-use — accessibility-tree-first computer use (no model inside)",
    )
    parser.add_argument("--version", action="version", version="denn-computer-use %s" % __version__)
    sub = parser.add_subparsers(dest="command")

    p_demo = sub.add_parser("demo", help="run the scripted in-memory demo")
    p_demo.add_argument("--json", action="store_true")
    p_demo.add_argument("--hud", action="store_true", help="show the translucent HUD while running")
    p_demo.add_argument("--pause", type=float, default=0.9, help="seconds between steps when --hud is on")
    p_demo.add_argument("--hold", type=float, default=1.2, help="seconds to keep the HUD after the demo")

    p_backends = sub.add_parser("backends", help="list backends")
    p_backends.add_argument("--json", action="store_true")

    p_doctor = sub.add_parser("doctor", help="check the local setup and diagnose first-run problems")
    p_doctor.add_argument("--json", action="store_true")

    p_snap = sub.add_parser("snapshot", help="take a snapshot of one window")
    p_snap.add_argument("--backend", default="fake", help="fake | uia")
    p_snap.add_argument("--app")
    p_snap.add_argument("--window")
    p_snap.add_argument("--max-nodes", type=int, default=200)
    p_snap.add_argument("-i", "--interactive", action="store_true")
    p_snap.add_argument("--json", action="store_true")

    p_windows = sub.add_parser("windows", help="list visible top-level windows")
    p_windows.add_argument("--backend", default=None, help="fake | uia (default: uia on Windows)")
    p_windows.add_argument("--app")
    p_windows.add_argument("--json", action="store_true")

    p_mcp = sub.add_parser("mcp", help="run the stdio MCP server (for UAC / Claude Code / Codex)")
    p_mcp.add_argument("mcp_args", nargs=argparse.REMAINDER, help="--backend fake|uia --no-hud")

    p_hud = sub.add_parser("hud-preview", help="preview the HUD with sample events")
    p_hud.add_argument("--seconds", type=float, default=2.0, help="seconds to hold after the scripted events")
    p_hud.add_argument("--effects", action="store_true",
                       help="also demo ripples, keycaps, highlight and the gradient capture border")

    p_shot = sub.add_parser("screenshot", help="capture the screen to a PNG (overlays excluded)")
    p_shot.add_argument("--out", help="output PNG path (default: state dir captures/)")
    p_shot.add_argument("--json", action="store_true")

    p_pause = sub.add_parser("pause", help="pause desktop control (write actions refused until resumed)")
    p_pause.add_argument("--reason", default="", help="short reason shown in status / HUD")
    p_pause.add_argument("--seconds", type=float, default=None, help="auto-resume after N seconds")
    p_pause.add_argument("--json", action="store_true")

    p_resume = sub.add_parser("resume", help="resume desktop control after a pause")
    p_resume.add_argument("--json", action="store_true")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    if raw_argv and raw_argv[0] == "mcp":
        # Forward everything after "mcp" to the MCP server parser, including
        # options such as --backend and --no-hud.
        from . import mcp_server
        return mcp_server.main(raw_argv[1:])
    parser = build_parser()
    args = parser.parse_args(raw_argv)
    if not args.command:
        parser.print_help()
        return 2
    try:
        if args.command == "demo":
            return cmd_demo(args)
        if args.command == "snapshot":
            return cmd_snapshot(args)
        if args.command == "windows":
            return cmd_windows(args)
        if args.command == "mcp":
            return cmd_mcp(args)
        if args.command == "backends":
            return cmd_backends(args)
        if args.command == "doctor":
            return cmd_doctor(args)
        if args.command == "hud-preview":
            return cmd_hud_preview(args)
        if args.command == "screenshot":
            return cmd_screenshot(args)
        if args.command == "pause":
            return cmd_pause(args)
        if args.command == "resume":
            return cmd_resume(args)
    except DennError as exc:
        if getattr(args, "json", False):
            print(json.dumps(_envelope(False, args.command, error=exc), ensure_ascii=False))
        else:
            print("error: %s: %s" % (exc.code.value, exc.message), file=sys.stderr)
        return 1
    return 2