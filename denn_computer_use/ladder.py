"""Fast-to-slow routing policy for computer use.

The tier order is fixed. This module only says where a window starts and
what the allowed fallbacks are; runtime switching lands with the concrete
backends (UIA / CDP / win32 / vision).

    1 programmatic   CLI / URL / deep link / shortcut   (no tree lookup, no model)
    2 semantic       UIA tree (native) or CDP DOM/AX (web) -- the SAME tier
    3 window_message posted window messages / targeted input when patterns are missing
    4 vision         screenshot + grounding/OCR -- slow, guarded
    5 refuse         cannot verify -> do not act
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Dict, Tuple

from .models import Surface, WindowInfo


class Tier(str, Enum):
    PROGRAMMATIC = "programmatic"
    SEMANTIC = "semantic"
    WINDOW_MESSAGE = "window_message"
    VISION = "vision"
    REFUSE = "refuse"


TIER_ORDER: Tuple[Tier, ...] = (
    Tier.PROGRAMMATIC,
    Tier.SEMANTIC,
    Tier.WINDOW_MESSAGE,
    Tier.VISION,
    Tier.REFUSE,
)

TIER_LABELS: Dict[Tier, str] = {
    Tier.PROGRAMMATIC: "程序化直操",
    Tier.SEMANTIC: "控件树语义",
    Tier.WINDOW_MESSAGE: "后台窗口消息",
    Tier.VISION: "截屏视觉兜底",
    Tier.REFUSE: "拒绝",
}

SURFACE_LABELS: Dict[Surface, str] = {
    Surface.FAKE: "演示 Fake",
    Surface.UIA: "控件树 UIA",
    Surface.CDP: "控件树 CDP",
    Surface.WIN32: "窗口消息 Win32",
    Surface.VISION: "截屏视觉",
}


def surface_mode_label(surface: Surface) -> str:
    """Label shown in the HUD for a backend surface."""
    return SURFACE_LABELS.get(surface, surface.value)


@dataclass(frozen=True)
class Route:
    window_id: str
    primary: Tier
    fallbacks: Tuple[Tier, ...]
    reason: str


def plan_route(info: WindowInfo) -> Route:
    """Pick the starting tier and fallback chain for one window."""
    extra = info.extra or {}
    kind = str(extra.get("kind", "")).lower()
    if info.surface == Surface.CDP:
        return Route(info.window_id, Tier.SEMANTIC, (Tier.VISION, Tier.REFUSE), "cdp dom/ax tree")
    if kind in ("browser", "electron", "web") and extra.get("cdp_attached"):
        return Route(info.window_id, Tier.SEMANTIC, (Tier.VISION, Tier.REFUSE), "cdp dom/ax tree")
    if info.surface in (Surface.UIA, Surface.WIN32):
        return Route(
            info.window_id,
            Tier.SEMANTIC,
            (Tier.WINDOW_MESSAGE, Tier.VISION, Tier.REFUSE),
            "uia control tree",
        )
    if info.surface == Surface.VISION:
        return Route(info.window_id, Tier.VISION, (Tier.REFUSE,), "no tree available")
    return Route(info.window_id, Tier.SEMANTIC, (Tier.VISION, Tier.REFUSE), "surface=%s" % info.surface.value)