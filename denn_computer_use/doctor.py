"""First-run diagnostics for ``denn-cu doctor``.

The doctor is read-only and best-effort: every check is isolated so one
failure never stops the remaining checks. Human output is a compact list of
``[ok] / [warn] / [fail]`` lines; ``--json`` exposes the same checks as data.
A failed check makes the command exit with status 1; warnings do not.
"""
from __future__ import annotations

import os
import platform
import shutil
import sys
from typing import Any, Callable, Dict, List, Optional, Sequence

from . import __version__

OK = "ok"
WARN = "warn"
FAIL = "fail"

VALID_BACKENDS = {"fake", "demo", "uia", "uia2", "windows"}

_CHECK_HELP = {
    "python": "Install Python 3.9 or newer from python.org.",
    "platform": "Run denn-cu on Windows 10 (build 17763+) or Windows 11; the fake demo backend works elsewhere.",
    "env": "Unset DENN_BACKEND or set it to 'fake' or 'uia'.",
    "uia": "Run denn-cu from a signed-in Windows desktop session (not a service/SSH session without a desktop), then retry `denn-cu doctor`.",
    "tk": "Use a Python build with Tcl/Tk; semantic actions still work without it, but the HUD and consent dialog need Tk.",
    "display": "Run from an interactive desktop session, not a Windows service or a non-interactive remote session.",
    "state": "Check DENN_STATE_DIR and folder permissions; clear a pause with `denn-cu resume` or the pause hotkey.",
    "path": "Run via `uvx --from denn-computer-use denn-cu ...`, or add your Python Scripts folder to PATH for the short `denn-cu` command.",
    "mcp": "Reinstall denn-computer-use (`python -m pip install --force-reinstall denn-computer-use`).",
}


def _check(name: str, status: str, detail: str, hint: str = "") -> Dict[str, str]:
    return {"name": name, "status": status, "detail": detail, "hint": hint}


def check_python() -> Dict[str, str]:
    info = sys.version_info
    bits = 64 if sys.maxsize > 2 ** 32 else 32
    detail = "Python %d.%d.%d (%d-bit)" % (info.major, info.minor, info.micro, bits)
    if (info.major, info.minor) < (3, 9):
        return _check("python", FAIL, detail + "; requires Python 3.9+", _CHECK_HELP["python"])
    return _check("python", OK, detail)


def check_platform() -> Dict[str, str]:
    if os.name != "nt":
        return _check(
            "platform", FAIL,
            "%s is not supported by the UIA desktop backend" % platform.system(),
            _CHECK_HELP["platform"],
        )
    build = 0
    try:
        build = int(getattr(sys.getwindowsversion(), "build", 0))
    except Exception:
        pass
    if build:
        release = "Windows 11" if build >= 22000 else "Windows 10"
        detail = "%s (build %d)" % (release, build)
        if build < 17763:
            return _check("platform", FAIL, detail + "; requires build 17763+ (Windows 10 1809)",
                          _CHECK_HELP["platform"])
    else:
        detail = platform.platform()
    machine = platform.machine()
    if machine:
        detail += ", %s" % machine
    return _check("platform", OK, detail)


def check_env() -> Dict[str, str]:
    raw_backend = os.environ.get("DENN_BACKEND", "").strip()
    if raw_backend and raw_backend.lower() not in VALID_BACKENDS:
        return _check(
            "env", FAIL,
            "DENN_BACKEND=%r is not a known backend (use fake or uia)" % raw_backend,
            _CHECK_HELP["env"],
        )
    bits = ["DENN_BACKEND=%s" % (raw_backend or "(unset; default uia on Windows)")]
    for key in ("DENN_HUD", "DENN_CONSENT"):
        value = os.environ.get(key)
        if value is not None:
            bits.append("%s=%s" % (key, value))
    return _check("env", OK, "; ".join(bits))


def check_uia() -> Dict[str, str]:
    if os.name != "nt":
        return _check("uia", FAIL, "the uia backend requires Windows", _CHECK_HELP["uia"])
    from .backends import create_backend
    from .backends.uia import worker
    from .errors import DennError

    try:
        backend = create_backend("uia")
        worker().uia()  # initialises COM/CUIAutomation on the worker thread
        windows = backend.list_windows()
    except DennError as exc:
        return _check("uia", FAIL, "%s: %s" % (exc.code.value, exc.message), _CHECK_HELP["uia"])
    except Exception as exc:  # noqa: BLE001 - diagnostics must not crash
        return _check("uia", FAIL, "%s: %s" % (type(exc).__name__, exc), _CHECK_HELP["uia"])
    return _check("uia", OK, "CUIAutomation ready; %d visible top-level window(s)" % len(windows))


def check_tk() -> Dict[str, str]:
    try:
        import tkinter
        root = tkinter.Tk()
        try:
            root.withdraw()
            root.update_idletasks()
        finally:
            root.destroy()
    except Exception as exc:  # noqa: BLE001
        return _check(
            "tk", WARN,
            "tkinter/display unavailable (%s: %s); HUD will be a no-op and the consent dialog cannot open"
            % (type(exc).__name__, exc),
            _CHECK_HELP["tk"],
        )
    return _check("tk", OK, "tkinter available (Tk %s); HUD and consent dialog can open" % tkinter.TkVersion)


