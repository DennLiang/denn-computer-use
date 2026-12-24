"""Core data model: Snapshot, Node, refs, Action, ActResult, SnapshotDiff.

A Snapshot is one compact, ref-addressable look at a single window. Every
node carries a short ref (``e12``) that is only valid inside that snapshot:
the qualified form is ``@<snapshot_id>:e12``. Refs never survive a newer
snapshot -- callers re-observe instead of guessing.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Mapping, Optional, Tuple

from .errors import DennError, ErrorCode

Bounds = Tuple[int, int, int, int]  # x, y, width, height


class Surface(str, Enum):
    FAKE = "fake"
    UIA = "uia"
    CDP = "cdp"
    WIN32 = "win32"
    VISION = "vision"


class ActionKind:
    """Action names shared by every backend."""

    CLICK = "click"          # semantic press / invoke
    SET_VALUE = "set_value"  # replace the whole value
    TYPE = "type"            # insert text at the caret / append
    FOCUS = "focus"
    PRESS = "press"          # key chord, e.g. args={"keys": ["ctrl", "s"]}
    TOGGLE = "toggle"
    CHECK = "check"
    UNCHECK = "uncheck"
    SELECT = "select"
    EXPAND = "expand"
    COLLAPSE = "collapse"
    SCROLL = "scroll"        # args={"direction": "down", "amount": 3}
    WAIT = "wait"            # args={"ms": 200}
    POINTER_CLICK = "pointer_click"  # args={"x": .., "y": ..}; headed only
    KEY = "key"              # single key, e.g. args={"key": "enter"}


ACTION_KINDS = frozenset(v for k, v in vars(ActionKind).items() if not k.startswith("_"))

_REF_RE = re.compile(r"^@(?P<sid>[A-Za-z0-9]+):(?P<local>[A-Za-z0-9]+)$")
_LOCAL_RE = re.compile(r"^[A-Za-z0-9]+$")


def parse_ref(ref: str) -> Tuple[Optional[str], str]:
    """Split ``@sid:e12`` into ``("sid", "e12")``; bare ``e12`` -> ``(None, "e12")``."""
    if not isinstance(ref, str) or not ref.strip():
        raise DennError(ErrorCode.INVALID_ARGS, "ref must be a non-empty string")
    match = _REF_RE.match(ref)
    if match:
        return match.group("sid"), match.group("local")
    if ref.startswith("@") or ":" in ref or not _LOCAL_RE.match(ref):
        raise DennError(
            ErrorCode.INVALID_ARGS,
            "malformed ref %r (expected 'e12' or '@<snapshot_id>:e12')" % (ref,),
        )
    return None, ref


def format_ref(snapshot_id: str, local: str) -> str:
    return "@%s:%s" % (snapshot_id, local)


@dataclass(frozen=True)
class WindowInfo:
    window_id: str
    app: str = ""
    title: str = ""
    pid: Optional[int] = None
    surface: Surface = Surface.UIA
    bounds: Optional[Bounds] = None
    extra: Mapping[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        data: Dict[str, Any] = {
            "window_id": self.window_id,
            "app": self.app,
            "title": self.title,
            "surface": self.surface.value,
        }
        if self.pid is not None:
            data["pid"] = self.pid
        if self.bounds is not None:
            data["bounds"] = list(self.bounds)
        if self.extra:
            data["extra"] = dict(self.extra)
        return data


@dataclass(frozen=True)
class Node:
    ref: str
    role: str
    name: str = ""
    value: Optional[str] = None
    key: Optional[str] = None            # backend-stable identity inside the window
    automation_id: Optional[str] = None
    states: Tuple[str, ...] = ()
    actions: Tuple[str, ...] = ()
    bounds: Optional[Bounds] = None
    parent: Optional[str] = None
    depth: int = 0
    window_id: Optional[str] = None
    extra: Mapping[str, Any] = field(default_factory=dict)

    def label(self) -> str:
        return self.name or self.value or self.automation_id or self.role

    def to_dict(self) -> Dict[str, Any]:
        data: Dict[str, Any] = {"ref": self.ref, "role": self.role, "depth": self.depth}
        if self.name:
            data["name"] = self.name
        if self.value is not None:
            data["value"] = self.value
        if self.key is not None:
            data["key"] = self.key
        if self.automation_id:
            data["automation_id"] = self.automation_id
        if self.states:
            data["states"] = list(self.states)
        if self.actions:
            data["actions"] = list(self.actions)
        if self.bounds is not None:
            data["bounds"] = list(self.bounds)
        if self.parent is not None:
            data["parent"] = self.parent
        if self.window_id:
            data["window_id"] = self.window_id
        if self.extra:
            data["extra"] = dict(self.extra)
        return data

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "Node":
        return cls(
            ref=str(data["ref"]),
            role=str(data["role"]),
            name=str(data.get("name", "")),
            value=data.get("value"),
            key=data.get("key"),
            automation_id=data.get("automation_id"),
            states=tuple(data.get("states", ())),
            actions=tuple(data.get("actions", ())),
            bounds=tuple(data["bounds"]) if data.get("bounds") is not None else None,
            parent=data.get("parent"),
            depth=int(data.get("depth", 0)),
            window_id=data.get("window_id"),
            extra=dict(data.get("extra", {})),
        )


def render_node(node: Node) -> str:
    """One-line human readable form used by the CLI and tree lines."""
    parts = ["[%s] %s" % (node.ref, node.role)]
    if node.name:
        parts.append(json.dumps(node.name, ensure_ascii=False))
    if node.value is not None:
        parts.append("value=%s" % json.dumps(node.value, ensure_ascii=False))
    if node.actions:
        parts.append("actions=" + ",".join(node.actions))
    if node.states:
        parts.append("states=" + ",".join(node.states))
    return " ".join(parts)


@dataclass(frozen=True)
class Snapshot:
    snapshot_id: str = ""
    surface: Surface = Surface.FAKE
    app: str = ""
    window_id: Optional[str] = None
    title: str = ""
    pid: Optional[int] = None
    nodes: Tuple[Node, ...] = ()
    complete: bool = True
    created_at: float = 0.0
    meta: Mapping[str, Any] = field(default_factory=dict)

    def lookup(self, local_ref: str) -> Optional[Node]:
        for node in self.nodes:
            if node.ref == local_ref:
                return node
        return None

    def find_ref(self, ref: str) -> Optional[Node]:
        sid, local = parse_ref(ref)
        if sid is not None and sid != self.snapshot_id:
            return None
        return self.lookup(local)

    def find(self, *, role: Optional[str] = None, name: Optional[str] = None,
             contains: Optional[str] = None) -> List[Node]:
        out: List[Node] = []
        for node in self.nodes:
            if role is not None and node.role.lower() != role.lower():
                continue
            if name is not None and node.name != name:
                continue
            if contains is not None and contains.lower() not in (node.name or "").lower():
                continue
            out.append(node)
        return out

    def tree_lines(self) -> List[str]:
        children: Dict[Optional[str], List[Node]] = {}
        for node in self.nodes:
            children.setdefault(node.parent, []).append(node)
        lines: List[str] = []

        def walk(parent: Optional[str], level: int) -> None:
            for child in children.get(parent, []):
                lines.append("  " * level + render_node(child))
                walk(child.ref, level + 1)

        walk(None, 0)
        return lines

    def diff(self, after: "Snapshot") -> "SnapshotDiff":
        before_map = {_identity(n): n for n in self.nodes}
        after_map = {_identity(n): n for n in after.nodes}
        added = tuple(n for k, n in after_map.items() if k not in before_map)
        removed = tuple(n for k, n in before_map.items() if k not in after_map)
        changed: List[NodeChange] = []
        for k, before_node in before_map.items():
            after_node = after_map.get(k)
            if after_node is None:
                continue
            fields: Dict[str, Tuple[Any, Any]] = {}
            for field_name in _DIFF_FIELDS:
                before_value = getattr(before_node, field_name)
                after_value = getattr(after_node, field_name)
                if before_value != after_value:
                    fields[field_name] = (before_value, after_value)
            if fields:
                changed.append(NodeChange(
                    key=k,
                    ref=after_node.ref,
                    role=after_node.role,
                    label=after_node.label(),
                    fields=fields,
                ))
        return SnapshotDiff(added=added, removed=removed, changed=tuple(changed))

    def to_dict(self) -> Dict[str, Any]:
        data: Dict[str, Any] = {
            "snapshot_id": self.snapshot_id,
            "surface": self.surface.value,
            "app": self.app,
            "title": self.title,
            "nodes": [n.to_dict() for n in self.nodes],
            "complete": self.complete,
        }
        if self.window_id is not None:
            data["window_id"] = self.window_id
        if self.pid is not None:
            data["pid"] = self.pid
        if self.created_at:
            data["created_at"] = self.created_at
        if self.meta:
            data["meta"] = dict(self.meta)
        return data

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "Snapshot":
        return cls(
            snapshot_id=str(data.get("snapshot_id", "")),
            surface=Surface(data.get("surface", "fake")),
            app=str(data.get("app", "")),
            window_id=data.get("window_id"),
            title=str(data.get("title", "")),
            pid=data.get("pid"),
            nodes=tuple(Node.from_dict(n) for n in data.get("nodes", ())),
            complete=bool(data.get("complete", True)),
            created_at=float(data.get("created_at", 0.0)),
            meta=dict(data.get("meta", {})),
        )


_DIFF_FIELDS = ("role", "name", "value", "states", "actions", "bounds")


def _identity(node: Node) -> str:
    if node.key:
        return node.key
    return "%s|%s|%s" % (node.role, node.name, node.bounds)


@dataclass(frozen=True)
class NodeChange:
    key: str
    ref: str
    role: str
    label: str
    fields: Mapping[str, Tuple[Any, Any]]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "key": self.key,
            "ref": self.ref,
            "role": self.role,
            "label": self.label,
            "fields": {k: [v[0], v[1]] for k, v in self.fields.items()},
        }


@dataclass(frozen=True)
class SnapshotDiff:
    added: Tuple[Node, ...] = ()
    removed: Tuple[Node, ...] = ()
    changed: Tuple[NodeChange, ...] = ()

    @property
    def is_empty(self) -> bool:
        return not (self.added or self.removed or self.changed)

    def summary(self) -> str:
        if self.is_empty:
            return "no change"
        parts = ["+%d -%d ~%d" % (len(self.added), len(self.removed), len(self.changed))]
        for change in self.changed:
            bits = []
            for field_name, (before, after) in change.fields.items():
                bits.append("%s %s -> %s" % (
                    field_name,
                    json.dumps(before, ensure_ascii=False),
                    json.dumps(after, ensure_ascii=False),
                ))
            parts.append("~ [%s] %s %s: %s" % (
                change.ref, change.role, json.dumps(change.label, ensure_ascii=False), "; ".join(bits),
            ))
        for node in self.added:
            parts.append("+ [%s] %s %s" % (node.ref, node.role, json.dumps(node.label(), ensure_ascii=False)))
        for node in self.removed:
            parts.append("- [%s] %s %s" % (node.ref, node.role, json.dumps(node.label(), ensure_ascii=False)))
        return " | ".join(parts)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "empty": self.is_empty,
            "added": [n.to_dict() for n in self.added],
            "removed": [n.to_dict() for n in self.removed],
            "changed": [c.to_dict() for c in self.changed],
        }


@dataclass(frozen=True)
class Action:
    kind: str
    ref: Optional[str] = None
    text: Optional[str] = None
    args: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.kind not in ACTION_KINDS:
            raise DennError(ErrorCode.INVALID_ARGS, "unknown action kind %r" % (self.kind,))

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "Action":
        if not isinstance(data, Mapping):
            raise DennError(ErrorCode.INVALID_ARGS, "action must be a mapping")
        payload = dict(data)
        kind = payload.pop("kind", None)
        if not kind:
            raise DennError(ErrorCode.INVALID_ARGS, "action requires 'kind'")
        ref = payload.pop("ref", None)
        text = payload.pop("text", None)
        return cls(kind=str(kind), ref=ref, text=text, args=payload)

    def to_dict(self) -> Dict[str, Any]:
        data: Dict[str, Any] = {"kind": self.kind}
        if self.ref is not None:
            data["ref"] = self.ref
        if self.text is not None:
            data["text"] = self.text
        data.update(self.args)
        return data


@dataclass(frozen=True)
class ActResult:
    ok: bool
    action: Action
    effects: Tuple[str, ...] = ()
    error: Optional[DennError] = None
    snapshot_id: Optional[str] = None
    diff: Optional[SnapshotDiff] = None
    data: Mapping[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        data: Dict[str, Any] = {
            "ok": self.ok,
            "action": self.action.to_dict(),
            "effects": list(self.effects),
            "error": self.error.to_dict() if self.error else None,
            "snapshot_id": self.snapshot_id,
            "diff": self.diff.to_dict() if self.diff else None,
        }
        if self.data:
            data["data"] = dict(self.data)
        return data