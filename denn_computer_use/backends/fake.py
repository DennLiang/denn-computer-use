"""In-memory demo backend: one scripted "Demo Notes" window.

Purpose: exercise Session / refs / diff / HUD without touching a real
desktop. It is NOT a UI automation backend.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, List, Optional, Sequence, Tuple

from ..errors import DennError, ErrorCode
from ..models import Action, ActionKind, Node, Snapshot, Surface, WindowInfo
from .base import Backend


def _q(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


@dataclass
class _NotesState:
    text: str = ""
    status: str = "Ready"


DEFAULT_WINDOWS: Tuple[WindowInfo, ...] = (
    WindowInfo(window_id="demo-notes", app="Demo Notes", title="Demo Notes",
               pid=4242, surface=Surface.FAKE, bounds=(100, 100, 520, 360)),
    WindowInfo(window_id="demo-calc", app="Calculator", title="Calculator",
               pid=4243, surface=Surface.FAKE, bounds=(700, 120, 320, 440)),
)


class FakeBackend(Backend):
    name = "fake"
    surfaces = (Surface.FAKE,)

    def __init__(self, windows: Optional[Sequence[WindowInfo]] = None) -> None:
        self._windows: List[WindowInfo] = list(windows) if windows is not None else list(DEFAULT_WINDOWS)
        self._notes = _NotesState()

    # -- observation ------------------------------------------------
    def list_windows(self) -> List[WindowInfo]:
        return list(self._windows)

    def _select_window(self, window_id: Optional[str], app: Optional[str]) -> WindowInfo:
        if window_id:
            for win in self._windows:
                if win.window_id == window_id:
                    return win
            raise DennError(ErrorCode.NOT_FOUND, "window not found: %s" % window_id,
                            details={"window_id": window_id})
        if app:
            needle = app.lower()
            matches = [w for w in self._windows if needle in (w.app or "").lower() or needle in (w.title or "").lower()]
            if not matches:
                raise DennError(ErrorCode.NOT_FOUND, "no window matches app %r" % app)
            if len(matches) > 1:
                raise DennError(
                    ErrorCode.AMBIGUOUS_TARGET,
                    "app %r matches %d windows; pass window_id" % (app, len(matches)),
                    details={"candidates": [w.window_id for w in matches]},
                )
            return matches[0]
        if len(self._windows) == 1:
            return self._windows[0]
        raise DennError(
            ErrorCode.AMBIGUOUS_TARGET,
            "%d windows available; pass window_id or app" % len(self._windows),
            details={"candidates": [w.window_id for w in self._windows]},
        )

    def snapshot(
        self,
        *,
        window_id: Optional[str] = None,
        app: Optional[str] = None,
        interactive_only: bool = False,
        skeleton: bool = False,
        max_nodes: int = 200,
        root: Optional[str] = None,
    ) -> Snapshot:
        win = self._select_window(window_id, app)
        full = self._build_nodes(win)
        complete = len(full) <= max_nodes
        nodes: Sequence[Node] = full
        if skeleton:
            nodes = tuple(n for n in nodes if n.role in ("window", "edit", "button"))
        if interactive_only:
            nodes = tuple(n for n in nodes if n.actions or n.role == "window")
        nodes = tuple(nodes[: max(1, int(max_nodes))])
        return Snapshot(
            snapshot_id="",
            surface=Surface.FAKE,
            app=win.app,
            window_id=win.window_id,
            title=win.title,
            pid=win.pid,
            nodes=nodes,
            complete=complete,
            meta={"backend": "fake"},
        )

    def _build_nodes(self, win: WindowInfo) -> Tuple[Node, ...]:
        if win.window_id != "demo-notes":
            return (
                Node(ref="e1", role="window", name=win.title or win.app, key="%s:root" % win.window_id,
                     depth=0, window_id=win.window_id, states=("enabled",),
                     actions=(ActionKind.FOCUS,), bounds=win.bounds),
            )
        state = self._notes
        wid = win.window_id
        return (
            Node(ref="e1", role="window", name=win.title, key="win", depth=0, window_id=wid,
                 states=("enabled",), actions=(ActionKind.FOCUS,), bounds=win.bounds),
            Node(ref="e2", role="edit", name="Note", value=state.text, key="note-edit",
                 automation_id="note-edit", states=("enabled",),
                 actions=(ActionKind.SET_VALUE, ActionKind.TYPE, ActionKind.FOCUS),
                 bounds=(116, 150, 488, 180), parent="e1", depth=1, window_id=wid),
            Node(ref="e3", role="button", name="Save", key="btn-save", automation_id="btn-save",
                 states=("enabled",), actions=(ActionKind.CLICK, ActionKind.FOCUS),
                 bounds=(116, 342, 80, 28), parent="e1", depth=1, window_id=wid),
            Node(ref="e4", role="button", name="Clear", key="btn-clear", automation_id="btn-clear",
                 states=("enabled",), actions=(ActionKind.CLICK, ActionKind.FOCUS),
                 bounds=(204, 342, 80, 28), parent="e1", depth=1, window_id=wid),
            Node(ref="e5", role="text", name=state.status, key="status-text",
                 states=("enabled",), actions=(),
                 bounds=(300, 342, 160, 28), parent="e1", depth=1, window_id=wid),
        )

    # -- acting ------------------------------------------------------
    def act(self, action: Action, target: Optional[Node], snapshot: Snapshot, **kwargs: Any) -> Sequence[str]:
        # No real input here, so the consent guard (kwargs["guard"]) is never called.
        if action.kind == ActionKind.WAIT:
            return ("waited %sms" % action.args.get("ms", 0),)
        if target is None:
            raise DennError(ErrorCode.INVALID_ARGS, "action %r requires a ref" % action.kind)
        if target.window_id != "demo-notes":
            raise DennError(ErrorCode.NOT_SUPPORTED, "the fake backend only scripts the Demo Notes window")
        if "disabled" in target.states:
            raise DennError(ErrorCode.DISABLED, "%s %r is disabled" % (target.role, target.name))
        if action.kind not in target.actions:
            raise DennError(
                ErrorCode.NOT_SUPPORTED,
                "%s %r does not support %r" % (target.role, target.name, action.kind),
                details={"supported": list(target.actions)},
            )
        state = self._notes
        if action.kind == ActionKind.SET_VALUE:
            if action.text is None:
                raise DennError(ErrorCode.INVALID_ARGS, "set_value requires text")
            old = state.text
            state.text = action.text
            self._touch()
            return ("value: %s -> %s" % (_q(old), _q(action.text)),)
        if action.kind == ActionKind.TYPE:
            if action.text is None:
                raise DennError(ErrorCode.INVALID_ARGS, "type requires text")
            state.text += action.text
            self._touch()
            return ("appended %d chars" % len(action.text),)
        if action.kind == ActionKind.CLICK:
            if target.key == "btn-save":
                state.status = "Saved" if state.text else "Ready"
                return ("invoked Save",)
            if target.key == "btn-clear":
                state.text = ""
                state.status = "Ready"
                return ("invoked Clear",)
            raise DennError(ErrorCode.NOT_SUPPORTED, "no scripted click for %r" % (target.key,))
        if action.kind == ActionKind.FOCUS:
            return ("focused %s" % (target.name or target.key or target.ref),)
        raise DennError(ErrorCode.NOT_SUPPORTED, "fake backend does not implement %r" % action.kind)

    def _touch(self) -> None:
        self._notes.status = "Unsaved changes" if self._notes.text else "Ready"