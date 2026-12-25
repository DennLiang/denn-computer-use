"""Human consent before the AI takes over the real mouse/keyboard.

Adapted from the earlier windows-mcp consent gate (docs/references.md §9):

- only invasive actions need consent: ``type`` / ``press`` / ``key`` /
  ``pointer_click`` (and ``set_value`` when it falls back to keyboard typing);
- a top-most Allow / Deny dialog with a countdown (default 10s);
- countdown over WITHOUT any click auto-allows — but only if the person did
  not touch the mouse/keyboard during the countdown (then control stays with
  the person: ``USER_CONTROL``);
- deny (or closing the dialog) -> ``CONTROL_DENIED``;
- dialog failure -> ``CONTROL_UNAVAILABLE`` (fail closed);
- the grant lasts until the person takes the desktop back (any physical input
  after our own last input) or pauses; after a deny, consent is not asked
  again until the person has been idle for ``DENN_CONSENT_IDLE`` seconds.

The dialog itself lives in ``consent_dialog.py`` (standalone, run via
``python -I`` in a child process so a Tk crash cannot hurt the MCP loop).
"""
from __future__ import annotations

import atexit
import os
import subprocess
import sys
import threading
from dataclasses import dataclass
from typing import Callable, Optional

#: Action kinds that send real mouse/keyboard input -> can conflict with a person at the desktop.
INVASIVE_KINDS = frozenset(("type", "press", "key", "pointer_click"))

#: After clicking Allow, input inside this window is the click itself, not a takeover.
GRACE_MS = 1000

EXIT_ALLOW = 10
EXIT_DENY = 11
EXIT_TIMEOUT = 12
_EXIT_ANSWERS = {EXIT_ALLOW: "allow", EXIT_DENY: "deny", EXIT_TIMEOUT: "timeout"}


def countdown_seconds() -> float:
    raw = os.environ.get("DENN_CONSENT_COUNTDOWN", "").strip()
    if not raw:
        return 10.0
    try:
        return max(0.0, min(60.0, float(raw)))
    except ValueError:
        return 10.0


def idle_seconds_after_deny() -> float:
    raw = os.environ.get("DENN_CONSENT_IDLE", "").strip()
    if not raw:
        return 10.0
    try:
        return max(0.0, min(600.0, float(raw)))
    except ValueError:
        return 10.0


# ---------------------------------------------------------------- user activity


def last_input_tick() -> int:
    """System-wide tick (ms) of the last physical mouse/keyboard input; 0 when unknown."""
    try:
        from .backends import _win32
        return int(_win32.last_input_tick())
    except Exception:
        return 0


def tick_now() -> int:
    try:
        from .backends import _win32
        return int(_win32.tick_now())
    except Exception:
        return 0


def tick_after(cur: int, floor: int) -> bool:
    """True when ``cur`` is strictly later than ``floor`` on the 32-bit tick clock.

    Handles both wrap-around (cur wrapped past 0) and a ``floor`` slightly in
    the future (the 1s grace after clicking Allow): a diff that reads as negative
    in signed 32-bit terms means "not after".
    """
    cur_i, floor_i = int(cur or 0), int(floor or 0)
    if cur_i <= 0:
        return False
    diff = (cur_i - floor_i) & 0xFFFFFFFF
    return 0 < diff < 0x80000000


def idle_seconds() -> float:
    """Seconds since the last physical input; very large when unknown."""
    last = last_input_tick()
    if last <= 0:
        return 1e9
    now = tick_now()
    if now <= 0:
        return 1e9
    return ((now - last) & 0xFFFFFFFF) / 1000.0


@dataclass
class ConsentRequest:
    kind: str            # type/press/key/pointer_click, or "keyboard" (set_value fallback)
    summary: str         # shown in the dialog, e.g. 'type "hello" -> Notepad'
    window: str = ""     # "app · title" of the target window
    countdown_s: float = 10.0


class AutoConsent:
    """Never asks (fake backend, ``DENN_CONSENT=0``, tests)."""

    enabled = False
    countdown_s = 0.0
    idle_s = 0.0

    def ask(self, request: ConsentRequest) -> str:
        return "allow"


# ---------------------------------------------------------------- dialog child

_PROC_LOCK = threading.Lock()
_PROC: Optional[subprocess.Popen] = None


def _dialog_script() -> str:
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "consent_dialog.py")


def _kill_stale() -> None:
    global _PROC
    proc, _PROC = _PROC, None
    if proc is not None and proc.poll() is None:
        try:
            proc.kill()
            proc.wait(timeout=2)
        except Exception:
            pass


atexit.register(_kill_stale)


def answer_from_exit_code(code: int) -> str:
    return _EXIT_ANSWERS.get(code, "error")


def ask_dialog(request: ConsentRequest, seconds: float) -> str:
    """Spawn the Tk dialog child; map its exit code to allow / deny / timeout / error."""
    global _PROC
    args = [
        sys.executable, "-I", _dialog_script(),
        str(int(round(seconds))),
        str(request.summary or ""),
        str(request.window or ""),
    ]
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    with _PROC_LOCK:
        _kill_stale()
        proc = None
        try:
            proc = subprocess.Popen(
                args,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creationflags,
            )
            _PROC = proc
            code = proc.wait(timeout=float(seconds) + 15.0)
        except subprocess.TimeoutExpired:
            try:
                proc.kill()
                proc.wait(timeout=2)
            except Exception:
                pass
            return "error"
        except OSError:
            return "error"
        finally:
            if _PROC is proc:
                _PROC = None
    return answer_from_exit_code(code)


class DialogConsent:
    """Ask the person with a top-most Allow/Deny dialog before an invasive action."""

    enabled = True

    def __init__(
        self,
        *,
        countdown_s: Optional[float] = None,
        idle_s: Optional[float] = None,
        ask_fn: Optional[Callable[[ConsentRequest, float], str]] = None,
        input_tick: Optional[Callable[[], int]] = None,
    ) -> None:
        self.countdown_s = float(countdown_seconds() if countdown_s is None else countdown_s)
        self.idle_s = float(idle_seconds_after_deny() if idle_s is None else idle_s)
        self._ask_fn = ask_fn or ask_dialog
        self._input_tick = input_tick or last_input_tick

    def ask(self, request: ConsentRequest) -> str:
        """Return 'allow' | 'timeout_allow' | 'deny' | 'user_busy' | 'error'."""
        if self.countdown_s <= 0:
            return "timeout_allow"
        request.countdown_s = self.countdown_s
        before = self._input_tick()
        raw = self._ask_fn(request, self.countdown_s)
        if raw == "timeout":
            # Auto-allow only when nobody touched the mouse/keyboard during the countdown.
            if tick_after(self._input_tick(), before):
                return "user_busy"
            return "timeout_allow"
        if raw in ("allow", "deny"):
            return raw
        return "error"