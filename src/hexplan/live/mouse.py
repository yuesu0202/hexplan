"""Left clicks while an augment offer is on screen, to know which card was picked.

Polls the left mouse button state (GetAsyncKeyState) and the cursor position about 60 times a second, and only
while an offer is visible and the game is in front. In any other window neither is read, so an offer can stay open
in the background and the first click back in the game still counts. No hooks, no input is sent, and nothing is
recorded outside offers. Clicks are mapped to cards by card_at().
"""

from __future__ import annotations

import ctypes
import sys
import threading
import time
from collections import deque

from .capture import game_in_front
from .layout import Layout

POLL_S = 0.016
VK_LBUTTON, VK_RBUTTON, SM_SWAPBUTTON = 0x01, 0x02, 23
PICK_Y = (0.10, 0.95)      # clicks this high on the window can be on a card (the reroll button is below it)


def card_at(x: int, y: int, win, layout: Layout, count: int) -> int | None:
    """Screen point -> index of the card under it (cards left to right), or None."""
    rx, ry = x - win.left, y - win.top
    if not (0 <= rx < win.width and PICK_Y[0] * win.height <= ry <= PICK_Y[1] * win.height):
        return None
    half = layout.spacing * win.height / 2
    for i, (x0, _, x1, _) in enumerate(layout.boxes(win.width, win.height, count)):
        if abs(rx - (x0 + x1) / 2) <= half:
            return i
    return None


class MouseWatcher:
    def __init__(self, in_front=game_in_front):
        self.in_front = in_front
        self.clicks: deque = deque(maxlen=32)
        self.active = threading.Event()
        self._stop = threading.Event()
        self._thread = None
        if sys.platform == "win32":
            self._thread = threading.Thread(target=self._run, name="hexplan-mouse", daemon=True)
            self._thread.start()

    def _run(self) -> None:
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        user32.GetAsyncKeyState.restype = ctypes.c_short
        button = VK_RBUTTON if user32.GetSystemMetrics(SM_SWAPBUTTON) else VK_LBUTTON
        pt = wintypes.POINT()
        was_down = False
        while not self._stop.is_set():
            if not self.active.is_set():
                was_down = False
                self.active.wait(0.2)
                continue
            if not self.in_front():
                was_down = True              # a button held while the game comes to the front is not a new click
                time.sleep(POLL_S)
                continue
            down = bool(user32.GetAsyncKeyState(button) & 0x8000)
            if down and not was_down and user32.GetCursorPos(ctypes.byref(pt)):
                self.clicks.append((time.monotonic(), pt.x, pt.y))
            was_down = down
            time.sleep(POLL_S)

    def take(self) -> list[tuple[float, int, int]]:
        out = []
        while self.clicks:
            out.append(self.clicks.popleft())
        return out

    def stop(self) -> None:
        self._stop.set()
        self.active.set()
