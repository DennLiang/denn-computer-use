"""Stdio MCP server for denn-computer-use (JSON-RPC 2.0, line-delimited).

Tools (deliberately few, ref-first):
  - status          read-only state + capabilities + session/snapshot ids
  - list_windows    read-only top-level window list
  - snapshot        read-only control tree of one window -> refs e1..eN
  - act             perform one action on a ref from the CURRENT snapshot
  - pause           pause desktop control (all write actions -> PAUSED_BY_USER)
  - resume          clear the pause flag
  - capture         screenshot / recording border
  - session_resume  rebind a saved session's window after reconnect -> fresh snapshot

Compatible with Universal AI Console's ``core.mcp_client`` (MCP 2024-11-05,
one JSON message per line, UTF-8). Nothing except JSON-RPC goes to stdout;
diagnostics go to stderr. The HUD is ON by default (set DENN_HUD=0 to disable).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

from . import __version__
from . import control
from .backends import create_backend, default_backend_name
from .capture import capture_screen
from .consent import AutoConsent, DialogConsent
from .errors import DennError, ErrorCode
from .hud import Hud, NullHud, TkHud
from .models import ACTION_KINDS, Action, SnapshotDiff
from .session import Session, describe_action

PROTOCOL_VERSION = "2024-11-05"
SERVER_NAME = "denn-computer-use"
DEFAULT_MAX_NODES = 160

_TOOL_ACT_DESC = (
    "Perform ONE action on a node from the CURRENT snapshot (ref like '@s3f9ab21c:e12'). "
    "Returns effects + refreshed snapshot id + diff; refs expire after the next act. "
    "Kinds: click (semantic invoke/toggle/select), set_value (text), type (text, append), "
    "focus, toggle, check, uncheck, select, expand, collapse, scroll (direction up/down/left/right, amount), "
    "wait (ms), press (keys, e.g. ['ctrl','s']), key (key, e.g. 'enter'), pointer_click (x, y; "
    "real cursor with eased path, pass instant=true to jump). "
    "Semantic actions never move the mouse or steal focus unless UIA requires keyboard input. "
    "Human control: while paused (the human pressed Ctrl+Alt+P or pause was called) every kind "
    "except wait returns PAUSED_BY_USER — stop and wait for resume, do not retry. Invasive kinds "
    "(type, press, key, pointer_click, and set_value when it falls back to typing) ask the human "
    "first with a dialog (allow / deny / 10s countdown auto-allow): CONTROL_DENIED = the human "
    "refused, USER_CONTROL = the human is using the desktop, CONTROL_UNAVAILABLE = no prompt "
    "possible. On any of those stop the takeover and hand control back."
)

_TOOL_CAPTURE_DESC = (
    "Screen capture / recording indicator. action='screenshot' flashes the yellow screen border, "
    "captures the whole screen to a PNG (default under the state dir's captures/ folder, or 'path') "
    "and returns the saved path; HUD overlays are excluded from capture. action='start' keeps the "
    "yellow border on while an external recording is active; action='stop' turns it off."
)

_TOOL_RESUME_DESC = (
    "Resume a previously saved session after a reconnect: rebinds the saved window "
    "(by window_id, falling back to app/title if it was recreated) and returns a fresh "
    "snapshot with new refs. With no session_id, resumes the most recently updated session. Read-only."
)

_TOOL_PAUSE_DESC = (
    "Pause desktop control. While paused every write action (act of any kind except wait) is "
    "refused with PAUSED_BY_USER; read-only tools (status, list_windows, snapshot, session_resume) "
    "and capture keep working. The human can also toggle the pause with the global hotkey "
    "Ctrl+Alt+P or `denn-cu pause|resume`; the flag is shared by all sessions. Call this whenever "
    "the human asks you to stop touching the computer or before handing the desktop back."
)

_TOOL_RESUME_DESC_TOOL = (
    "Clear the pause flag set by pause / the Ctrl+Alt+P hotkey / `denn-cu pause`, so write actions "
    "work again. A new mouse/keyboard takeover still asks the human for consent first."
)

TOOLS: List[Dict[str, Any]] = [
    {
        "name": "status",
        "description": "Show denn-computer-use state: backend, HUD on/off, current snapshot id. Read-only.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        "annotations": {"readOnlyHint": True},
    },
    {
        "name": "list_windows",
        "description": (
            "List visible top-level desktop windows with window_id, app, title, pid and bounds. "
            "Pick a window_id and call snapshot next. Read-only."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "app": {
                    "type": "string",
                    "description": "Optional filter: substring of app or title (case-insensitive).",
                },
            },
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True},
    },
    {
        "name": "snapshot",
        "description": (
            "Read the accessibility control tree of ONE window and return compact nodes with refs "
            "([e1] button \"Save\" actions=click). Refs are scoped to the returned snapshot id; "
            "use them with act. Read-only."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "window_id": {"type": "string", "description": "Window id from list_windows, e.g. 'w:1a2b3c'."},
                "app": {"type": "string", "description": "Fallback selector: substring of app or title."},
                "interactive_only": {"type": "boolean", "description": "Only actionable nodes (+ancestors)."},
                "skeleton": {"type": "boolean", "description": "Only top levels + actionable nodes."},
                "max_nodes": {"type": "integer", "description": "Node cap (default 160)."},
            },
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True},
    },
    {
        "name": "act",
        "description": _TOOL_ACT_DESC,
        "inputSchema": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": sorted(ACTION_KINDS)},
                "ref": {"type": "string", "description": "Target ref from the current snapshot."},
                "text": {"type": "string", "description": "Text for set_value / type."},
                "keys": {"type": "array", "items": {"type": "string"}, "description": "Key chord for press."},
                "key": {"type": "string", "description": "Single key for key."},
                "direction": {"type": "string", "description": "Scroll direction."},
                "amount": {"type": "integer", "description": "Scroll amount."},
                "x": {"type": "integer", "description": "Screen x for pointer_click."},
                "y": {"type": "integer", "description": "Screen y for pointer_click."},
                "ms": {"type": "integer", "description": "Milliseconds for wait."},
                "refresh": {"type": "boolean", "description": "Refresh snapshot after act (default true)."},
                "instant": {"type": "boolean", "description": "pointer_click only: jump the cursor directly (no eased path)."},
                "duration_ms": {"type": "integer", "description": "pointer_click only: eased cursor travel time in ms (default 120)."},
            },
            "required": ["kind"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": False},
    },
    {
        "name": "pause",
        "description": _TOOL_PAUSE_DESC,
        "inputSchema": {
            "type": "object",
            "properties": {
                "reason": {"type": "string", "description": "Optional short reason shown in status and the HUD."},
                "seconds": {"type": "number", "description": "Optional auto-resume after this many seconds (1-86400)."},
            },
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True},
    },
    {
        "name": "resume",
        "description": _TOOL_RESUME_DESC_TOOL,
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True},
    },
    {
        "name": "capture",
        "description": _TOOL_CAPTURE_DESC,
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["screenshot", "start", "stop"],
                    "description": "screenshot | start (yellow recording border on) | stop",
                },
                "path": {
                    "type": "string",
                    "description": "screenshot only: output PNG path (default: state dir captures/).",
                },
            },
            "required": ["action"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": False},
    },
    {
        "name": "session_resume",
        "description": _TOOL_RESUME_DESC,
        "inputSchema": {
            "type": "object",
            "properties": {
                "session_id": {"type": "string", "description": "Session id from a previous status (omit for the most recent)."},
                "max_nodes": {"type": "integer", "description": "Node cap for the fresh snapshot (default: the saved session's value)."},
            },
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True},
    },
]


def _q(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def format_diff(diff: SnapshotDiff, limit: int = 12) -> List[str]:
    if diff.is_empty:
        return ["diff: no change"]
    lines = ["diff: +%d -%d ~%d" % (len(diff.added), len(diff.removed), len(diff.changed))]
    for change in list(diff.changed)[:limit]:
        bits = []
        for field_name, (before, after) in change.fields.items():
            bits.append("%s %s -> %s" % (field_name, _q(before), _q(after)))
        lines.append("  ~ [%s] %s %s: %s"
                     % (change.ref, change.role, _q(change.label), "; ".join(bits)))
    for node in list(diff.added)[:limit]:
        suffix = (" actions=" + ",".join(node.actions)) if node.actions else ""
        lines.append("  + [%s] %s %s%s" % (node.ref, node.role, _q(node.label()), suffix))
    for node in list(diff.removed)[:limit]:
        lines.append("  - [%s] %s %s" % (node.ref, node.role, _q(node.label())))
    return lines


def format_error(error: Optional[DennError]) -> str:
    if error is None:
        return "error: INTERNAL: unknown error"
    lines = ["error: %s: %s" % (error.code.value, error.message)]
    if error.details:
        try:
            lines.append("details: " + json.dumps(error.details, ensure_ascii=False))
        except (TypeError, ValueError):
            pass
    hint = {
        ErrorCode.REF_OUT_OF_SNAPSHOT: "hint: call snapshot again and use refs from the new snapshot.",
        ErrorCode.STALE_REF: "hint: the UI changed; call snapshot again.",
        ErrorCode.AMBIGUOUS_TARGET: "hint: pass window_id from list_windows.",
        ErrorCode.NOT_SUPPORTED: "hint: pick another node/action; this node has no such pattern.",
        ErrorCode.NOT_FOUND: "hint: call list_windows to see current window ids.",
        ErrorCode.PAUSED_BY_USER: (
            "hint: desktop control is paused by the human — stop and wait for resume "
            "(Ctrl+Alt+P or the resume tool); do not retry or bypass."),
        ErrorCode.CONTROL_DENIED: (
            "hint: the human denied the mouse/keyboard takeover — do not retry it; ask the "
            "human or use a non-intrusive action (click / set_value)."),
        ErrorCode.USER_CONTROL: (
            "hint: the human is using the desktop — stop now and hand control back; wait until "
            "they are idle before asking again."),
        ErrorCode.CONTROL_UNAVAILABLE: (
            "hint: the consent prompt could not be shown — mouse/keyboard takeover refused; "
            "use semantic actions (click / set_value) instead."),
    }.get(error.code)
    if hint:
        lines.append(hint)
    return "\n".join(lines)


class McpServer:
    """Pure message handler (no I/O) so it is easy to unit-test."""

    def __init__(self, session: Session, *, backend_name: str = "", hud_enabled: bool = False,
                 protocol_version: str = PROTOCOL_VERSION) -> None:
        self.session = session
        self.backend_name = backend_name or getattr(session.backend, "name", "")
        self.hud_enabled = bool(hud_enabled)
        self.protocol_version = protocol_version
        self.initialized = False

    # -- JSON-RPC dispatch ------------------------------------------------
    def handle(self, message: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        method = message.get("method")
        has_id = "id" in message and message.get("id") is not None
        request_id = message.get("id")

        if method == "initialize":
            params = message.get("params") if isinstance(message.get("params"), dict) else {}
            version = str(params.get("protocolVersion") or self.protocol_version)
            self.initialized = True
            return {
                "jsonrpc": "2.0", "id": request_id,
                "result": {
                    "protocolVersion": version,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": SERVER_NAME, "version": __version__},
                },
            }
        if method in ("notifications/initialized", "notifications/cancelled"):
            return None
        if method == "ping":
            return {"jsonrpc": "2.0", "id": request_id, "result": {}}
        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": request_id, "result": {"tools": TOOLS}}
        if method == "tools/call":
            params = message.get("params") if isinstance(message.get("params"), dict) else {}
            name = str(params.get("name") or "")
            arguments = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
            text, is_error = self.call_tool(name, arguments)
            return {
                "jsonrpc": "2.0", "id": request_id,
                "result": {"content": [{"type": "text", "text": text}], "isError": bool(is_error)},
            }
        if not has_id:
            return None
        return {
            "jsonrpc": "2.0", "id": request_id,
            "error": {"code": -32601, "message": "Method not found: %s" % method},
        }

    # -- tools ------------------------------------------------------------
    def call_tool(self, name: str, arguments: Dict[str, Any]) -> Tuple[str, bool]:
        try:
            if name == "status":
                return self._status(), False
            if name == "list_windows":
                return self._list_windows(arguments), False
            if name == "snapshot":
                return self._snapshot(arguments), False
            if name == "act":
                return self._act(arguments)
            if name == "pause":
                return self._pause(arguments)
            if name == "resume":
                return self._resume(arguments)
            if name == "capture":
                return self._capture(arguments)
            if name == "session_resume":
                return self._session_resume(arguments), False
            return ("error: unknown tool %r (available: status, list_windows, snapshot, act, "
                    "pause, resume, capture, session_resume)" % name, True)
        except DennError as exc:
            return format_error(exc), True
        except Exception as exc:  # noqa: BLE001 - never crash the server loop
            return "error: INTERNAL: %s: %s" % (type(exc).__name__, exc), True

    def _status(self) -> str:
        lines = [
            "denn-computer-use %s" % __version__,
            "backend: %s" % self.backend_name,
            "hud: %s" % ("on" if self.hud_enabled else "off"),
            "session: %s" % self.session.session_id,
        ]
        snap = self.session.current
        if snap is None:
            lines.append("snapshot: none (call snapshot first)")
        else:
            lines.append("snapshot: %s  window=%s  app=%s  title=%s  nodes=%d  complete=%s"
                         % (snap.snapshot_id, snap.window_id, snap.app, _q(snap.title),
                            len(snap.nodes), snap.complete))
        # Machine-readable capability declaration (mirrored in the SKILL guide).
        if self.backend_name == "uia":
            lines.append(
                "capabilities: surfaces=uia; selectors=window_id,app; actions=click,set_value,type,"
                "focus,toggle,check,uncheck,select,expand,collapse,scroll,wait,press,key,pointer_click; "
                "patterns=invoke,selectionitem,toggle,expandcollapse,value,scroll,scrollitem,text; "
                "capture=screenshot,start,stop; no_vision=true; no_cdp=true; "
                "mouse_free=true (except pointer_click)")
        elif self.backend_name == "fake":
            lines.append(
                "capabilities: surfaces=fake; selectors=window_id,app; actions=click,set_value,type,"
                "focus,toggle,check,uncheck,select,expand,collapse,scroll,wait,press,key; "
                "capture=screenshot,start,stop; no_vision=true; no_cdp=true; demo_only=true")
        else:
            lines.append("capabilities: backend=%s; actions=depend-on-backend" % self.backend_name)
        lines.append("control: %s" % control.describe(self.session.control_state()))
        lines.append("consent: %s" % self._consent_summary())
        try:
            from . import hotkey as hotkey_mod
            lines.append("hotkey: %s" % hotkey_mod.active_status())
        except Exception:  # noqa: BLE001 - status must never fail
            pass
        lines.append("tools: status, list_windows, snapshot, act, pause, resume, capture, session_resume")
        return "\n".join(lines)

    def _consent_summary(self) -> str:
        provider = self.session.consent
        if not getattr(provider, "enabled", False):
            return "off (auto-allow: non-desktop backend or DENN_CONSENT=0)"
        return "dialog (countdown=%gs, idle_after_deny=%gs, granted=%s)" % (
            float(getattr(provider, "countdown_s", 0) or 0),
            float(getattr(provider, "idle_s", 0) or 0),
            "yes" if self.session.consent_granted else "no",
        )

    def _list_windows(self, arguments: Dict[str, Any]) -> str:
        needle = str(arguments.get("app") or "").strip().lower()
        windows = self.session.list_windows()
        if needle:
            windows = [win for win in windows
                       if needle in (win.app or "").lower() or needle in (win.title or "").lower()]
        if not windows:
            return "windows=0 (no visible window matched)"
        lines = ["windows=%d" % len(windows)]
        for win in windows[:40]:
            bounds = win.bounds or (0, 0, 0, 0)
            lines.append("%s  [%s]  %s  pid=%s  bounds=%d,%d,%d,%d"
                         % (win.window_id, win.app, win.title, win.pid,
                            bounds[0], bounds[1], bounds[2], bounds[3]))
        if len(windows) > 40:
            lines.append("... (%d more)" % (len(windows) - 40))
        return "\n".join(lines)

    def _snapshot(self, arguments: Dict[str, Any]) -> str:
        try:
            max_nodes = int(arguments.get("max_nodes") or DEFAULT_MAX_NODES)
        except (TypeError, ValueError):
            raise DennError(ErrorCode.INVALID_ARGS, "max_nodes must be an integer")
        max_nodes = max(5, min(600, max_nodes))
        snap = self.session.snapshot(
            window_id=arguments.get("window_id") or None,
            app=arguments.get("app") or None,
            interactive_only=bool(arguments.get("interactive_only")),
            skeleton=bool(arguments.get("skeleton")),
            max_nodes=max_nodes,
        )
        return "\n".join(self._format_snapshot(snap))

    def _format_snapshot(self, snap: Any) -> List[str]:
        lines = [
            "snapshot %s  surface=%s  window=%s  app=%s  title=%s  nodes=%d  complete=%s"
            % (snap.snapshot_id, snap.surface.value, snap.window_id, snap.app, _q(snap.title),
               len(snap.nodes), str(snap.complete).lower()),
        ]
        lines.extend(snap.tree_lines())
        lines.append('refs: use "@%s:eN" with act (bare "eN" also resolves to this snapshot); '
                     "refs expire after the next act." % snap.snapshot_id)
        if not snap.complete:
            lines.append("note: tree was truncated at %d nodes; raise max_nodes or pass "
                         "interactive_only=true." % len(snap.nodes))
        return lines

    def _capture(self, arguments: Dict[str, Any]) -> Tuple[str, bool]:
        action = str(arguments.get("action") or "screenshot").strip().lower()
        hud = self.session.hud
        if action == "start":
            if hud is not None:
                hud.capture_frame(True)
            return ("ok: capture_frame on — yellow border shown while recording; "
                    "HUD overlays stay out of captures"), False
        if action == "stop":
            if hud is not None:
                hud.capture_frame(False)
            return "ok: capture_frame off", False
        if action == "screenshot":
            path = arguments.get("path")
            if hud is not None:
                hud.flash_capture(350)
            time.sleep(0.06)
            saved, width, height = capture_screen(path)
            return ("ok: screenshot saved %s  size=%dx%d  "
                    "(overlays excluded from capture; yellow border flashed)" % (saved, width, height)), False
        return ("error: unknown capture action %r (use screenshot | start | stop)" % action), True

    def _session_resume(self, arguments: Dict[str, Any]) -> str:
        session_id = arguments.get("session_id") or None
        max_nodes = arguments.get("max_nodes")
        if max_nodes is not None:
            try:
                max_nodes = max(5, min(600, int(max_nodes)))
            except (TypeError, ValueError):
                raise DennError(ErrorCode.INVALID_ARGS, "max_nodes must be an integer")
        record, snap = self.session.resume(session_id, max_nodes=max_nodes)
        header = (
            "resumed session %s  previous_snapshot=%s  previous_window=%s  last_action=%s"
            % (record.get("session_id"), record.get("snapshot_id") or "-",
               record.get("window_id") or "-", record.get("last_action") or "-")
        )
        return "\n".join([header] + self._format_snapshot(snap))

    def _act(self, arguments: Dict[str, Any]) -> Tuple[str, bool]:
        payload = dict(arguments or {})
        refresh = payload.pop("refresh", True)
        kind = str(payload.pop("kind", "") or "").strip()
        ref = payload.pop("ref", None)
        text = payload.pop("text", None)
        if not kind:
            raise DennError(ErrorCode.INVALID_ARGS, "act requires 'kind'")
        extra = {key: value for key, value in payload.items() if value is not None}
        action = Action(kind=kind, ref=ref, text=text, args=extra)
        result = self.session.act(action, refresh=bool(refresh))
        if not result.ok:
            return format_error(result.error), True
        lines = ["ok: %s" % describe_action(result.action)]
        if result.effects:
            lines.append("effects: " + "; ".join(result.effects))
        if result.snapshot_id:
            lines.append("snapshot: %s" % result.snapshot_id)
        if result.diff is not None:
            lines.extend(format_diff(result.diff))
        if result.snapshot_id:
            lines.append('refs: use "@%s:eN" from this snapshot; call snapshot for the full tree.'
                         % result.snapshot_id)
        return "\n".join(lines), False

    def _pause(self, arguments: Dict[str, Any]) -> Tuple[str, bool]:
        reason = str(arguments.get("reason") or "").strip()
        seconds = arguments.get("seconds")
        if seconds is not None:
            try:
                seconds = float(seconds)
            except (TypeError, ValueError):
                raise DennError(ErrorCode.INVALID_ARGS, "seconds must be a number")
        state = self.session.set_paused(True, by="ai:pause", reason=reason, seconds=seconds)
        return (
            "ok: paused — %s\nnote: every write action now returns PAUSED_BY_USER; read-only tools "
            "(status/list_windows/snapshot) and act wait still work. Call resume to clear the pause."
            % control.describe(state),
            False,
        )

    def _resume(self, arguments: Dict[str, Any]) -> Tuple[str, bool]:
        state = self.session.set_paused(False, by="ai:resume")
        return (
            "ok: resumed — %s\nnote: mouse/keyboard takeover (type/press/key/pointer_click) still "
            "asks the human for consent first." % control.describe(state),
            False,
        )


# ---------------------------------------------------------------- stdio loop

def _write(stream: Any, payload: Dict[str, Any]) -> None:
    data = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
    stream.write(data)
    stream.flush()


def serve_stdio(server: McpServer, stdin: Any = None, stdout: Any = None) -> None:
    """Read newline-delimited JSON-RPC from ``stdin`` until EOF."""
    in_stream = stdin if stdin is not None else sys.stdin.buffer
    out_stream = stdout if stdout is not None else sys.stdout.buffer
    for raw in in_stream:
        if not raw:
            break
        if isinstance(raw, bytes):
            line = raw.decode("utf-8", "replace").strip()
        else:
            line = str(raw).strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except ValueError:
            _write(out_stream, {"jsonrpc": "2.0", "id": None,
                                "error": {"code": -32700, "message": "Parse error"}})
            continue
        if not isinstance(message, dict):
            _write(out_stream, {"jsonrpc": "2.0", "id": None,
                                "error": {"code": -32600, "message": "Invalid Request"}})
            continue
        try:
            response = server.handle(message)
        except Exception as exc:  # noqa: BLE001 - keep serving
            if "id" in message and message.get("id") is not None:
                response = {"jsonrpc": "2.0", "id": message.get("id"),
                            "error": {"code": -32603, "message": "Internal error: %s" % exc}}
            else:
                response = None
        if response is not None:
            response.setdefault("jsonrpc", "2.0")
            response["id"] = message.get("id")
            _write(out_stream, response)


# ---------------------------------------------------------------- runtime

def _build_consent(backend_name: str):
    """Dialog consent for the real desktop (uia); off for fake / DENN_CONSENT=0."""
    flag = os.environ.get("DENN_CONSENT", "").strip().lower()
    if flag in ("0", "false", "off", "no"):
        return AutoConsent()
    if backend_name == "uia" or flag in ("1", "true", "on", "yes"):
        return DialogConsent()
    return AutoConsent()


def build_runtime(backend: Optional[str] = None, *, no_hud: bool = False) -> Tuple[McpServer, Hud, bool]:
    backend_key = backend or os.environ.get("DENN_BACKEND") or default_backend_name()
    instance = create_backend(backend_key)
    session = Session(instance, hud=None, consent=_build_consent(instance.name))
    hud_env = os.environ.get("DENN_HUD", "").strip().lower()
    use_hud = (not no_hud) and os.name == "nt" and hud_env not in ("0", "false", "off", "no")
    if use_hud:
        # Per-session identity colour/label so parallel conversations (and
        # vdesk hosts) are easy to tell apart on screen.
        try:
            hud = TkHud(identity=session.session_id)
        except Exception:  # noqa: BLE001 - no Tk/display: fall back silently
            hud = NullHud()
            use_hud = False
    else:
        hud = NullHud()
    session.hud = hud
    if use_hud:
        # Real mouse/keyboard input (pointer_click, type fallback, press/key)
        # paints a soft dot/ring at the pointer, plus a keycap/typing pill;
        # semantic UIA actions never trigger either.
        try:
            from .backends import _win32 as _win32_inputs
            _win32_inputs.set_input_observer(
                lambda kind, x, y: hud.ripple(x, y, kind))
            _win32_inputs.set_key_observer(
                lambda kind, label, x, y: hud.keycap(label, kind, x, y))
        except Exception:  # noqa: BLE001
            pass
    server = McpServer(session, backend_name=instance.name, hud_enabled=use_hud)
    # No startup banner: the HUD stays hidden until a tool actually touches
    # the desktop (and hides itself again a moment after the result).
    return server, hud, use_hud


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="denn-cu-mcp", description="denn-computer-use stdio MCP server")
    parser.add_argument("--backend", default=None, help="fake | uia (default: uia on Windows, fake elsewhere)")
    parser.add_argument("--no-hud", action="store_true", help="disable the top-right HUD")
    parser.add_argument("--version", action="version", version="denn-computer-use %s" % __version__)
    args = parser.parse_args(argv)
    try:
        server, hud, use_hud = build_runtime(args.backend, no_hud=args.no_hud)
    except DennError as exc:
        print("[denn-cu] %s" % exc, file=sys.stderr, flush=True)
        return 1
    hotkey = None
    try:
        from .hotkey import HotkeyListener
        hotkey = HotkeyListener(
            lambda: server.session.toggle_paused(by="user:hotkey"),
            on_poll=server.session.observe_control_state,
        ).start()
    except Exception as exc:  # noqa: BLE001 - hotkey is best-effort
        print("[denn-cu] hotkey listener unavailable: %s" % exc, file=sys.stderr, flush=True)
    print("[denn-cu] MCP server ready backend=%s hud=%s hotkey=%s%s"
          % (server.backend_name, "on" if use_hud else "off",
             "on" if (hotkey is not None and hotkey.registered) else "off",
             (" (%s)" % hotkey.spec) if (hotkey is not None and hotkey.registered) else ""),
          file=sys.stderr, flush=True)
    try:
        serve_stdio(server)
    except KeyboardInterrupt:
        pass
    finally:
        if hotkey is not None:
            try:
                hotkey.stop()
            except Exception:  # noqa: BLE001
                pass
        try:
            from .backends import _win32 as _win32_inputs
            _win32_inputs.set_input_observer(None)
            _win32_inputs.set_key_observer(None)
        except Exception:  # noqa: BLE001
            pass
        try:
            hud.close()
        except Exception:  # noqa: BLE001
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())