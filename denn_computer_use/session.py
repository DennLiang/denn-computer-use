"""Session: the observe -> act -> verify loop, ref-scoped to the latest snapshot."""
from __future__ import annotations

import os
import time
import unicodedata
import uuid
from collections import OrderedDict
from dataclasses import replace
from typing import Any, Dict, List, Mapping, Optional, Union

from . import consent as consent_mod
from . import control, session_store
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
        return "no changes"
    bits = []
    if diff.changed:
        bits.append("%d changes" % len(diff.changed))
    if diff.added:
        bits.append("+%d" % len(diff.added))
    if diff.removed:
        bits.append("-%d" % len(diff.removed))
    text = " ".join(bits)
    if diff.changed:
        field_name, (before, after) = next(iter(diff.changed[0].fields.items()))
        text += ": %s %s → %s" % (field_name, _clip(before), _clip(after))
    return text


class Session:
    def __init__(self, backend: Backend, *, history: int = 8, hud: Optional[Hud] = None,
                 session_id: Optional[str] = None, persist: bool = True,
                 settle: float = 0.08, retry_delay: float = 0.0,
                 consent: Optional[Any] = None) -> None:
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
        # human-takeover consent (one "control period"; see consent.py)
        self.consent = consent if consent is not None else consent_mod.AutoConsent()
        self._consent_granted = False
        self._input_floor = 0
        self._denied_at = 0.0
        self._pending_desc = ""
        self._act_used_input = False
        self._paused_shown = False

    # -- HUD ------------------------------------------------------------
    def _emit(self, event: HudEvent) -> None:
        if self.hud is None:
            return
        try:
            self.hud.emit(event)
        except Exception:
            pass

    # -- pause / resume (shared flag) + takeover consent -----------------
    def control_state(self) -> Dict[str, Any]:
        return control.read_state()

    def observe_control_state(self) -> Dict[str, Any]:
        """Re-read the shared pause flag; sync the HUD banner, revoke consent while paused."""
        state = control.read_state()
        paused = bool(state.get("paused"))
        if paused:
            self._revoke_consent()
        if paused != self._paused_shown:
            self._paused_shown = paused
            if self.hud is not None:
                try:
                    self.hud.set_paused(paused, control.banner_text(state) if paused else "")
                except Exception:  # noqa: BLE001 - visual feedback never breaks control
                    pass
        return state

    def set_paused(self, paused: bool, *, by: str = "session", reason: str = "",
                   seconds: Optional[float] = None) -> Dict[str, Any]:
        state = control.set_paused(paused, by=by, reason=reason, seconds=seconds)
        if paused:
            self._revoke_consent()
        self.observe_control_state()
        if paused:
            self._emit(HudEvent(kind="result", level="warn", text=_short(
                "⏸ Desktop control paused (%s)" % (state.get("reason") or by))))
        else:
            self._emit(HudEvent(kind="result", level="ok", text=_short("▶ Desktop control resumed (%s)" % by)))
        return state

    def toggle_paused(self, *, by: str = "user:hotkey", reason: str = "") -> Dict[str, Any]:
        current = control.read_state()
        return self.set_paused(not bool(current.get("paused")), by=by, reason=reason)

    @property
    def consent_granted(self) -> bool:
        """True while a granted mouse/keyboard takeover control period is active."""
        return bool(self._consent_granted)

    def _revoke_consent(self) -> None:
        self._consent_granted = False
        self._input_floor = 0

    def _grant_consent(self, *, grace: bool) -> None:
        self._consent_granted = True
        tick = consent_mod.last_input_tick()
        self._input_floor = tick + (consent_mod.GRACE_MS if grace else 0)
        self._denied_at = 0.0

    def _ensure_consent(self, summary: str, kind: str) -> Optional[DennError]:
        """Ask the human before an invasive action; the refusal error or None."""
        provider = self.consent
        if provider is None or not bool(getattr(provider, "enabled", False)):
            return None
        countdown = float(getattr(provider, "countdown_s", 0) or 0)
        if countdown <= 0:
            return None
        if self._consent_granted:
            if not consent_mod.tick_after(consent_mod.last_input_tick(), self._input_floor):
                return None
            self._revoke_consent()  # the person took the desktop back
        if self._denied_at:
            idle_s = float(getattr(provider, "idle_s", 10) or 0)
            idle = consent_mod.idle_seconds()
            if idle < idle_s:
                return DennError(
                    ErrorCode.USER_CONTROL,
                    "the user is using the desktop; control stays with the user",
                    details={"action": summary, "idle_s": round(idle, 2), "need_idle_s": idle_s},
                )
            self._denied_at = 0.0
        snap = self.current
        window = " · ".join(x for x in ((snap.app, snap.title) if snap is not None else ()) if x)
        request = consent_mod.ConsentRequest(
            kind=kind, summary=summary, window=window, countdown_s=countdown)
        try:
            answer = str(provider.ask(request))
        except Exception:  # noqa: BLE001 - a broken prompt must fail closed
            answer = "error"
        if answer in ("allow", "timeout_allow"):
            self._grant_consent(grace=(answer == "allow"))
            return None
        if answer == "deny":
            self._denied_at = time.time()
            return DennError(
                ErrorCode.CONTROL_DENIED,
                "the user denied the mouse/keyboard takeover",
                details={"action": summary},
            )
        if answer == "user_busy":
            self._denied_at = time.time()
            return DennError(
                ErrorCode.USER_CONTROL,
                "the user is using the desktop; control stays with the user",
                details={"action": summary},
            )
        return DennError(
            ErrorCode.CONTROL_UNAVAILABLE,
            "the consent prompt could not be shown; mouse/keyboard takeover refused",
            details={"action": summary},
        )

    def _keyboard_guard(self, reason: str) -> None:
        """Backend hook: called right before an unforeseen keyboard takeover (set_value fallback)."""
        summary = self._pending_desc or reason
        if reason and reason not in summary:
            summary = "%s [%s]" % (summary, reason)
        error = self._ensure_consent(summary, "keyboard")
        if error is not None:
            raise error
        self._act_used_input = True

    def _guard_control(self, act: Action) -> Optional[DennError]:
        """Pre-act gate: pause flag, then takeover consent for invasive kinds."""
        if act.kind == ActionKind.WAIT:
            return None
        state = self.observe_control_state()
        if state.get("paused"):
            details = {key: state.get(key) for key in ("by", "reason", "set_at", "until")}
            text = "desktop control is paused"
            if state.get("reason"):
                text += " (reason: %s)" % state["reason"]
            if state.get("until"):
                text += "; auto-resume at %s" % time.strftime(
                    "%H:%M:%S", time.localtime(float(state["until"])))
            return DennError(ErrorCode.PAUSED_BY_USER, text, details=details)
        if act.kind in consent_mod.INVASIVE_KINDS:
            return self._ensure_consent(describe_action(act), act.kind)
        return None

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
                text=_short("snapshot %s · %d nodes" % (snap.snapshot_id, len(snap.nodes))),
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
        refusal = self._guard_control(act)
        if refusal is not None:
            self._emit(HudEvent(
                kind="result",
                level="error",
                text=_short("✗ %s: %s" % (refusal.code.value, refusal.message)),
            ))
            return ActResult(ok=False, action=act, error=refusal, snapshot_id=before.snapshot_id)
        target: Optional[Node] = None
        self._pending_desc = describe_action(act)
        self._act_used_input = act.kind in consent_mod.INVASIVE_KINDS
        try:
            if act.ref is not None:
                target = self.resolve(act.ref, for_act=True)
            effects = tuple(self.backend.act(act, target, before, guard=self._keyboard_guard) or ())
        except DennError as exc:
            self._emit(HudEvent(
                kind="result",
                level="error",
                text=_short("✗ %s: %s" % (exc.code.value, exc.message)),
            ))
            return ActResult(ok=False, action=act, error=exc, snapshot_id=before.snapshot_id)
        finally:
            self._pending_desc = ""
        if self._consent_granted and self._act_used_input:
            # Real input was just injected: anything later than this tick is the person.
            self._input_floor = consent_mod.last_input_tick()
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