"""Windows UI Automation backend (control-tree first, ctypes only).

Reads the UIA ControlView tree of one top-level window, projects it into a
compact list of Nodes with snapshot-scoped refs (``e12``), and performs
semantic actions (Invoke / Value / Toggle / SelectionItem / ExpandCollapse /
Scroll) on elements located again from live state -- with a target guard
(name) and a layout guard (rect) before touching anything.

Everything runs on a single dedicated COM STA thread: UIA elements do not
survive across apartments and must not be cached across calls.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as w
import queue
import threading
import time
from dataclasses import replace
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from ..errors import DennError, ErrorCode
from ..models import Action, ActionKind, Node, Snapshot, Surface, WindowInfo
from . import _win32
from .base import Backend

ole32 = ctypes.WinDLL("ole32", use_last_error=True)
oleaut = ctypes.WinDLL("oleaut32", use_last_error=True)
user32 = ctypes.WinDLL("user32", use_last_error=True)

HRESULT = ctypes.c_long
ULONG = ctypes.c_ulong
COINIT_APARTMENTTHREADED = 0x2
CLSCTX_INPROC_SERVER = 0x1
GENERIC_ALL = 0x10000000

VT_EMPTY = 0
VT_I4 = 3
VT_R8 = 5
VT_BSTR = 8
VT_DISPATCH = 9
VT_BOOL = 11
VT_UNKNOWN = 13
VT_ARRAY = 0x2000

# UIA property ids (uiautomationclient.h)
PROP_RECT = 30001
PROP_PROCESS_ID = 30002
PROP_CONTROL_TYPE = 30003
PROP_NAME = 30005
PROP_IS_KEYBOARD_FOCUSABLE = 30009
PROP_IS_ENABLED = 30010
PROP_AUTOMATION_ID = 30011
PROP_CLASS_NAME = 30012
PROP_IS_PASSWORD = 30019
PROP_IS_OFFSCREEN = 30022

# UIA pattern ids
PATTERN_INVOKE = 10000
PATTERN_VALUE = 10002
PATTERN_SCROLL = 10004
PATTERN_EXPAND_COLLAPSE = 10005
PATTERN_SELECTION_ITEM = 10010
PATTERN_TEXT = 10014
PATTERN_TOGGLE = 10015
PATTERN_SCROLL_ITEM = 10017

PATTERN_PROBES = (
    (PATTERN_INVOKE, "invoke"),
    (PATTERN_SELECTION_ITEM, "selectionitem"),
    (PATTERN_TOGGLE, "toggle"),
    (PATTERN_EXPAND_COLLAPSE, "expandcollapse"),
    (PATTERN_VALUE, "value"),
    (PATTERN_SCROLL, "scroll"),
    (PATTERN_SCROLL_ITEM, "scrollitem"),
    (PATTERN_TEXT, "text"),
)

ROLE_BY_CONTROL_TYPE = {
    50000: "button", 50001: "calendar", 50002: "checkbox", 50003: "combobox",
    50004: "edit", 50005: "hyperlink", 50006: "image", 50007: "listitem",
    50008: "list", 50009: "menu", 50010: "menubar", 50011: "menuitem",
    50012: "progressbar", 50013: "radiobutton", 50014: "scrollbar",
    50015: "slider", 50016: "spinner", 50017: "statusbar", 50018: "tab",
    50019: "tabitem", 50020: "text", 50021: "toolbar", 50022: "tooltip",
    50023: "tree", 50024: "treeitem", 50025: "custom", 50026: "group",
    50027: "thumb", 50028: "datagrid", 50029: "dataitem", 50030: "document",
    50031: "splitbutton", 50032: "window", 50033: "pane", 50034: "header",
    50035: "headeritem", 50036: "table", 50037: "titlebar", 50038: "separator",
    50039: "semanticzoom", 50040: "appbar",
}

# Content-bearing roles worth keeping even without a name (pure containers excluded)
KEEP_ROLES = {
    "button", "checkbox", "combobox", "edit", "hyperlink", "listitem",
    "menuitem", "radiobutton", "tabitem", "slider", "spinner", "treeitem",
    "dataitem", "document", "progressbar", "statusbar", "splitbutton",
}

# Roles whose value is read (avoids calling get_Value on every control)
VALUE_ROLES = {"edit", "document", "combobox", "spinner", "statusbar"}

# Single-child containers with no name and no actions are collapsed during projection
CONTAINER_ROLES = {"pane", "group", "custom"}

VALUE_LIMIT = 160
LAYOUT_TOLERANCE = 24


class GUID(ctypes.Structure):
    _fields_ = [("Data1", w.DWORD), ("Data2", w.WORD), ("Data3", w.WORD),
                ("Data4", ctypes.c_ubyte * 8)]


def _guid(d1: int, d2: int, d3: int, data4: Tuple[int, ...]) -> GUID:
    return GUID(d1, d2, d3, (ctypes.c_ubyte * 8)(*data4))


CLSID_CUIAutomation = _guid(0xFF48DBA4, 0x60EF, 0x4201,
                            (0xAA, 0x87, 0x54, 0x10, 0x3E, 0xEF, 0x59, 0x4E))
IID_IUIAutomation = _guid(0x30CBE57D, 0xD9D0, 0x452A,
                          (0xAB, 0x13, 0x7A, 0xC5, 0xAC, 0x48, 0x25, 0xEE))


class VARIANT(ctypes.Structure):
    """x64 VARIANT: 4 ushort header + 16-byte union."""
    _fields_ = [("vt", ctypes.c_ushort), ("r1", ctypes.c_ushort),
                ("r2", ctypes.c_ushort), ("r3", ctypes.c_ushort),
                ("value", ctypes.c_byte * 16)]


oleaut.SysFreeString.argtypes = [ctypes.c_void_p]
oleaut.VariantClear.argtypes = [ctypes.POINTER(VARIANT)]
oleaut.SafeArrayGetLBound.argtypes = [ctypes.c_void_p, ctypes.c_uint,
                                      ctypes.POINTER(ctypes.c_long)]
oleaut.SafeArrayGetUBound.argtypes = [ctypes.c_void_p, ctypes.c_uint,
                                      ctypes.POINTER(ctypes.c_long)]
oleaut.SafeArrayGetElement.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_long),
                                       ctypes.c_void_p]
ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, w.DWORD]
ole32.CoCreateInstance.argtypes = [ctypes.POINTER(GUID), ctypes.c_void_p, w.DWORD,
                                   ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)]
ole32.CoCreateInstance.restype = HRESULT


# ---------------------------------------------------------------- COM plumbing

def _method(ptr: Any, index: int, restype: Any, *argtypes: Any):
    table = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    proto = ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)
    return proto(table[index])


def _release(ptr: Any) -> None:
    if not ptr:
        return
    try:
        _method(ptr, 2, ULONG)(ptr)
    except Exception:  # noqa: BLE001
        pass


def _add_ref(ptr: Any) -> None:
    if ptr:
        _method(ptr, 1, ULONG)(ptr)


def _variant_ptr(var: VARIANT) -> int:
    return int(ctypes.c_void_p.from_buffer(var, 8).value or 0)


def _variant_short(var: VARIANT) -> int:
    return int(ctypes.c_short.from_buffer(var, 8).value)


def _variant_int(var: VARIANT) -> int:
    return int(ctypes.c_long.from_buffer(var, 8).value)


def _variant_double(var: VARIANT) -> float:
    return float(ctypes.c_double.from_buffer(var, 8).value)


def _safe_doubles(ptr: int) -> List[float]:
    if not ptr:
        return []
    low, high = ctypes.c_long(), ctypes.c_long()
    if oleaut.SafeArrayGetLBound(ptr, 1, ctypes.byref(low)) != 0:
        return []
    if oleaut.SafeArrayGetUBound(ptr, 1, ctypes.byref(high)) != 0:
        return []
    out: List[float] = []
    for index in range(low.value, high.value + 1):
        value = ctypes.c_double()
        if oleaut.SafeArrayGetElement(ptr, ctypes.byref(ctypes.c_long(index)),
                                      ctypes.byref(value)) == 0:
            out.append(value.value)
    return out


def _variant_value(var: VARIANT) -> Any:
    if var.vt == VT_BSTR:
        ptr = _variant_ptr(var)
        if not ptr:
            return ""
        text = ctypes.wstring_at(ptr)
        oleaut.VariantClear(ctypes.byref(var))
        return text
    if var.vt == VT_I4:
        return _variant_int(var)
    if var.vt == VT_R8:
        return _variant_double(var)
    if var.vt == VT_BOOL:
        return _variant_short(var) != 0
    if var.vt == (VT_ARRAY | VT_R8):
        values = _safe_doubles(_variant_ptr(var))
        oleaut.VariantClear(ctypes.byref(var))
        return values
    if var.vt in (VT_UNKNOWN, VT_DISPATCH):
        return _variant_ptr(var)
    return None


def _prop(el: Any, pid: int, cached: bool = False) -> Any:
    var = VARIANT()
    # 10 = GetCurrentPropertyValue, 12 = GetCachedPropertyValue
    fn = _method(el, 12 if cached else 10, HRESULT, ctypes.c_int, ctypes.POINTER(VARIANT))
    hr = fn(el, int(pid), ctypes.byref(var))
    if hr != 0:
        return None
    return _variant_value(var)


def _pattern(el: Any, pid: int, cached: bool = False) -> Optional[int]:
    out = ctypes.c_void_p()
    # 16 = GetCurrentPattern, 17 = GetCachedPattern
    fn = _method(el, 17 if cached else 16, HRESULT, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p))
    hr = fn(el, int(pid), ctypes.byref(out))
    if hr != 0 or not out.value:
        return None
    return int(out.value)


# IUIAutomationCacheRequest: 20 = CreateCacheRequest, 3 = AddProperty, 4 = AddPattern.
# One BuildCache walk lets the cached properties/patterns be read locally
# (microseconds) instead of one cross-process COM call per property.
_CACHE_PROPERTIES = (
    PROP_CONTROL_TYPE, PROP_NAME, PROP_AUTOMATION_ID, PROP_CLASS_NAME,
    PROP_IS_ENABLED, PROP_IS_OFFSCREEN, PROP_IS_KEYBOARD_FOCUSABLE,
    PROP_IS_PASSWORD, PROP_RECT,
)


def _cache_request(uia: Any) -> int:
    out = ctypes.c_void_p()
    fn = _method(uia, 20, HRESULT, ctypes.POINTER(ctypes.c_void_p))
    if fn(uia, ctypes.byref(out)) != 0 or not out.value:
        return 0
    req = int(out.value)
    add_property = _method(req, 3, HRESULT, ctypes.c_int)
    add_pattern = _method(req, 4, HRESULT, ctypes.c_int)
    ok = True
    for pid in _CACHE_PROPERTIES:
        if add_property(req, int(pid)) != 0:
            ok = False
    for pid, _name in PATTERN_PROBES:
        if add_pattern(req, int(pid)) != 0:
            ok = False
    if not ok:
        _release(req)
        return 0
    return req


def _children(walker: Any, el: Any) -> List[int]:
    out: List[int] = []
    first = ctypes.c_void_p()
    fn = _method(walker, 4, HRESULT, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p))
    if fn(walker, el, ctypes.byref(first)) != 0 or not first.value:
        return out
    current = first
    while current.value:
        out.append(int(current.value))
        nxt = ctypes.c_void_p()
        fn_next = _method(walker, 6, HRESULT, ctypes.c_void_p,
                          ctypes.POINTER(ctypes.c_void_p))
        if fn_next(walker, current, ctypes.byref(nxt)) != 0 or not nxt.value:
            break
        current = nxt
    return out


def _children_cached(walker: Any, el: Any, cache: int) -> List[int]:
    """Children whose properties/patterns are filled into ``cache`` in one go."""
    out: List[int] = []
    first = ctypes.c_void_p()
    # 10 = GetFirstChildElementBuildCache, 12 = GetNextSiblingElementBuildCache
    fn = _method(walker, 10, HRESULT, ctypes.c_void_p, ctypes.c_void_p,
                 ctypes.POINTER(ctypes.c_void_p))
    if fn(walker, el, ctypes.c_void_p(int(cache)), ctypes.byref(first)) != 0 or not first.value:
        return out
    current = first
    fn_next = _method(walker, 12, HRESULT, ctypes.c_void_p, ctypes.c_void_p,
                      ctypes.POINTER(ctypes.c_void_p))
    while current.value:
        out.append(int(current.value))
        nxt = ctypes.c_void_p()
        if fn_next(walker, current, ctypes.c_void_p(int(cache)), ctypes.byref(nxt)) != 0 or not nxt.value:
            break
        current = nxt
    return out


def _root_cached(uia: Any, hwnd: int, cache: int) -> int:
    out = ctypes.c_void_p()
    # 10 = ElementFromHandleBuildCache
    fn = _method(uia, 10, HRESULT, ctypes.c_void_p, ctypes.c_void_p,
                 ctypes.POINTER(ctypes.c_void_p))
    hr = fn(uia, ctypes.c_void_p(int(hwnd)), ctypes.c_void_p(int(cache)), ctypes.byref(out))
    if hr != 0 or not out.value:
        raise DennError(ErrorCode.NOT_FOUND,
                        "UIA ElementFromHandleBuildCache failed (hr=%#x)" % (hr & 0xFFFFFFFF))
    return int(out.value)


def _walker(uia: Any) -> Tuple[int, str]:
    """ControlView first (what the user actually sees), RawView as fallback."""
    out = ctypes.c_void_p()
    fn = _method(uia, 14, HRESULT, ctypes.POINTER(ctypes.c_void_p))
    if fn(uia, ctypes.byref(out)) == 0 and out.value:
        return int(out.value), "control"
    out = ctypes.c_void_p()
    fn = _method(uia, 16, HRESULT, ctypes.POINTER(ctypes.c_void_p))
    if fn(uia, ctypes.byref(out)) == 0 and out.value:
        return int(out.value), "raw"
    raise DennError(ErrorCode.BACKEND_UNAVAILABLE, "cannot obtain UIA TreeWalker")


def _root(uia: Any, hwnd: int) -> int:
    out = ctypes.c_void_p()
    fn = _method(uia, 6, HRESULT, w.HWND, ctypes.POINTER(ctypes.c_void_p))
    hr = fn(uia, w.HWND(int(hwnd)), ctypes.byref(out))
    if hr != 0 or not out.value:
        raise DennError(ErrorCode.NOT_FOUND,
                        "UIA ElementFromHandle failed (hr=%#x)" % (hr & 0xFFFFFFFF))
    return int(out.value)


def _locate(uia: Any, root: int, path: Sequence[int]) -> Optional[int]:
    """Resolve a child-index path from ``root``; caller owns the returned ref."""
    if not path:
        _add_ref(root)
        return root
    owner = False
    current = root
    try:
        walker, _view = _walker(uia)
        try:
            for index in path:
                kids = _children(walker, current)
                if index < 0 or index >= len(kids):
                    for kid in kids:
                        _release(kid)
                    return None
                target = kids[index]
                for kid in kids:
                    if kid != target:
                        _release(kid)
                if owner:
                    _release(current)
                current = target
                owner = True
        finally:
            _release(walker)
        value, owner = current, False
        return value
    finally:
        if owner:
            _release(current)


# ---------------------------------------------------------------- pattern calls

def _invoke(ptr: int) -> int:
    return int(_method(ptr, 3, HRESULT)(ptr))


def _toggle(ptr: int) -> int:
    return int(_method(ptr, 3, HRESULT)(ptr))


def _toggle_state(ptr: int) -> int:
    out = ctypes.c_int(-1)
    hr = _method(ptr, 4, HRESULT, ctypes.POINTER(ctypes.c_int))(ptr, ctypes.byref(out))
    return int(out.value) if hr == 0 else -1


def _select(ptr: int) -> int:
    return int(_method(ptr, 3, HRESULT)(ptr))


def _is_selected(ptr: int) -> bool:
    out = ctypes.c_short(0)
    hr = _method(ptr, 6, HRESULT, ctypes.POINTER(ctypes.c_short))(ptr, ctypes.byref(out))
    return hr == 0 and out.value != 0


def _expand(ptr: int) -> int:
    return int(_method(ptr, 3, HRESULT)(ptr))


def _collapse(ptr: int) -> int:
    return int(_method(ptr, 4, HRESULT)(ptr))


def _expand_state(ptr: int) -> int:
    out = ctypes.c_int(-1)
    hr = _method(ptr, 5, HRESULT, ctypes.POINTER(ctypes.c_int))(ptr, ctypes.byref(out))
    return int(out.value) if hr == 0 else -1


def _value_get(ptr: int) -> Optional[str]:
    buf = ctypes.c_void_p()
    hr = _method(ptr, 4, HRESULT, ctypes.POINTER(ctypes.c_void_p))(ptr, ctypes.byref(buf))
    if hr != 0 or not buf.value:
        return None
    try:
        return ctypes.wstring_at(buf.value)
    finally:
        oleaut.SysFreeString(buf)


def _value_readonly(ptr: int) -> Optional[bool]:
    out = ctypes.c_short(0)
    hr = _method(ptr, 5, HRESULT, ctypes.POINTER(ctypes.c_short))(ptr, ctypes.byref(out))
    return (out.value != 0) if hr == 0 else None


def _value_set(ptr: int, text: str) -> int:
    return int(_method(ptr, 3, HRESULT, ctypes.c_wchar_p)(ptr, ctypes.c_wchar_p(text)))


def _scroll(ptr: int, horizontal: int, vertical: int) -> int:
    return int(_method(ptr, 3, HRESULT, ctypes.c_int, ctypes.c_int)(ptr, horizontal, vertical))


def _scroll_into_view(ptr: int) -> int:
    return int(_method(ptr, 3, HRESULT)(ptr))


def _element_focus(el: int) -> int:
    return int(_method(el, 3, HRESULT)(el))


# ---------------------------------------------------------------- inspection

def _int_control_type(el: int) -> int:
    value = _prop(el, PROP_CONTROL_TYPE)
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _rect_of(el: int) -> Optional[Tuple[int, int, int, int]]:
    rect = _prop(el, PROP_RECT)
    if isinstance(rect, list) and len(rect) == 4:
        left, top, width, height = [int(round(v)) for v in rect]
        if width > 0 and height > 0:
            return (left, top, width, height)
    return None


def _dedupe(items: List[str]) -> Tuple[str, ...]:
    out: List[str] = []
    for item in items:
        if item and item not in out:
            out.append(item)
    return tuple(out)


def _inspect(el: int, path: Tuple[int, ...], depth: int, cached: bool = False) -> Dict[str, Any]:
    """Read one element into a plain row; releases every COM pointer it takes."""
    control_type = _int_control_type(el) if not cached else _prop(el, PROP_CONTROL_TYPE, True)
    role = ROLE_BY_CONTROL_TYPE.get(int(control_type or 0), "custom")
    name = str(_prop(el, PROP_NAME, cached) or "")
    automation_id = str(_prop(el, PROP_AUTOMATION_ID, cached) or "")
    class_name = str(_prop(el, PROP_CLASS_NAME, cached) or "")
    enabled = _prop(el, PROP_IS_ENABLED, cached)
    offscreen = _prop(el, PROP_IS_OFFSCREEN, cached)
    focusable = _prop(el, PROP_IS_KEYBOARD_FOCUSABLE, cached)
    password = bool(_prop(el, PROP_IS_PASSWORD, cached))
    raw_rect = _prop(el, PROP_RECT, cached)
    bounds: Optional[Tuple[int, int, int, int]] = None
    if isinstance(raw_rect, list) and len(raw_rect) == 4:
        left, top, width, height = [int(round(v)) for v in raw_rect]
        if width > 0 and height > 0:
            bounds = (left, top, width, height)

    states: List[str] = []
    actions: List[str] = []
    patterns: List[str] = []
    value: Optional[str] = None

    if enabled is False:
        states.append("disabled")
    else:
        states.append("enabled")
    if offscreen:
        states.append("offscreen")
    if password:
        states.append("password")

    for pid, pname in PATTERN_PROBES:
        ptr = _pattern(el, pid, cached)
        if not ptr:
            continue
        patterns.append(pname)
        try:
            if pid == PATTERN_INVOKE:
                actions.append("click")
            elif pid == PATTERN_SELECTION_ITEM:
                actions.extend(["click", "select"])
                if _is_selected(ptr):
                    states.append("selected")
            elif pid == PATTERN_TOGGLE:
                actions.extend(["click", "toggle"])
                state = _toggle_state(ptr)
                if state == 1:
                    states.append("checked")
                elif state == 2:
                    states.append("mixed")
                elif state == 0:
                    states.append("unchecked")
            elif pid == PATTERN_EXPAND_COLLAPSE:
                state = _expand_state(ptr)
                if state == 1:
                    actions.append("collapse")
                    states.append("expanded")
                elif state in (0, 2):
                    actions.append("expand")
                    states.append("collapsed")
                if state in (0, 1, 2):
                    actions.append("click")
            elif pid == PATTERN_VALUE:
                readonly = _value_readonly(ptr)
                if role in VALUE_ROLES and not password:
                    raw = _value_get(ptr)
                    if raw is not None:
                        value = raw if len(raw) <= VALUE_LIMIT else raw[:VALUE_LIMIT] + "…"
                if readonly is False:
                    actions.append("set_value")
            elif pid == PATTERN_SCROLL:
                actions.append("scroll")
            elif pid == PATTERN_SCROLL_ITEM:
                actions.append("scroll")
        finally:
            _release(ptr)

    if focusable:
        actions.append("focus")

    return {
        "path": path,
        "depth": depth,
        "role": role,
        "name": name,
        "value": value,
        "automation_id": automation_id or None,
        "class_name": class_name,
        "states": _dedupe(states),
        "actions": _dedupe(actions),
        "patterns": _dedupe(patterns),
        "bounds": bounds,
        "focusable": bool(focusable),
    }


def _walk_raw(walker: int, root: int, max_depth: int, raw_cap: int,
              cache: int = 0) -> Tuple[List[Dict[str, Any]], bool]:
    rows: List[Dict[str, Any]] = []
    truncated = False
    cached = bool(cache)

    def kids_of(el: int) -> List[int]:
        return _children_cached(walker, el, cache) if cached else _children(walker, el)

    def visit(el: int, path: Tuple[int, ...], depth: int) -> None:
        nonlocal truncated
        if len(rows) >= raw_cap:
            truncated = True
            return
        rows.append(_inspect(el, path, depth, cached=cached))
        if depth >= max_depth:
            kids_probe = kids_of(el)
            if kids_probe:
                truncated = True
                for kid in kids_probe:
                    _release(kid)
            return
        kids = kids_of(el)
        for index, child in enumerate(kids):
            try:
                visit(child, path + (index,), depth + 1)
            finally:
                _release(child)
            if len(rows) >= raw_cap:
                truncated = True
                break

    visit(root, (), 0)
    return rows, truncated


def _project(rows: List[Dict[str, Any]], *, interactive_only: bool,
             skeleton: bool, max_nodes: int) -> Tuple[List[Dict[str, Any]], bool]:
    """Prune + compact the raw DFS rows into the nodes we show to the model."""
    by_path = {row["path"]: row for row in rows}
    children: Dict[Tuple[int, ...], List[Tuple[int, ...]]] = {}
    for row in rows[1:]:
        children.setdefault(row["path"][:-1], []).append(row["path"])

    keep: Dict[Tuple[int, ...], bool] = {}
    for row in reversed(rows):
        path = row["path"]
        meaningful = (
            row["depth"] == 0
            or bool(row["name"].strip())
            or bool(row["automation_id"])
            or bool(row["actions"])
            or row["role"] in KEEP_ROLES
        )
        ok = meaningful
        if skeleton:
            ok = ok and (row["depth"] <= 2 or bool(row["actions"]))
        if interactive_only:
            ok = ok and (bool(row["actions"]) or row["depth"] == 0)
        has_kept_child = any(keep.get(kid) for kid in children.get(path, ()))
        keep[path] = bool(ok or has_kept_child)

    def shown_children(path: Tuple[int, ...]) -> List[Tuple[int, ...]]:
        result: List[Tuple[int, ...]] = []
        for kid in children.get(path, ()):
            if not keep.get(kid):
                continue
            row = by_path[kid]
            # fold anonymous unary containers (pane > pane > button -> button)
            while (
                row["path"]
                and not row["name"].strip()
                and not row["automation_id"]
                and not row["actions"]
                and row["role"] in CONTAINER_ROLES
            ):
                kept_next = [c for c in children.get(row["path"], ()) if keep.get(c)]
                if len(kept_next) != 1:
                    break
                kid = kept_next[0]
                row = by_path[kid]
            result.append(kid)
        return result

    projected: List[Dict[str, Any]] = []
    truncated = False

    def emit(row: Dict[str, Any], level: int) -> None:
        nonlocal truncated
        if len(projected) >= max_nodes:
            truncated = True
            return
        copy = dict(row)
        copy["out_depth"] = level
        projected.append(copy)
        for kid in shown_children(row["path"]):
            emit(by_path[kid], level + 1)

    emit(by_path[()], 0)
    # Win32 UIA sometimes derives an Edit's Name from the preceding Static
    # (here: the status label), which changes on every update and pollutes
    # diffs. Drop such borrowed names; role + value already identify the edit.
    text_names = {row["name"] for row in projected if row["role"] == "text" and row["name"]}
    for row in projected:
        if row["role"] == "edit" and row["name"] in text_names:
            row["name"] = ""
    return projected, truncated


def _snapshot_node_rows(hwnd: int, interactive_only: bool, skeleton: bool,
                        max_nodes: int, max_depth: int, raw_cap: int
                        ) -> Tuple[List[Dict[str, Any]], bool, str, int]:
    uia = worker().uia()
    walker, view = _walker(uia)
    cache = 0
    try:
        cache = _cache_request(uia)
        if cache:
            try:
                root = _root_cached(uia, hwnd, cache)
            except DennError:
                _release(cache)
                cache = 0
                root = _root(uia, hwnd)
        else:
            root = _root(uia, hwnd)
        try:
            rows, walk_truncated = _walk_raw(walker, root, max_depth, raw_cap, cache=cache)
        finally:
            _release(root)
    finally:
        if cache:
            _release(cache)
        _release(walker)
    projected, node_truncated = _project(
        rows, interactive_only=interactive_only, skeleton=skeleton, max_nodes=max_nodes)
    return projected, bool(walk_truncated or node_truncated), view, len(rows)


# ---------------------------------------------------------------- acting

def _guard_target(el: int, target: Node) -> None:
    live_name = str(_prop(el, PROP_NAME) or "")
    if target.name and live_name and live_name != target.name:
        raise DennError(
            ErrorCode.STALE_REF,
            "element name changed since snapshot: %r -> %r; take a new snapshot"
            % (target.name, live_name),
        )
    if target.bounds is not None:
        live = _rect_of(el)
        if live is not None:
            dx = abs((live[0] + live[2] // 2) - (target.bounds[0] + target.bounds[2] // 2))
            dy = abs((live[1] + live[3] // 2) - (target.bounds[1] + target.bounds[3] // 2))
            if dx > LAYOUT_TOLERANCE or dy > LAYOUT_TOLERANCE:
                raise DennError(
                    ErrorCode.STALE_REF,
                    "element moved since snapshot (center shifted %d,%d px); take a new snapshot"
                    % (dx, dy),
                )


def _type_via_keyboard(hwnd: int, el: int, text: str, *, replace_all: bool,
                       guard: Optional[Callable[[str], None]] = None) -> Tuple[str, ...]:
    # Real keyboard input (foreground + SendInput): ask the human first when a
    # guard is installed (Session wires its consent gate here, so set_value's
    # keyboard fallback cannot silently take over the keyboard).
    if guard is not None:
        guard("keyboard fallback" if replace_all else "keyboard typing")
    if not _win32.force_foreground(hwnd):
        raise DennError(
            ErrorCode.NOT_SUPPORTED,
            "cannot bring the window to the foreground for keyboard input",
        )
    if _element_focus(el) != 0:
        raise DennError(ErrorCode.NOT_SUPPORTED, "element does not accept keyboard focus")
    time.sleep(0.05)
    if replace_all:
        _win32.send_keys(["ctrl", "a"])
        time.sleep(0.03)
    _win32.send_text(text)
    return ("typed %d chars via SendInput%s" % (len(text), " (replaced all)" if replace_all else ""),)


def _click_in_pattern_order(el: int, role: str) -> Optional[str]:
    if role in ("checkbox", "radiobutton"):
        order = (
            (PATTERN_TOGGLE, "toggle", _toggle),
            (PATTERN_INVOKE, "invoke", _invoke),
            (PATTERN_SELECTION_ITEM, "selectionitem", _select),
            (PATTERN_EXPAND_COLLAPSE, "expand", _expand),
        )
    else:
        order = (
            (PATTERN_INVOKE, "invoke", _invoke),
            (PATTERN_SELECTION_ITEM, "selectionitem", _select),
            (PATTERN_TOGGLE, "toggle", _toggle),
            (PATTERN_EXPAND_COLLAPSE, "expand", _expand),
        )
    for pid, label, call in order:
        ptr = _pattern(el, pid)
        if not ptr:
            continue
        try:
            if call(ptr) == 0:
                return label
        finally:
            _release(ptr)
    return None


def _perform(uia: int, hwnd: int, el: int, action: Action, target: Node,
             guard: Optional[Callable[[str], None]] = None) -> Tuple[str, ...]:
    kind = action.kind
    role = target.role
    if "disabled" in target.states and kind not in (ActionKind.FOCUS,):
        raise DennError(ErrorCode.DISABLED, "%s %r is disabled" % (role, target.name))

    if kind == ActionKind.CLICK:
        via = _click_in_pattern_order(el, role)
        if via:
            return ("clicked via %s" % via,)
        if role in ("edit", "document", "combobox"):
            if _element_focus(el) == 0:
                return ("focused via SetFocus",)
        rect = _rect_of(el) or target.bounds
        if rect and rect[2] > 0 and rect[3] > 0:
            cx = rect[0] + rect[2] // 2
            cy = rect[1] + rect[3] // 2
            point = _win32.post_click(hwnd, cx, cy)
            if point is not None:
                return ("posted WM_LBUTTONDOWN/UP at %d,%d" % (cx, cy),)
        raise DennError(
            ErrorCode.NOT_SUPPORTED,
            "%s %r has no invoke pattern and no clickable rectangle" % (role, target.name),
        )

    if kind == ActionKind.SET_VALUE:
        if action.text is None:
            raise DennError(ErrorCode.INVALID_ARGS, "set_value requires text")
        text = str(action.text)
        ptr = _pattern(el, PATTERN_VALUE)
        if ptr:
            try:
                if _value_readonly(ptr) is True:
                    raise DennError(ErrorCode.DISABLED, "%s %r is read-only" % (role, target.name))
                if _value_set(ptr, text) == 0:
                    return ("value set via ValuePattern",)
            finally:
                _release(ptr)
        return _type_via_keyboard(hwnd, el, text, replace_all=True, guard=guard)

    if kind == ActionKind.TYPE:
        if action.text is None:
            raise DennError(ErrorCode.INVALID_ARGS, "type requires text")
        return _type_via_keyboard(hwnd, el, str(action.text), replace_all=False, guard=guard)

    if kind == ActionKind.FOCUS:
        if _element_focus(el) != 0:
            raise DennError(ErrorCode.NOT_SUPPORTED, "%s %r cannot take focus" % (role, target.name))
        return ("focused",)

    if kind == ActionKind.TOGGLE:
        ptr = _pattern(el, PATTERN_TOGGLE)
        if not ptr:
            raise DennError(ErrorCode.NOT_SUPPORTED, "%s %r has no toggle pattern" % (role, target.name))
        try:
            if _toggle(ptr) != 0:
                raise DennError(ErrorCode.INTERNAL, "toggle pattern returned an error")
        finally:
            _release(ptr)
        return ("toggled",)

    if kind in (ActionKind.CHECK, ActionKind.UNCHECK):
        want = kind == ActionKind.CHECK
        if role == "radiobutton" and want:
            ptr = _pattern(el, PATTERN_SELECTION_ITEM)
            if ptr:
                try:
                    if _select(ptr) == 0:
                        return ("selected radio button",)
                finally:
                    _release(ptr)
        ptr = _pattern(el, PATTERN_TOGGLE)
        if not ptr:
            raise DennError(ErrorCode.NOT_SUPPORTED, "%s %r has no toggle pattern" % (role, target.name))
        try:
            state = _toggle_state(ptr)
            if (state == 1) == want:
                return ("already %s" % ("checked" if want else "unchecked"),)
            if _toggle(ptr) != 0:
                raise DennError(ErrorCode.INTERNAL, "toggle pattern returned an error")
        finally:
            _release(ptr)
        return ("checked" if want else "unchecked",)

    if kind == ActionKind.SELECT:
        ptr = _pattern(el, PATTERN_SELECTION_ITEM)
        if not ptr:
            raise DennError(ErrorCode.NOT_SUPPORTED, "%s %r is not selectable" % (role, target.name))
        try:
            if _select(ptr) != 0:
                raise DennError(ErrorCode.INTERNAL, "selection item pattern returned an error")
        finally:
            _release(ptr)
        return ("selected",)

    if kind in (ActionKind.EXPAND, ActionKind.COLLAPSE):
        want_expand = kind == ActionKind.EXPAND
        ptr = _pattern(el, PATTERN_EXPAND_COLLAPSE)
        if not ptr:
            raise DennError(ErrorCode.NOT_SUPPORTED, "%s %r cannot expand/collapse" % (role, target.name))
        try:
            state = _expand_state(ptr)
            if want_expand and state == 1:
                return ("already expanded",)
            if not want_expand and state == 0:
                return ("already collapsed",)
            hr = _expand(ptr) if want_expand else _collapse(ptr)
            if hr != 0:
                raise DennError(ErrorCode.INTERNAL, "expand/collapse pattern returned an error")
        finally:
            _release(ptr)
        return ("expanded" if want_expand else "collapsed",)

    if kind == ActionKind.SCROLL:
        direction = str(action.args.get("direction") or "down").lower()
        try:
            amount = int(action.args.get("amount") or 3)
        except (TypeError, ValueError):
            amount = 3
        step = 2 if amount >= 3 else 1
        horizontal = vertical = 0
        if direction == "down":
            vertical = step
        elif direction == "up":
            vertical = -step
        elif direction == "right":
            horizontal = step
        elif direction == "left":
            horizontal = -step
        else:
            raise DennError(ErrorCode.INVALID_ARGS, "unknown scroll direction %r" % direction)
        ptr = _pattern(el, PATTERN_SCROLL)
        if ptr:
            try:
                if _scroll(ptr, horizontal, vertical) == 0:
                    return ("scrolled %s" % direction,)
            finally:
                _release(ptr)
        ptr = _pattern(el, PATTERN_SCROLL_ITEM)
        if ptr:
            try:
                if _scroll_into_view(ptr) == 0:
                    return ("scrolled into view",)
            finally:
                _release(ptr)
        raise DennError(ErrorCode.NOT_SUPPORTED, "%s %r is not scrollable" % (role, target.name))

    raise DennError(ErrorCode.NOT_SUPPORTED, "uia backend does not implement %r" % kind)


def _act_worker(hwnd: int, action: Action, target: Optional[Node], snapshot: Snapshot,
                guard: Optional[Callable[[str], None]] = None) -> Tuple[str, ...]:
    kind = action.kind
    if kind == ActionKind.WAIT:
        try:
            ms = float(action.args.get("ms") or 0)
        except (TypeError, ValueError):
            raise DennError(ErrorCode.INVALID_ARGS, "wait requires a numeric ms")
        time.sleep(max(0.0, min(ms, 60000.0)) / 1000.0)
        return ("waited %dms" % int(ms),)

    if kind == ActionKind.POINTER_CLICK:
        try:
            x = int(action.args.get("x"))
            y = int(action.args.get("y"))
        except (TypeError, ValueError):
            raise DennError(ErrorCode.INVALID_ARGS, "pointer_click requires integer x and y")
        # Real-cursor mode only: semantic actions never move the mouse. The
        # cursor travels with an ease-out trajectory unless instant=true.
        try:
            duration = max(0.0, min(float(action.args.get("duration_ms", 120)), 2000.0)) / 1000.0
        except (TypeError, ValueError):
            duration = 0.12
        ease = action.args.get("instant") is not True
        if not _win32.real_click(x, y, duration=duration, ease=ease):
            raise DennError(ErrorCode.INTERNAL, "SetCursorPos failed")
        time.sleep(0.02)
        return ("pointer clicked at %d,%d%s" % (x, y, " (eased path)" if ease and duration > 0 else ""),)

    if kind in (ActionKind.PRESS, ActionKind.KEY):
        keys: Any = action.args.get("keys")
        if not keys:
            keys = action.args.get("key")
        if not keys:
            keys = action.text
        if not keys:
            raise DennError(ErrorCode.INVALID_ARGS, "%s requires keys" % kind)
        if hwnd and not _win32.force_foreground(hwnd):
            raise DennError(ErrorCode.NOT_SUPPORTED, "cannot bring the window to the foreground")
        try:
            _win32.send_keys(keys)
        except ValueError as error:
            raise DennError(ErrorCode.INVALID_ARGS, str(error))
        time.sleep(0.03)
        return ("sent keys %s" % (keys if isinstance(keys, str) else "+".join(str(k) for k in keys)),)

    if target is None:
        raise DennError(ErrorCode.INVALID_ARGS, "action %r requires a ref" % kind)
    if not hwnd or not _win32.is_window(hwnd):
        raise DennError(ErrorCode.STALE_REF, "window no longer exists; take a new snapshot")
    path = tuple(int(i) for i in (target.extra.get("path") or ()))
    uia = worker().uia()
    root = _root(uia, hwnd)
    try:
        el = _locate(uia, root, path)
        if not el:
            raise DennError(
                ErrorCode.STALE_REF,
                "element no longer exists at this position; take a new snapshot",
            )
        try:
            _guard_target(el, target)
            effects = _perform(uia, hwnd, el, action, target, guard=guard)
        finally:
            _release(el)
    finally:
        _release(root)
    # No fixed settle sleep here: Session snapshots immediately and retries
    # once after settle_retry when the first diff is empty.
    time.sleep(0.02)
    return effects


# ---------------------------------------------------------------- worker thread

class _Worker(threading.Thread):
    """One COM STA thread holding the CUIAutomation object (current desktop)."""

    def __init__(self) -> None:
        super().__init__(daemon=True, name="denn-uia")
        self.jobs: "queue.Queue[tuple]" = queue.Queue()
        self.ready = threading.Event()
        self.ok = False
        self.last_error = 0
        self._uia = 0

    def run(self) -> None:
        hr = ole32.CoInitializeEx(None, COINIT_APARTMENTTHREADED)
        if hr not in (0, 1):  # S_OK / S_FALSE
            self.last_error = int(hr & 0xFFFFFFFF)
            self.ready.set()
            return
        uia = ctypes.c_void_p()
        hr = ole32.CoCreateInstance(ctypes.byref(CLSID_CUIAutomation), None,
                                    CLSCTX_INPROC_SERVER,
                                    ctypes.byref(IID_IUIAutomation), ctypes.byref(uia))
        if hr != 0 or not uia.value:
            self.last_error = int(hr & 0xFFFFFFFF) or -1
            self.ready.set()
            return
        self._uia = int(uia.value)
        self.ok = True
        self.ready.set()
        while True:
            fn, args, box = self.jobs.get()
            try:
                box["value"] = fn(*args)
            except BaseException as exc:  # noqa: BLE001 - propagate to caller
                box["error"] = exc
            finally:
                box["event"].set()

    def uia(self) -> int:
        if not self.ready.wait(8.0):
            raise DennError(ErrorCode.BACKEND_UNAVAILABLE, "UIA worker thread did not start")
        if not self.ok:
            raise DennError(
                ErrorCode.BACKEND_UNAVAILABLE,
                "cannot create CUIAutomation (hr=%#x)" % self.last_error,
            )
        return self._uia

    def call(self, fn: Any, *args: Any, timeout: float = 55.0) -> Any:
        self.uia()
        box: Dict[str, Any] = {"event": threading.Event()}
        self.jobs.put((fn, args, box))
        if not box["event"].wait(timeout):
            raise DennError(ErrorCode.TIMEOUT, "UIA call timed out after %ds" % int(timeout))
        if "error" in box:
            raise box["error"]
        return box.get("value")


_WORKER: Optional[_Worker] = None
_WORKER_LOCK = threading.Lock()


def worker() -> _Worker:
    global _WORKER
    with _WORKER_LOCK:
        if _WORKER is None or not _WORKER.is_alive():
            _WORKER = _Worker()
            _WORKER.start()
        return _WORKER


# ---------------------------------------------------------------- backend

class UiaBackend(Backend):
    """UI Automation backend for top-level windows on the current desktop."""

    name = "uia"
    surfaces = (Surface.UIA,)

    def __init__(self, *, max_depth: int = 10, raw_cap: int = 600) -> None:
        self.max_depth = max(1, int(max_depth))
        self.raw_cap = max(50, int(raw_cap))
        self._win_cache: Dict[str, WindowInfo] = {}

    # -- observation ----------------------------------------------------
    def list_windows(self) -> List[WindowInfo]:
        out: List[WindowInfo] = []
        cache: Dict[str, WindowInfo] = {}
        for row in _win32.list_windows(exclude_pids={os_pid()}):
            info = WindowInfo(
                window_id=_win32.format_window_id(row["hwnd"]),
                app=row["app"],
                title=row["title"],
                pid=row["pid"],
                surface=Surface.UIA,
                bounds=row["bounds"],
                extra={"class_name": row["class_name"], "kind": "win32"},
            )
            out.append(info)
            cache[info.window_id] = info
        self._win_cache = cache
        return out

    def _select_window(self, window_id: Optional[str], app: Optional[str]) -> WindowInfo:
        if window_id:
            key = str(window_id).strip().lower()
            cached = self._win_cache.get(key)
            if cached is not None:
                try:
                    hwnd = _win32.parse_window_id(key)
                except ValueError:
                    hwnd = 0
                if hwnd and _win32.is_window(hwnd):
                    # Refresh only the cheap dynamic fields; skip the EnumWindows sweep.
                    title = _win32.window_title(hwnd)
                    bounds = _win32.window_rect(hwnd)
                    if title != cached.title or bounds != cached.bounds:
                        cached = replace(cached, title=title, bounds=bounds)
                        self._win_cache[key] = cached
                    return cached
        windows = self.list_windows()
        if window_id:
            for win in windows:
                if win.window_id == str(window_id).strip().lower():
                    return win
            raise DennError(ErrorCode.NOT_FOUND, "window not found: %s" % window_id,
                            details={"window_id": window_id})
        if app:
            needle = str(app).lower()
            matches = [win for win in windows
                       if needle in (win.app or "").lower() or needle in (win.title or "").lower()]
            if not matches:
                raise DennError(ErrorCode.NOT_FOUND, "no window matches app %r" % app)
            if len(matches) > 1:
                raise DennError(
                    ErrorCode.AMBIGUOUS_TARGET,
                    "app %r matches %d windows; pass window_id" % (app, len(matches)),
                    details={"candidates": [
                        {"window_id": w.window_id, "title": w.title} for w in matches]},
                )
            return matches[0]
        if len(windows) == 1:
            return windows[0]
        raise DennError(
            ErrorCode.AMBIGUOUS_TARGET,
            "%d windows available; pass window_id or app" % len(windows),
            details={"candidates": [
                {"window_id": w.window_id, "app": w.app, "title": w.title} for w in windows[:30]]},
        )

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
        if root:
            raise DennError(ErrorCode.NOT_SUPPORTED, "the uia backend does not support root scoping yet")
        win = self._select_window(window_id, app)
        hwnd = _win32.parse_window_id(win.window_id)
        limit = max(1, int(max_nodes))
        rows, truncated, view, raw_count = worker().call(
            _snapshot_node_rows, hwnd, bool(interactive_only), bool(skeleton),
            limit, self.max_depth, self.raw_cap,
        )
        nodes: List[Node] = []
        refs_by_path: Dict[Tuple[int, ...], str] = {}
        for index, row in enumerate(rows):
            ref = "e%d" % (index + 1)
            path = row["path"]
            refs_by_path[path] = ref
            parent_ref = refs_by_path.get(path[:-1]) if path else None
            key = "root" if not path else ".".join(str(i) for i in path)
            nodes.append(Node(
                ref=ref,
                role=row["role"],
                name=row["name"],
                value=row["value"],
                key=key,
                automation_id=row["automation_id"],
                states=row["states"],
                actions=row["actions"],
                bounds=row["bounds"],
                parent=parent_ref,
                depth=int(row["out_depth"]),
                window_id=win.window_id,
                extra={
                    "path": list(path),
                    "class_name": row["class_name"],
                    "patterns": list(row["patterns"]),
                },
            ))
        return Snapshot(
            snapshot_id="",
            surface=Surface.UIA,
            app=win.app,
            window_id=win.window_id,
            title=win.title,
            pid=win.pid,
            nodes=tuple(nodes),
            complete=not truncated,
            meta={"backend": "uia", "view": view, "raw_count": raw_count},
        )

    # -- acting -----------------------------------------------------------
    def act(self, action: Action, target: Optional[Node], snapshot: Snapshot, *,
            guard: Optional[Callable[[str], None]] = None) -> Sequence[str]:
        hwnd = 0
        if snapshot.window_id:
            try:
                hwnd = _win32.parse_window_id(snapshot.window_id)
            except ValueError:
                hwnd = 0
        return worker().call(_act_worker, hwnd, action, target, snapshot, guard)


def os_pid() -> int:
    import os
    return os.getpid()