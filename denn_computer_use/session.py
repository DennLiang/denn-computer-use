"""Session: the observe -> act -> verify loop, ref-scoped to the latest snapshot."""
from __future__ import annotations

import os
import time
import unicodedata
import uuid
from collections import OrderedDict
from dataclasses import replace
from typing import Any, Dict, List, Mapping, Optional, Union

from . import session_store
from .backends.base import Backend
from .errors import DennError, ErrorCode
from .hud import Hud, HudEvent
from .ladder import surface_mode_label
from .models import Action, ActionKind, ActResult, Node, Snapshot, SnapshotDiff, WindowInfo, parse_ref

# Actions that can change the UI; if the immediate post-act snapshot shows no
# diff we wait a little and look once more so slow providers are not missed.
_SETTLE_RETRY_KINDS = frozenset((
    ActionKind.CLICK, ActionKind.CHECK, ActionKind.UNCHECK, ActionKind.SELECT,
    ActionKind.EXPAND, ActionKind.COLLAPSE, ActionKind.TOGGLE,
    ActionKind.SET_VALUE, ActionKind.TYPE, ActionKind.PRESS, ActionKind.KEY,
    ActionKind.SCROLL, ActionKind.POINTER_CLICK,
))


def new_snapshot_id() -> str:
    return "s" + uuid.uuid4().hex[:8]


def new_session_id() -> str:
    return "c" + uuid.uuid4().hex[:8]


def describe_action(action: Action) -> str:
    parts = [action.kind]
    if action.ref:
        parts.append(action.ref)
    if action.text is not None:
        parts.append(repr(action.text))
    for key, value in action.args.items():
        parts.append("%s=%s" % (key, value))
    return " ".join(parts)


def _short(text: str, budget: int = 44) -> str:
    """Trim to a display budget (CJK/fullwidth = 2 units, ASCII = 1 unit)."""
    text = " ".join(text.split())
    width = 0
    for index, ch in enumerate(text):
        width += 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
        if width > budget:
            return text[: max(0, index - 1)].rstrip() + "…"
    return text


def _clip(value: Any, limit: int = 14) -> str:
    text = repr(value) if isinstance(value, str) else str(value)
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _brief_diff(diff: SnapshotDiff) -> str:
    """Compact one-line diff summary for the HUD (full details stay in ActResult)."""
    if diff.is_empty:
        return "无变化"
    bits = []
    if diff.changed:
        bits.append("%d 处变化" % len(diff.changed))
    if diff.added:
        bits.append("+%d" % len(diff.added))
    if diff.removed:
        bits.append("-%d" % len(diff.removed))
    text = " ".join(bits)
    if diff.changed:
        field_name, (before, after) = next(iter(diff.changed[0].fields.items()))
        text += "：%s %s → %s" % (field_name, _clip(before), _clip(after))
    return text


