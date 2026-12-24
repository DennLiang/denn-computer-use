"""Stable error codes for denn-computer-use.

Callers branch on ``DennError.code``; the message text is for humans only.
"""
from __future__ import annotations

from enum import Enum
from typing import Any, Dict, Mapping, Optional


class ErrorCode(str, Enum):
    INVALID_ARGS = "INVALID_ARGS"
    NOT_FOUND = "NOT_FOUND"
    STALE_REF = "STALE_REF"
    REF_OUT_OF_SNAPSHOT = "REF_OUT_OF_SNAPSHOT"
    AMBIGUOUS_TARGET = "AMBIGUOUS_TARGET"
    NOT_SUPPORTED = "NOT_SUPPORTED"
    DISABLED = "DISABLED"
    PAUSED_BY_USER = "PAUSED_BY_USER"
    CONTROL_DENIED = "CONTROL_DENIED"
    USER_CONTROL = "USER_CONTROL"
    CONTROL_UNAVAILABLE = "CONTROL_UNAVAILABLE"
    BLOCKED_BY_POLICY = "BLOCKED_BY_POLICY"
    NEEDS_CONFIRM = "NEEDS_CONFIRM"
    TIMEOUT = "TIMEOUT"
    BUDGET_EXCEEDED = "BUDGET_EXCEEDED"
    BACKEND_UNAVAILABLE = "BACKEND_UNAVAILABLE"
    INTERNAL = "INTERNAL"


class DennError(Exception):
    """One error type across CLI, MCP and the Python API."""

    def __init__(
        self,
        code: ErrorCode,
        message: str,
        *,
        details: Optional[Mapping[str, Any]] = None,
        retry_safe: bool = False,
    ) -> None:
        super().__init__("%s: %s" % (code.value, message))
        self.code = code
        self.message = message
        self.details: Dict[str, Any] = dict(details or {})
        self.retry_safe = retry_safe

    def to_dict(self) -> Dict[str, Any]:
        return {
            "code": self.code.value,
            "message": self.message,
            "details": self.details,
            "retry_safe": self.retry_safe,
        }