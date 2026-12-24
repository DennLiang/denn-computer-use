"""Backends: ``base.Backend`` is the contract, ``fake.FakeBackend`` is the in-memory demo."""
from .base import Backend
from .fake import FakeBackend

__all__ = ["Backend", "FakeBackend"]