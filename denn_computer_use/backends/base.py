"""Backend contract: a source of observations and a sink for actions."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Callable, List, Optional, Sequence, Tuple

from ..models import Action, Node, Snapshot, Surface, WindowInfo


class Backend(ABC):
    """One OS / surface family (UIA, CDP, win32, ...).

    A backend is stateless between calls: it returns fresh node lists and
    loses its element handles when the call ends. Session owns snapshot ids,
    ref history, diffing and the HUD.
    """

    name: str = "base"
    surfaces: Tuple[Surface, ...] = ()

    @abstractmethod
    def list_windows(self) -> List[WindowInfo]:
        """Top-level windows this backend can observe."""

    @abstractmethod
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
        """Return a Snapshot with an EMPTY snapshot_id; Session stamps it."""

    @abstractmethod
    def act(self, action: Action, target: Optional[Node], snapshot: Snapshot, *,
            guard: Optional[Callable[[str], None]] = None) -> Sequence[str]:
        """Execute one action; return effect lines or raise DennError.

        Backends must re-resolve the target against live state before
        touching anything and raise STALE_REF when the snapshot no longer
        matches (target guard / layout guard).

        ``guard`` is optional: call it (with a short reason) right before any
        real mouse/keyboard takeover that the session cannot foresee up front
        (e.g. set_value falling back to keyboard typing).  It raises
        DennError when the human refused / control stays with the user.
        """