def check_display() -> Dict[str, str]:
    if os.name != "nt":
        return _check("display", WARN, "display check is only implemented on Windows")
    try:
        import ctypes
        user32 = ctypes.windll.user32
        width = int(user32.GetSystemMetrics(0))
        height = int(user32.GetSystemMetrics(1))
    except Exception as exc:  # noqa: BLE001
        return _check("display", FAIL, "cannot query screen size: %s" % exc, _CHECK_HELP["display"])
    if width <= 0 or height <= 0:
        return _check("display", FAIL, "no interactive display detected (screen %dx%d)" % (width, height),
                      _CHECK_HELP["display"])
    return _check("display", OK, "%dx%d" % (width, height))


def check_state() -> Dict[str, str]:
    from . import control
    root = control.state_root()
    state = control.read_state()
    if state.get("paused"):
        return _check(
            "state", WARN,
            "desktop control is paused: %s (state dir: %s)" % (control.describe(state), root),
            _CHECK_HELP["state"],
        )
    if os.path.exists(root):
        if not os.path.isdir(root):
            return _check("state", WARN, "state path is not a directory: %s" % root, _CHECK_HELP["state"])
        if not os.access(root, os.W_OK):
            return _check("state", WARN, "state dir is not writable: %s" % root, _CHECK_HELP["state"])
        return _check("state", OK, "active; state dir %s" % root)
    probe = os.path.abspath(root)
    while probe and not os.path.exists(probe):
        parent = os.path.dirname(probe)
        if parent == probe:
            break
        probe = parent
    if probe and os.path.isdir(probe) and os.access(probe, os.W_OK):
        return _check("state", OK, "active; state dir %s (created on first write)" % root)
    return _check("state", WARN, "state dir is not writable: %s" % root, _CHECK_HELP["state"])


def check_path() -> Dict[str, str]:
    found = shutil.which("denn-cu")
    if found:
        return _check("path", OK, "denn-cu found at %s" % found)
    return _check(
        "path", WARN,
        "denn-cu is not on PATH (use uvx --from denn-computer-use denn-cu ... or python -X utf8 -m denn_computer_use ...)",
        _CHECK_HELP["path"],
    )


def check_mcp() -> Dict[str, str]:
    try:
        from . import mcp_server
        names = [str(tool.get("name") or "") for tool in mcp_server.TOOLS]
    except Exception as exc:  # noqa: BLE001
        return _check("mcp", FAIL, "cannot import the MCP server module: %s: %s" % (type(exc).__name__, exc),
                      _CHECK_HELP["mcp"])
    return _check("mcp", OK, "MCP server module OK; %d tools (%s)" % (len(names), ", ".join(names)))


CHECK_ORDER: Sequence[Callable[[], Dict[str, str]]] = (
    check_python,
    check_platform,
    check_env,
    check_uia,
    check_tk,
    check_display,
    check_state,
    check_path,
    check_mcp,
)


def run_doctor(checks: Optional[Sequence[Callable[[], Dict[str, str]]]] = None) -> Dict[str, Any]:
    """Run all checks (or the supplied subset) and return a JSON-ready report."""
    functions = list(checks) if checks is not None else list(CHECK_ORDER)
    items: List[Dict[str, str]] = []
    for fn in functions:
        try:
            item = fn()
            if not isinstance(item, dict) or "status" not in item or "name" not in item:
                raise ValueError("check returned an invalid result")
            item = dict(item)
            item.setdefault("detail", "")
            item.setdefault("hint", "")
        except Exception as exc:  # noqa: BLE001 - doctor must never crash
            name = str(getattr(fn, "__name__", "check"))
            if name.startswith("check_"):
                name = name[6:]
            name = name.lstrip("_") or "check"
            item = _check(name, FAIL, "%s: %s" % (type(exc).__name__, exc), _CHECK_HELP.get(name, ""))
        items.append(item)
    summary = {
        OK: sum(1 for item in items if item.get("status") == OK),
        WARN: sum(1 for item in items if item.get("status") == WARN),
        FAIL: sum(1 for item in items if item.get("status") == FAIL),
    }
    return {
        "version": __version__,
        "healthy": summary[FAIL] == 0,
        "summary": summary,
        "checks": items,
    }


def format_report(report: Dict[str, Any]) -> str:
    lines = ["denn-cu doctor %s" % report.get("version", ""), ""]
    for item in report.get("checks", []):
        lines.append("[%s] %s: %s" % (item.get("status", "?"), item.get("name", "?"),
                                      item.get("detail", "")))
        if item.get("hint"):
            lines.append("       hint: %s" % item["hint"])
    summary = report.get("summary", {})
    lines.append("")
    if report.get("healthy"):
        lines.append("result: all required checks passed (%d ok, %d warning(s))"
                     % (summary.get(OK, 0), summary.get(WARN, 0)))
    else:
        lines.append("result: %d failed, %d warning(s), %d ok — fix the FAIL items above."
                     % (summary.get(FAIL, 0), summary.get(WARN, 0), summary.get(OK, 0)))
    return "\n".join(lines)