"""Cross-process pause switch for desktop control.

Every session (the MCP process, CLI, a second agent's MCP process) shares one
small JSON file:

    $DENN_STATE_DIR/control.json   (default ~/.denn-computer-use/control.json)
    {"paused": true, "by": "user:hotkey", "reason": "meeting", "set_at": 1766..., "until": null}

- paused = every write action is refused with ``PAUSED_BY_USER`` (read-only
  tools and ``act kind=wait`` keep working);
- ``until`` (epoch seconds) makes a timed pause expire on its own;
- missing / corrupt file = not paused (a broken file must never lock the user
  out, nor silently keep AI driving);
- writes are atomic (tmp + os.replace) so concurrent readers never see half a
  file.
"""
from __future__ import annotations

import json
import os
import time
from typing import Any, Dict, Optional

from .errors import DennError, ErrorCode

MAX_PAUSE_SECONDS = 86400.0


def state_root() -> str:
    override = os.environ.get("DENN_STATE_DIR", "").strip()
    if override:
        return override
    return os.path.join(os.path.expanduser("~"), ".denn-computer-use")


def state_path() -> str:
    return os.path.join(state_root(), "control.json")


def _default_state() -> Dict[str, Any]:
    return {"paused": False, "by": "", "reason": "", "set_at": 0.0, "until": None}


def read_state(now: Optional[float] = None) -> Dict[str, Any]:
    """Current pause state; a timed pause past its ``until`` reads as not paused."""
    state = _default_state()
    try:
        with open(state_path(), "r", encoding="utf-8") as fh:
            raw = json.load(fh)
        if isinstance(raw, dict):
            state["paused"] = bool(raw.get("paused"))
            state["by"] = str(raw.get("by") or "")
            state["reason"] = str(raw.get("reason") or "")
            try:
                state["set_at"] = float(raw.get("set_at") or 0.0)
            except (TypeError, ValueError):
                state["set_at"] = 0.0
            until = raw.get("until")
            if until is not None:
                try:
                    state["until"] = float(until)
                except (TypeError, ValueError):
                    state["until"] = None
    except (OSError, ValueError):
        pass
    if state["paused"] and state["until"] is not None:
        if (time.time() if now is None else now) >= state["until"]:
            expired = _default_state()
            expired["by"] = state["by"]  # keep who paused for the audit line
            state = expired
    return state


def set_paused(
    paused: bool,
    *,
    by: str = "",
    reason: str = "",
    seconds: Optional[float] = None,
    now: Optional[float] = None,
) -> Dict[str, Any]:
    """Write the pause flag (atomic). Returns the resulting state."""
    secs: Optional[float] = None
    if seconds is not None:
        try:
            secs = float(seconds)
        except (TypeError, ValueError):
            raise DennError(ErrorCode.INVALID_ARGS, "seconds must be a number") from None
        if not (1.0 <= secs <= MAX_PAUSE_SECONDS):
            raise DennError(
                ErrorCode.INVALID_ARGS,
                "seconds must be between 1 and %d" % int(MAX_PAUSE_SECONDS),
            )
    ts = time.time() if now is None else float(now)
    payload = {
        "paused": bool(paused),
        "by": str(by or ""),
        "reason": str(reason or "")[:200] if paused else "",
        "set_at": ts,
        "until": (ts + secs) if (paused and secs is not None) else None,
    }
    path = state_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = "%s.%d.tmp" % (path, os.getpid())
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False)
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except OSError:
                pass
        os.replace(tmp, path)
    except OSError as exc:
        raise DennError(
            ErrorCode.INTERNAL, "cannot write control state %s: %s" % (path, exc)
        ) from None
    return read_state(now=ts)


def describe(state: Dict[str, Any]) -> str:
    """One-line text for ``status`` / tool replies: ``active`` or ``paused (...)``."""
    if not state.get("paused"):
        return "active"
    bits = ["by=%s" % (state.get("by") or "?")]
    if state.get("set_at"):
        bits.append("since=%s" % time.strftime("%H:%M:%S", time.localtime(float(state["set_at"]))))
    if state.get("reason"):
        bits.append("reason=%s" % state["reason"])
    if state.get("until"):
        bits.append("until=%s" % time.strftime("%H:%M:%S", time.localtime(float(state["until"]))))
    return "paused (%s)" % ", ".join(bits)


_HOTKEY_LABEL = ""
DEFAULT_HOTKEY_LABEL = "Ctrl+Alt+P"


def set_hotkey_label(label: str) -> None:
    """Let the running hotkey listener report the chord that actually works."""
    global _HOTKEY_LABEL
    _HOTKEY_LABEL = str(label or "")


def hotkey_label() -> str:
    return _HOTKEY_LABEL or DEFAULT_HOTKEY_LABEL


def banner_text(state: Dict[str, Any]) -> str:
    """Persistent HUD line while paused."""
    text = "⏸ Desktop control paused · press %s to resume" % hotkey_label()
    if state.get("reason"):
        text += " (%s)" % state["reason"]
    return text