"""Pure-stdlib screenshot capture (GDI BitBlt -> PNG) for the ``capture`` tool.

Overlay windows created by the HUD (panel, ripples, keycaps, highlights,
rainbow glow, yellow border) set ``WDA_EXCLUDEFROMCAPTURE`` so they never end
up in the saved PNG.  That keeps the agent's own visual feedback out of what
the agent (or the user) captures.
"""
from __future__ import annotations

import os
import struct
import time
import zlib
from typing import Optional, Tuple


def default_capture_dir() -> str:
    override = os.environ.get("DENN_CAPTURE_DIR", "").strip()
    if override:
        return override
    state = os.environ.get("DENN_STATE_DIR", "").strip()
    base = state or os.path.join(os.path.expanduser("~"), ".denn-computer-use")
    return os.path.join(base, "captures")


def encode_png(width: int, height: int, rgb: bytes) -> bytes:
    """Encode top-down 24-bit RGB bytes into a PNG (no external deps)."""
    stride = int(width) * 3
    if len(rgb) != stride * int(height):
        raise ValueError("rgb buffer size mismatch")
    raw = bytearray((stride + 1) * int(height))
    for y in range(int(height)):
        dst = y * (stride + 1)
        raw[dst] = 0  # filter type 0 (None)
        raw[dst + 1:dst + 1 + stride] = rgb[y * stride:(y + 1) * stride]

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    ihdr = struct.pack(">IIBBBBB", int(width), int(height), 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(bytes(raw), 6)) + chunk(b"IEND", b""))


def _capture_bgra(x: int, y: int, width: int, height: int) -> bytes:
    import ctypes
    import ctypes.wintypes as wt

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
    user32.GetDC.argtypes = [wt.HWND]
    user32.GetDC.restype = wt.HDC
    user32.ReleaseDC.argtypes = [wt.HWND, wt.HDC]
    user32.ReleaseDC.restype = ctypes.c_int
    gdi32.CreateCompatibleDC.argtypes = [wt.HDC]
    gdi32.CreateCompatibleDC.restype = wt.HDC
    gdi32.CreateCompatibleBitmap.argtypes = [wt.HDC, ctypes.c_int, ctypes.c_int]
    gdi32.CreateCompatibleBitmap.restype = wt.HBITMAP
    gdi32.SelectObject.argtypes = [wt.HDC, wt.HGDIOBJ]
    gdi32.SelectObject.restype = wt.HGDIOBJ
    gdi32.BitBlt.argtypes = [wt.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                             wt.HDC, ctypes.c_int, ctypes.c_int, wt.DWORD]
    gdi32.BitBlt.restype = wt.BOOL
    gdi32.GetDIBits.argtypes = [wt.HDC, wt.HBITMAP, wt.UINT, wt.UINT,
                                ctypes.c_void_p, ctypes.c_void_p, wt.UINT]
    gdi32.GetDIBits.restype = ctypes.c_int
    gdi32.DeleteObject.argtypes = [wt.HGDIOBJ]
    gdi32.DeleteObject.restype = wt.BOOL
    gdi32.DeleteDC.argtypes = [wt.HDC]
    gdi32.DeleteDC.restype = wt.BOOL

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [
            ("biSize", wt.DWORD),
            ("biWidth", wt.LONG),
            ("biHeight", wt.LONG),
            ("biPlanes", wt.WORD),
            ("biBitCount", wt.WORD),
            ("biCompression", wt.DWORD),
            ("biSizeImage", wt.DWORD),
            ("biXPelsPerMeter", wt.LONG),
            ("biYPelsPerMeter", wt.LONG),
            ("biClrUsed", wt.DWORD),
            ("biClrImportant", wt.DWORD),
        ]

    screen_dc = user32.GetDC(None)
    if not screen_dc:
        raise OSError("GetDC failed")
    mem_dc = None
    bmp = None
    old = None
    try:
        mem_dc = gdi32.CreateCompatibleDC(screen_dc)
        bmp = gdi32.CreateCompatibleBitmap(screen_dc, width, height)
        if not mem_dc or not bmp:
            raise OSError("CreateCompatibleDC/Bitmap failed")
        old = gdi32.SelectObject(mem_dc, bmp)
        src_copy = 0x00CC0020
        capture_blt = 0x40000000
        if not gdi32.BitBlt(mem_dc, 0, 0, width, height, screen_dc, x, y,
                            src_copy | capture_blt):
            raise OSError("BitBlt failed (error=%s)" % ctypes.get_last_error())
        header = BITMAPINFOHEADER()
        header.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        header.biWidth = width
        header.biHeight = -height  # top-down rows
        header.biPlanes = 1
        header.biBitCount = 32
        header.biCompression = 0   # BI_RGB
        buffer = ctypes.create_string_buffer(width * height * 4)
        lines = gdi32.GetDIBits(mem_dc, bmp, 0, height, buffer,
                                ctypes.byref(header), 0)
        if lines != height:
            raise OSError("GetDIBits returned %s lines (expected %s)" % (lines, height))
        return buffer.raw
    finally:
        if mem_dc and old:
            gdi32.SelectObject(mem_dc, old)
        if bmp:
            gdi32.DeleteObject(bmp)
        if mem_dc:
            gdi32.DeleteDC(mem_dc)
        if screen_dc:
            user32.ReleaseDC(None, screen_dc)


def capture_screen(path: Optional[str] = None) -> Tuple[str, int, int]:
    """Capture the whole virtual screen to a PNG, returning ``(path, w, h)``."""
    if os.name != "nt":
        raise OSError("screenshot capture is only supported on Windows")
    import ctypes
    user32 = ctypes.WinDLL("user32")
    x = int(user32.GetSystemMetrics(76))   # SM_XVIRTUALSCREEN
    y = int(user32.GetSystemMetrics(77))   # SM_YVIRTUALSCREEN
    width = int(user32.GetSystemMetrics(78))   # SM_CXVIRTUALSCREEN
    height = int(user32.GetSystemMetrics(79))  # SM_CYVIRTUALSCREEN
    if width <= 0 or height <= 0:
        x = y = 0
        width = int(user32.GetSystemMetrics(0))
        height = int(user32.GetSystemMetrics(1))
    if width <= 0 or height <= 0:
        raise OSError("no screen metrics available")
    bgra = _capture_bgra(x, y, width, height)
    rgb = bytearray(width * height * 3)
    rgb[0::3] = bgra[2::4]
    rgb[1::3] = bgra[1::4]
    rgb[2::3] = bgra[0::4]
    png = encode_png(width, height, bytes(rgb))

    if path:
        out_path = os.path.abspath(os.path.expanduser(str(path)))
    else:
        directory = default_capture_dir()
        stamp = time.strftime("%Y%m%d-%H%M%S")
        out_path = os.path.join(directory, "denn-%s-%03d.png" % (stamp, int(time.time() * 1000) % 1000))
    if not out_path.lower().endswith(".png"):
        out_path += ".png"
    parent = os.path.dirname(out_path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(out_path, "wb") as handle:
        handle.write(png)
    return out_path, width, height