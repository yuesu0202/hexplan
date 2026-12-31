"""Find the League game window and grab pixels from it (Windows).

Only screen pixels are read, like any screenshot tool: no game memory, no injection, no input. The game must run
in borderless or windowed mode; exclusive fullscreen hides other windows (and the overlay).
"""

from __future__ import annotations

import ctypes
import sys
from dataclasses import dataclass

import numpy as np

GAME_WINDOW_TITLE = "League of Legends (TM) Client"


@dataclass(frozen=True)
class Window:
    hwnd: int
    left: int
    top: int
    width: int
    height: int


def dpi_aware() -> None:
    """Use physical pixels for window coordinates, capture and the overlay (otherwise Windows scaling at 125-150%
    shifts everything)."""
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def game_window(title: str = GAME_WINDOW_TITLE) -> Window | None:
    if sys.platform != "win32":
        return None
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    hwnd = user32.FindWindowW(None, title)
    if not hwnd or user32.IsIconic(hwnd):
        return None
    rect = wintypes.RECT()
    if not user32.GetClientRect(hwnd, ctypes.byref(rect)):
        return None
    origin = wintypes.POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(origin))
    w, h = rect.right - rect.left, rect.bottom - rect.top
    if w < 320 or h < 240:
        return None
    return Window(int(hwnd), origin.x, origin.y, w, h)


def is_foreground(win: Window) -> bool:
    if sys.platform != "win32":
        return True
    return ctypes.windll.user32.GetForegroundWindow() == win.hwnd


def game_in_front() -> bool:
    win = game_window()
    return win is not None and is_foreground(win)


class Grabber:
    """mss handles are per thread: create this in the thread that grabs."""

    def __init__(self):
        import mss

        self._sct = (getattr(mss, "MSS", None) or mss.mss)()

    def grab(self, win: Window, region: tuple[int, int, int, int]) -> np.ndarray:
        """region: x0, y0, x1, y1 inside the window. Returns BGR pixels."""
        x0, y0, x1, y1 = region
        shot = self._sct.grab({"left": win.left + x0, "top": win.top + y0, "width": x1 - x0, "height": y1 - y0})
        return np.ascontiguousarray(np.asarray(shot)[:, :, :3])