class Session:
    def __init__(self, backend: Backend, *, history: int = 8, hud: Optional[Hud] = None,
                 session_id: Optional[str] = None, persist: bool = True,
                 settle: float = 0.08, retry_delay: float = 0.0) -> None:
        self.backend = backend
        self.history = max(1, int(history))
        self.hud = hud
        self.session_id = session_id or new_session_id()
        if os.environ.get("DENN_PERSIST", "").strip().lower() in ("0", "false", "off", "no"):
            persist = False
        self._persist_enabled = bool(persist)
        self.settle = max(0.0, float(settle))
        self.retry_delay = max(0.0, float(retry_delay))
        self._snapshots: "OrderedDict[str, Snapshot]" = OrderedDict()
        self._last_request: Optional[Dict[str, Any]] = None
        self._last_action: Optional[str] = None
        self.current: Optional[Snapshot] = None

    # -- HUD ------------------------------------------------------------
    def _emit(self, event: HudEvent) -> None:
        if self.hud is None:
            return
        try:
            self.hud.emit(event)
        except Exception:
            pass

    # -- observation ----------------------------------------------------
    def list_windows(self) -> List[WindowInfo]:
        return self.backend.list_windows()

    def snapshot(
        self,
        *,
        window_id: Optional[str] = None,
        app: Optional[str] = None,
        interactive_only: bool = False,
        skeleton: bool = False,
        max_nodes: int = 200,
        root: Optional[str] = None,
        _hud_mode: bool = True,
    ) -> Snapshot:
        request = dict(
            window_id=window_id,
            app=app,
            interactive_only=interactive_only,
            skeleton=skeleton,
            max_nodes=max_nodes,
            root=root,
        )
        raw = self.backend.snapshot(**request)
        if not isinstance(raw, Snapshot):
            raise DennError(ErrorCode.INTERNAL, "backend.snapshot() must return a Snapshot")
        snap = replace(raw, snapshot_id=new_snapshot_id(), created_at=raw.created_at or time.time())
        self._remember(snap)
        self.current = snap
        self._last_request = request
        if _hud_mode:
            self._emit(HudEvent(
                kind="mode",
                mode=surface_mode_label(snap.surface),
                text=_short("观察 %s · %d 个节点" % (snap.snapshot_id, len(snap.nodes))),
            ))
        self._persist()
        return snap

    def _persist(self) -> None:
        """Remember where this session is looking so a new connection can resume."""
        if not self._persist_enabled:
            return
        snap = self.current
        try:
            session_store.save({
                "session_id": self.session_id,
                "updated_at": time.time(),
                "backend": getattr(self.backend, "name", ""),
                "window_id": snap.window_id if snap is not None else None,
                "app": snap.app if snap is not None else "",
                "title": snap.title if snap is not None else "",
                "pid": snap.pid if snap is not None else None,
                "snapshot_id": snap.snapshot_id if snap is not None else None,
                "last_action": self._last_action,
                "request": dict(self._last_request or {}),
            })
        except Exception:  # noqa: BLE001 - persistence must never break control
            pass

    def resume(self, session_id: Optional[str] = None, *, max_nodes: Optional[int] = None):
        """Rebind to a saved session's window and take a fresh snapshot.

        Returns ``(previous_record, fresh_snapshot)``. Falls back from the saved
        window_id to matching by app/title if the window was recreated.
        """
        record = session_store.load(session_id)
        if not record:
            raise DennError(
                ErrorCode.NOT_FOUND,
                "no saved session%s" % ((" %r" % session_id) if session_id else ""),
                details={"session_id": session_id},
            )
        saved_backend = str(record.get("backend") or "")
        current_backend = str(getattr(self.backend, "name", "") or "")
        if saved_backend and current_backend and saved_backend != current_backend:
            raise DennError(
                ErrorCode.NOT_SUPPORTED,
                "saved session %s belongs to backend %r, current backend is %r"
                % (record.get("session_id"), saved_backend, current_backend),
            )
        request = record.get("request") if isinstance(record.get("request"), dict) else {}
        windows = self.list_windows()
        target = None
        saved_window = record.get("window_id")
        if saved_window:
            target = next((w for w in windows if w.window_id == saved_window), None)
        if target is None:
            app = str(record.get("app") or "").lower()
            title = str(record.get("title") or "").lower()
            matches = [w for w in windows
                       if (app and app in (w.app or "").lower())
                       or (title and title in (w.title or "").lower())]
            if len(matches) == 1:
                target = matches[0]
        if target is None:
            raise DennError(
                ErrorCode.NOT_FOUND,
                "window of session %s no longer exists (window_id=%s, app=%s)"
                % (record.get("session_id"), saved_window, record.get("app")),
                details={"window_id": saved_window},
            )
        self.session_id = str(record.get("session_id"))
        try:
            limit = int(max_nodes) if max_nodes else int(request.get("max_nodes") or 200)
        except (TypeError, ValueError):
            limit = 200
        snap = self.snapshot(
            window_id=target.window_id,
            interactive_only=bool(request.get("interactive_only")),
            skeleton=bool(request.get("skeleton")),
            max_nodes=limit,
        )
        return record, snap

    def _remember(self, snap: Snapshot) -> None:
        self._snapshots[snap.snapshot_id] = snap
        while len(self._snapshots) > self.history:
            self._snapshots.popitem(last=False)

    # -- ref resolution -------------------------------------------------
    def resolve(self, ref: str, *, for_act: bool = False) -> Node:
        sid, local = parse_ref(ref)
        current = self.current
        if current is None:
            raise DennError(ErrorCode.REF_OUT_OF_SNAPSHOT, "no snapshot yet; take a snapshot first")
        if sid is not None and sid != current.snapshot_id:
            if for_act:
                raise DennError(
                    ErrorCode.REF_OUT_OF_SNAPSHOT,
                    "ref %r belongs to snapshot %s; current snapshot is %s -- take a new snapshot"
                    % (ref, sid, current.snapshot_id),
                    details={"ref": ref, "snapshot_id": current.snapshot_id},
                )
            snap = self._snapshots.get(sid)
            if snap is None:
                raise DennError(
                    ErrorCode.REF_OUT_OF_SNAPSHOT,
                    "snapshot %s is no longer in history" % sid,
                    details={"ref": ref},
                )
        else:
            snap = current
        node = snap.lookup(local)
        if node is None:
            raise DennError(
                ErrorCode.NOT_FOUND,
                "no node %r in snapshot %s" % (local, snap.snapshot_id),
                details={"ref": ref, "snapshot_id": snap.snapshot_id},
            )
        return node

    # -- acting -----------------------------------------------------------
    def act(self, action: Union[Action, Mapping[str, Any]], *, refresh: bool = True) -> ActResult:
        act = action if isinstance(action, Action) else Action.from_dict(action)
        before = self.current
        if before is None:
            raise DennError(ErrorCode.REF_OUT_OF_SNAPSHOT, "no snapshot yet; take a snapshot first")
        self._emit(HudEvent(kind="action", text=_short(describe_action(act))))
        target: Optional[Node] = None
        try:
            if act.ref is not None:
                target = self.resolve(act.ref, for_act=True)
            effects = tuple(self.backend.act(act, target, before) or ())
        except DennError as exc:
            self._emit(HudEvent(
                kind="result",
                level="error",
                text=_short("✗ %s：%s" % (exc.code.value, exc.message)),
            ))
            return ActResult(ok=False, action=act, error=exc, snapshot_id=before.snapshot_id)
        # Semantic actions get a brief glowing outline around the target
        # element (pointer_click already has its own cursor ripple).
        if (self.hud is not None and target is not None and target.bounds
                and act.kind != ActionKind.POINTER_CLICK):
            try:
                self.hud.highlight(target.bounds, kind=act.kind, label=target.label())
            except Exception:  # noqa: BLE001 - visual feedback never breaks control
                pass
        after: Optional[Snapshot] = None
        diff: Optional[SnapshotDiff] = None
        if refresh and self._last_request is not None:
            if act.kind in _SETTLE_RETRY_KINDS and self.settle > 0:
                # One short settle so a single post-act snapshot sees the new UI.
                time.sleep(self.settle)
            after = self.snapshot(**self._last_request, _hud_mode=False)
            diff = before.diff(after)
            if (diff.is_empty and self.retry_delay > 0
                    and act.kind in _SETTLE_RETRY_KINDS):
                # Opt-in (retry_delay > 0) for slow providers that paint later;
                # off by default so no-op actions don't pay for a second snapshot.
                time.sleep(self.retry_delay)
                after = self.snapshot(**self._last_request, _hud_mode=False)
                diff = before.diff(after)
        self._last_action = describe_action(act)
        self._persist()
        if diff is not None:
            text = "✓ %s · %s" % (describe_action(act), _brief_diff(diff))
        else:
            text = "✓ %s%s" % (describe_action(act), (" · " + "; ".join(effects)) if effects else "")
        self._emit(HudEvent(kind="result", level="ok", text=_short(text)))
        return ActResult(
            ok=True,
            action=act,
            effects=effects,
            snapshot_id=(after or before).snapshot_id,
            diff=diff,
        )

    def diff(self, before: Snapshot, after: Optional[Snapshot] = None) -> SnapshotDiff:
        return before.diff(after or self.current)