"""Session: the observe -> act -> verify loop, ref-scoped to the latest snapshot."""
from __future__ import annotations

import time
import unicodedata
import uuid
from collections import OrderedDict
from dataclasses import replace
from typing import Any, Dict, List, Mapping, Optional, Union

from .backends.base import Backend
from .errors import DennError, ErrorCode
from .hud import Hud, HudEvent
from .ladder import surface_mode_label
from .models import Action, ActResult, Node, Snapshot, SnapshotDiff, WindowInfo, parse_ref


def new_snapshot_id() -> str:
    return "s" + uuid.uuid4().hex[:8]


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
    def __init__(self, backend: Backend, *, history: int = 8, hud: Optional[Hud] = None) -> None:
        self.backend = backend
        self.history = max(1, int(history))
        self.hud = hud
        self._snapshots: "OrderedDict[str, Snapshot]" = OrderedDict()
        self._last_request: Optional[Dict[str, Any]] = None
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
        return snap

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
        after: Optional[Snapshot] = None
        diff: Optional[SnapshotDiff] = None
        if refresh and self._last_request is not None:
            after = self.snapshot(**self._last_request, _hud_mode=False)
            diff = before.diff(after)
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