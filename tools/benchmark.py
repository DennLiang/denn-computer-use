"""Reproducible latency benchmark for the real UIA backend.

Launches ``tools/uia_sandbox.py`` (a real 23-node Win32 window), drives it
through ``Session`` + ``UiaBackend`` without the HUD, and reports median
latency for a snapshot and for a full semantic act (ValuePattern / Invoke +
fresh snapshot + diff, including the 80 ms settle window).

Usage:
    python -X utf8 tools/benchmark.py [--iterations 20] [--settle 0.08] [--json]
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from denn_computer_use.backends.uia import UiaBackend  # noqa: E402
from denn_computer_use.session import Session  # noqa: E402


def start_sandbox():
    proc = subprocess.Popen(
        [sys.executable, "-X", "utf8", os.path.join(ROOT, "tools", "uia_sandbox.py"),
         "--auto-close", "120"],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    line = proc.stdout.readline()
    if not line.startswith("ready"):
        proc.kill()
        raise RuntimeError("sandbox failed to start: %r" % line)
    return proc


def stats(values):
    values = sorted(values)
    n = len(values)
    p95 = values[min(n - 1, int(round(0.95 * (n - 1))))]
    return {
        "median_ms": round(statistics.median(values), 1),
        "mean_ms": round(statistics.mean(values), 1),
        "min_ms": round(values[0], 1),
        "p95_ms": round(p95, 1),
    }


def main():
    parser = argparse.ArgumentParser(description="denn-computer-use UIA latency benchmark")
    parser.add_argument("--iterations", type=int, default=20)
    parser.add_argument("--settle", type=float, default=0.08)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    if os.name != "nt":
        raise SystemExit("the uia backend benchmark requires Windows")

    sandbox = start_sandbox()
    try:
        backend = UiaBackend()
        session = Session(backend, persist=False, hud=None, settle=args.settle)
        # Resolve the target window once, like a real agent loop does: snapshot
        # by window_id avoids an EnumWindows sweep on every call.
        deadline = time.time() + 8.0
        window_id = None
        while time.time() < deadline:
            for win in backend.list_windows():
                if "Denn Sandbox" in (win.title or ""):
                    window_id = win.window_id
                    break
            if window_id:
                break
            time.sleep(0.1)
        if not window_id:
            raise RuntimeError("sandbox window not found")
        warm = session.snapshot(window_id=window_id, max_nodes=120)
        node_count = len(warm.nodes)

        snap_times = []
        for _ in range(args.iterations):
            started = time.perf_counter()
            snap = session.snapshot(window_id=window_id, max_nodes=120)
            snap_times.append((time.perf_counter() - started) * 1000.0)
            assert snap.nodes, "snapshot returned no nodes"

        set_times = []
        for index in range(args.iterations):
            snap = session.snapshot(window_id=window_id, max_nodes=120)
            edit = next(node for node in snap.nodes if node.role == "edit")
            started = time.perf_counter()
            result = session.act({"kind": "set_value", "ref": edit.ref, "text": "bench %d" % index})
            set_times.append((time.perf_counter() - started) * 1000.0)
            assert result.ok, result

        click_times = []
        for _ in range(args.iterations):
            snap = session.snapshot(window_id=window_id, max_nodes=120)
            button = next(node for node in snap.nodes if node.role == "button" and node.name == "Save")
            started = time.perf_counter()
            result = session.act({"kind": "click", "ref": button.ref})
            click_times.append((time.perf_counter() - started) * 1000.0)
            assert result.ok, result

        out = {
            "window": "Denn Sandbox (Win32, 23 nodes, snapshot by window_id)",
            "nodes": node_count,
            "iterations": args.iterations,
            "settle_ms": round(args.settle * 1000),
            "snapshot": stats(snap_times),
            "act_set_value": stats(set_times),
            "act_click_invoke": stats(click_times),
        }
    finally:
        try:
            sandbox.terminate()
            sandbox.wait(timeout=3)
        except Exception:
            sandbox.kill()

    if args.json:
        print(json.dumps(out, indent=2))
        return

    print("denn-computer-use latency benchmark")
    print("  window: %s, %d nodes, %d iterations, settle=%dms"
          % (out["window"], out["nodes"], out["iterations"], out["settle_ms"]))
    print("  %-26s %9s %9s %9s %9s" % ("operation", "median", "mean", "min", "p95"))
    rows = (
        ("snapshot", out["snapshot"]),
        ("act set_value (+verify)", out["act_set_value"]),
        ("act click invoke (+verify)", out["act_click_invoke"]),
    )
    for label, s in rows:
        print("  %-26s %7.1fms %7.1fms %7.1fms %7.1fms"
              % (label, s["median_ms"], s["mean_ms"], s["min_ms"], s["p95_ms"]))


if __name__ == "__main__":
    main()