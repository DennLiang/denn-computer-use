"""Backends for denn-computer-use."""
from __future__ import annotations

import os
from typing import Optional

from ..errors import DennError, ErrorCode
from .base import Backend
from .fake import FakeBackend


def default_backend_name() -> str:
    """Real desktop backend on Windows; in-memory demo elsewhere."""
    return "uia" if os.name == "nt" else "fake"


def create_backend(name: Optional[str] = None) -> Backend:
    key = str(name or os.environ.get("DENN_BACKEND") or default_backend_name()).strip().lower()
    if key in ("fake", "demo"):
        return FakeBackend()
    if key in ("uia", "uia2", "windows"):
        if os.name != "nt":
            raise DennError(ErrorCode.BACKEND_UNAVAILABLE, "the uia backend requires Windows")
        from .uia import UiaBackend
        return UiaBackend()
    raise DennError(
        ErrorCode.BACKEND_UNAVAILABLE,
        "unknown backend %r (available: fake, uia)" % key,
    )


__all__ = ["Backend", "FakeBackend", "create_backend", "default_backend_name"]