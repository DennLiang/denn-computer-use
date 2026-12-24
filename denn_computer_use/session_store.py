"""Lightweight on-disk session records so a new MCP connection can resume.

Each record is one JSON file under ``$DENN_STATE_DIR`` (default
``~/.denn-computer-use/sessions``), named ``<session_id>.json`` and kept to
the newest ``MAX_RECORDS`` files. Writes are best-effort: a broken disk must
never break an action.
"""
from __future__ import annotations

import json
import os
import re
import time
from typing import Any, Dict, Optional

MAX_RECORDS = 20
_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,40}$")


def state_dir() -> str:
    override = os.environ.get("DENN_STATE_DIR", "").strip()
    if override:
        return override
    return os.path.join(os.path.expanduser("~"), ".denn-computer-use", "sessions")


def _path(session_id: str) -> str:
    return os.path.join(state_dir(), "%s.json" % session_id)


def _valid_id(session_id: str) -> bool:
    return bool(_ID_RE.match(str(session_id or "")))


def save(record: Dict[str, Any]) -> None:
    """Atomically write one session record and prune old files."""
    session_id = str(record.get("session_id") or "")
    if not _valid_id(session_id):
        return
    try:
        directory = state_dir()
        os.makedirs(directory, exist_ok=True)
        path = _path(session_id)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(record, handle, ensure_ascii=False)
        os.replace(tmp, path)
        _prune(directory)
    except OSError:
        return


def load(session_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Load one record by id, or the most recently updated record."""
    directory = state_dir()
    if session_id:
        if not _valid_id(session_id):
            return None
        path = _path(session_id)
        return _read(path)
    try:
        names = [name for name in os.listdir(directory) if name.endswith(".json")]
    except OSError:
        return None
    best: Optional[Dict[str, Any]] = None
    for name in names:
        record = _read(os.path.join(directory, name))
        if not record:
            continue
        if best is None or float(record.get("updated_at") or 0) > float(best.get("updated_at") or 0):
            best = record
    return best


def list_ids() -> list:
    directory = state_dir()
    try:
        names = [name for name in os.listdir(directory) if name.endswith(".json")]
    except OSError:
        return []
    return sorted(name[:-5] for name in names)


def _read(path: str) -> Optional[Dict[str, Any]]:
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not data.get("session_id"):
        return None
    return data


def _prune(directory: str) -> None:
    try:
        names = [name for name in os.listdir(directory) if name.endswith(".json")]
    except OSError:
        return
    if len(names) <= MAX_RECORDS:
        return
    entries = []
    for name in names:
        try:
            entries.append((os.path.getmtime(os.path.join(directory, name)), name))
        except OSError:
            continue
    entries.sort()
    for _, name in entries[: max(0, len(entries) - MAX_RECORDS)]:
        try:
            os.remove(os.path.join(directory, name))
        except OSError:
            pass