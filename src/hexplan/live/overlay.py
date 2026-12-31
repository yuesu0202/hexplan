"""A small always-on-top window beside the cards: the pick, the scores and the plan.

tkinter (in the standard library), so no extra GUI dependency. The window sits right of the cards, can be dragged,
hides on right-click and whenever no offer is on screen or the game isn't in front. "Data: AramMeta" is a
clickable link to the champion's arammeta page next to the numbers, as arammeta's data terms ask.
Each card can also carry a small label with its tier word (CardLabels): clicks go through it to the game.
Other threads talk to it only through post(); tkinter itself runs on the main thread.
"""

from __future__ import annotations

import queue
import re
import sys
import webbrowser
from pathlib import Path

from . import i18n
from .i18n import short_plan  # noqa: F401  (also used by tests)

BG = "#15171c"
FG = "#e5e7eb"
DIM = "#9ca3af"
LINK = "#7cb3ff"
VERDICT_COLOR = {"best": "#4ade80", "ok": FG, "reroll": DIM, "nodata": DIM, "unread": DIM}
TIER_COLOR = {"strong": "#bbf7d0", "good": FG, "average": FG, "weak": DIM, "no data": DIM, "unsure": DIM,
              "not read": DIM}
WIDTH_H = 0.30          # window width as a share of the game window height
MIN_WIDTH = 240
ICON_W = 0.085       # item picture size as a share of the panel width (about 28 px at 1080p)
GWL_EXSTYLE = -20
WS_EX_TRANSPARENT, WS_EX_LAYERED = 0x20, 0x80000      # together: mouse clicks go to the window below
WS_EX_TOPMOST, WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x8, 0x80, 0x08000000
SW_HIDE, SW_SHOWNOACTIVATE = 0, 4
HWND_TOPMOST = -1
SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE, SWP_SHOWWINDOW = 0x1, 0x2, 0x10, 0x40


def _user32():
    """user32 with argument types set: window handles are pointer-sized, and HWND_TOPMOST (-1) must not be
    passed as a 32-bit int."""
    import ctypes
    from ctypes import wintypes

    u = ctypes.windll.user32
    u.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                               ctypes.c_int, wintypes.UINT]
    u.SetWindowPos.restype = wintypes.BOOL
    u.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    long_ptr = ctypes.c_ssize_t
    get = getattr(u, "GetWindowLongPtrW", u.GetWindowLongW)
    set_ = getattr(u, "SetWindowLongPtrW", u.SetWindowLongW)
    get.argtypes, get.restype = [wintypes.HWND, ctypes.c_int], long_ptr
    set_.argtypes, set_.restype = [wintypes.HWND, ctypes.c_int, long_ptr], long_ptr
    return u, get, set_


def placement(cards_right: int | None, left: int, width: int, height: int) -> tuple[int, int]:
    """(screen x, window width) for the panel. cards_right: the last card's right edge inside the game window."""
    margin = int(0.012 * height)
    want = int(WIDTH_H * height)
    if cards_right is None:
        return left + width - want - margin, want
    free = width - cards_right - 2 * margin
    w = min(want, free)
    if w < MIN_WIDTH:
        return left + width - MIN_WIDTH - 4, MIN_WIDTH
    return left + cards_right + margin, w


class CardLabels:
    """The tier word on each card: one small window per card. Clicks go through them (WS_EX_LAYERED |
    WS_EX_TRANSPARENT) and they never take focus. If Windows does not confirm that, no label is shown."""

    STYLE = WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TOPMOST

    def __init__(self, tk, count: int = 4):
        self.tk = tk
        self.slots: list[tuple] = []             # (toplevel, label, window handle)
        if sys.platform != "win32":
            return
        for _ in range(count):                   # made at the start, not over a running game
            try:
                self.slots.append(self._make())
            except Exception:                    # all cards or none
                self.slots = []
                return

    def _make(self) -> tuple:
        top = self.tk.Toplevel()
        top.overrideredirect(True)
        top.geometry("1x1+-32000+-32000")        # off screen: Tk makes the real window only when it is first mapped
        top.attributes("-topmost", True)
        top.attributes("-alpha", 0.95)           # before the styles below: Tk writes the window's styles itself
        lbl = self.tk.Label(top, bd=0, padx=0, pady=0, highlightthickness=1)
        lbl.pack(fill="both", expand=True)
        top.update_idletasks()
        hwnd = int(top.wm_frame(), 16)
        self._pass_clicks(hwnd)
        _user32()[0].ShowWindow(hwnd, SW_HIDE)
        return top, lbl, hwnd

    def _pass_clicks(self, hwnd: int) -> bool:
        _, get, set_ = _user32()
        if get(hwnd, GWL_EXSTYLE) & self.STYLE != self.STYLE:
            set_(hwnd, GWL_EXSTYLE, get(hwnd, GWL_EXSTYLE) | self.STYLE)
        need = self.STYLE & ~WS_EX_TOPMOST       # Windows keeps that one itself
        return get(hwnd, GWL_EXSTYLE) & need == need

    def show(self, labels: list[dict], below: int | None = None) -> None:
        """below: the panel's window handle, so the panel stays on top where the two meet."""
        for i, (top, lbl, hwnd) in enumerate(self.slots):
            if i >= len(labels) or not self._pass_clicks(hwnd):
                _user32()[0].ShowWindow(hwnd, SW_HIDE)
                continue
            x0, y0, x1, y1 = labels[i]["box"]
            bg, fg = label_colors(labels[i])
            lbl.configure(text=labels[i]["text"], bg=bg, fg=fg, highlightbackground=fg,
                          font=("Segoe UI", -label_font(y1 - y0), "bold"))           # negative: pixels
            top.geometry(f"{x1 - x0}x{y1 - y0}+{x0}+{y0}")
            top.update_idletasks()
            _user32()[0].SetWindowPos(hwnd, below or HWND_TOPMOST, x0, y0, x1 - x0, y1 - y0,
                                      SWP_NOACTIVATE | SWP_SHOWWINDOW)
            top.update_idletasks()               # paint the new text now

    def hide(self) -> None:
        for _, _, hwnd in self.slots:
            _user32()[0].ShowWindow(hwnd, SW_HIDE)


def label_colors(label: dict) -> tuple[str, str]:
    """(background, text): the best pick is a filled green label, the others dark ones."""
    return (VERDICT_COLOR["best"], BG) if label["pick"] else (BG, TIER_COLOR.get(label["tier"], FG))


def label_font(height: int) -> int:
    return max(9, int(0.58 * height))


class Overlay:
    def __init__(self):
        import tkinter as tk

        self.tk = tk
        self.root = tk.Tk()
        self.root.title("hexplan")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        try:
            self.root.attributes("-alpha", 0.97)
        except tk.TclError:
            pass
        self.root.configure(bg=BG)
        self._hwnd = self._no_activate()
        self.labels = CardLabels(tk)
        self._hide()
        self.frame = tk.Frame(self.root, bg=BG, padx=10, pady=8)
        self.frame.pack(fill="both", expand=True)
        self._q: queue.Queue = queue.Queue()
        self._drag = None
        self._moved: tuple[int, int] | None = None
        self._stopping = False
        self._size, self._shown_at = (300, 200), (0, 0)
        self._photos: dict[tuple[str, int], object] = {}     # item pictures, kept so Tk does not drop them
        for w in (self.root, self.frame):
            w.bind("<ButtonPress-1>", self._start_drag)
            w.bind("<B1-Motion>", self._do_drag)
            w.bind("<Button-3>", lambda e: self._hide())

    # --- showing without taking focus from the game (Windows) ---
    def _no_activate(self) -> int | None:
        """Give the window WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW: clicks reach it, but it never becomes the active
        window, so the game keeps keyboard focus, and it has no taskbar button."""
        if sys.platform != "win32":
            return None
        self.root.update_idletasks()
        try:
            hwnd = int(self.root.wm_frame(), 16)
            _, get, set_ = _user32()
            set_(hwnd, GWL_EXSTYLE, get(hwnd, GWL_EXSTYLE) | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TOPMOST)
            return hwnd
        except Exception:
            return None

    def _hide(self) -> None:
        self._up = False
        self.labels.hide()
        if self._hwnd:
            _user32()[0].ShowWindow(self._hwnd, SW_HIDE)
        else:
            self.root.withdraw()

    def _show_labels(self, labels: list[dict]) -> None:
        try:
            self.labels.show(labels if self._up else [], self._hwnd)      # none after a right-click hid the panel
        except Exception:                        # a label must never stop the panel
            self.labels.hide()

    def _reveal(self, x: int, y: int, w: int, h: int) -> None:
        self._up = True
        if self._hwnd:
            # Position through Windows: Tk doesn't move a window it didn't map itself.
            _user32()[0].SetWindowPos(self._hwnd, HWND_TOPMOST, x, y, w, h, SWP_NOACTIVATE | SWP_SHOWWINDOW)
        else:
            self.root.geometry(f"{w}x{h}+{x}+{y}")
            self.root.deiconify()
            self.root.lift()
            self.root.attributes("-topmost", True)

    # --- thread-safe entry points ---
    def post(self, *msg) -> None:
        self._q.put(msg)

    def stop(self) -> None:
        self._q.put(("quit",))

    # --- main thread ---
    def run(self, should_stop=lambda: False) -> None:
        def poll():
            while True:
                try:
                    msg = self._q.get_nowait()
                except queue.Empty:
                    break
                kind = msg[0]
                if kind == "show":
                    self._show(*msg[1:])
                    self._show_labels(msg[1].get("labels") or [])
                elif kind == "labels":
                    self._show_labels(msg[1])
                elif kind == "hide":
                    self._hide()
                elif kind == "call":                     # run a function on the Tk thread (settings window)
                    try:
                        msg[1]()
                    except Exception:
                        pass
                elif kind == "quit":
                    self._stopping = True
            if self._stopping or should_stop():
                self.root.destroy()
                return
            self.root.after(100, poll)

        self.root.after(100, poll)
        self.root.mainloop()

    def set_alpha(self, alpha: float) -> None:
        """Panel opacity, 0.5-1 (Tk thread)."""
        try:
            self.root.attributes("-alpha", min(1.0, max(0.5, float(alpha))))
        except self.tk.TclError:
            pass

    def _start_drag(self, e):
        x, y = self._moved or self._shown_at
        self._drag = (e.x_root - x, e.y_root - y)

    def _do_drag(self, e):
        if self._drag:
            x, y = e.x_root - self._drag[0], e.y_root - self._drag[1]
            self._moved = (x, y)
            self._reveal(x, y, *self._size)

    def _label(self, text, fg=FG, bold=False, size=10, wrap=0, parent=None):
        lbl = self.tk.Label(parent or self.frame, text=text, fg=fg, bg=BG, anchor="w", justify="left",
                            font=("Segoe UI", size, "bold" if bold else "normal"), wraplength=wrap)
        lbl.pack(fill="x", anchor="w")
        self._draggable(lbl)
        return lbl

    def _show(self, card: dict, win) -> None:
        for child in self.frame.winfo_children():
            child.destroy()
        x, width = self._placement(card, win)
        wrap = width - 24
        lg = card.get("lang", i18n.EN)
        if card.get("after_pick"):                    # a few seconds after a pick: the plan for what was taken
            self._label(card["champion"], fg=DIM, size=9)
            self._label(i18n.t("picked", lg, name=card["picked"]), fg=VERDICT_COLOR["best"], bold=True, size=12,
                        wrap=wrap)
            self._plan(card, card.get("panel_plan", []), wrap, width)
            self._label(i18n.t("foot", lg), fg=DIM, size=8, wrap=wrap)
            self._finish(x, win, width)
            return
        if card.get("shop"):                          # while you can buy: items for what you hold and the enemies
            self._label(f"{card['champion']} · {i18n.t('shop', lg)}", fg=VERDICT_COLOR["best"], bold=True, size=11,
                        wrap=wrap)
            self._plan(card, card.get("panel_plan", []), wrap, width)
            self._credit(card)
            self._label(i18n.t("shop_foot", lg), fg=DIM, size=8, wrap=wrap)
            self._finish(x, win, width)
            return
        if card.get("round"):
            rnd = i18n.t("round", lg, n=card["round"]) + (i18n.t("round_est", lg) if card.get("round_estimated") else "")
        else:
            rnd = i18n.t("round_unknown", lg)
        self._label(f"{card['champion']} · {rnd}", fg=DIM, size=9)
        if card.get("held"):
            self._label(i18n.t("held", lg) + i18n.t("sep", lg).join(card["held"]), fg=DIM, size=9, wrap=wrap)
        pick = card.get("pick")
        numbers = card.get("show_numbers")
        positions = ("1", "2", "3", "4")     # cards left to right
        if pick:
            pos = next(p for p, c in zip(positions, card["cards"]) if c.get("augment_id") == pick)
            name = next(c["name"] for c in card["cards"] if c.get("augment_id") == pick)
            self._label(i18n.t("pick", lg, n=pos, name=name), fg=VERDICT_COLOR["best"], bold=True, size=12,
                        wrap=wrap)
        for pos, c in zip(positions, card["cards"]):
            chosen = bool(pick) and c.get("augment_id") == pick
            value = (f"{c['score']:+.1f}" if numbers and c.get("score") is not None
                     else i18n.tier_word(c.get("tier", ""), lg))
            fg = VERDICT_COLOR["best"] if chosen else TIER_COLOR.get(c.get("tier"), FG)
            self._label(f"{pos}  {c['name']}  ·  {value}", fg=fg, bold=chosen, wrap=wrap)
            for h in c.get("hints", [])[:1]:
                self._label("     " + h, fg=DIM, size=8, wrap=wrap)
            if c.get("item_note") and not chosen:      # the pick's items are in the plan below
                self._label("    → " + c["item_note"], fg=DIM, size=8, wrap=wrap)
        if card.get("reason"):
            self._label(card["reason"], fg=DIM, size=9, wrap=wrap)
        self._plan(card, card.get("panel_plan") or short_plan(card.get("plan", [])), wrap, width)
        self._credit(card)
        foot = (i18n.t("foot_numbers", lg) if numbers else "") + i18n.t("foot", lg)
        self._label(foot, fg=DIM, size=8, wrap=wrap)
        self._finish(x, win, width)

    def _plan(self, card: dict, lines: list[str], wrap: int, width: int) -> None:
        """The plan lines, each followed by the pictures of the items it names."""
        pics = card.get("panel_icons") or []
        folder = card.get("icon_dir")
        size = max(22, min(40, int(ICON_W * width)))
        for i, line in enumerate(lines):
            self._label("·\u00a0" + line, size=9, wrap=wrap)   # no-break: Tk wraps only at spaces
            if folder and i < len(pics) and pics[i]:
                self._icons(pics[i], Path(folder), size, wrap)

    def _icons(self, ids: list[str], folder: Path, size: int, wrap: int) -> None:
        photos = [ph for ph in (self._photo(folder / f"{iid}.png", size) for iid in ids) if ph]
        if not photos:
            return
        per_row = max(1, (wrap - 12) // (size + 4))
        row = None
        for n, ph in enumerate(photos):
            if n % per_row == 0:
                row = self.tk.Frame(self.frame, bg=BG)
                row.pack(anchor="w", padx=(12, 0), pady=(1, 3))
                self._draggable(row)
            pic = self.tk.Label(row, image=ph, bg=BG, bd=0)
            pic.pack(side="left", padx=(0, 4))
            self._draggable(pic)

    def _photo(self, path: Path, size: int):
        key = (str(path), size)
        if key not in self._photos:
            try:
                from PIL import Image, ImageTk

                with Image.open(path) as im:
                    self._photos[key] = ImageTk.PhotoImage(im.convert("RGBA").resize((size, size), Image.LANCZOS),
                                                           master=self.root)
            except Exception:           # not downloaded (yet), or unreadable: text only
                return None
        return self._photos[key]

    def _draggable(self, w) -> None:
        w.bind("<ButtonPress-1>", self._start_drag)
        w.bind("<B1-Motion>", self._do_drag)
        w.bind("<Button-3>", lambda e: self._hide())

    def _credit(self, card: dict) -> None:
        if card.get("credit_url"):
            link = self._label(card.get("credit_text", "Data: AramMeta"), fg=LINK, size=9)
            link.configure(cursor="hand2")
            url = card["credit_url"]
            link.bind("<ButtonPress-1>", lambda e: webbrowser.open(url))

    def _finish(self, x: int, win, width: int) -> None:
        self.root.update_idletasks()
        if self._moved:
            x, y = self._moved
        else:
            y = win.top + int(0.14 * win.height)
        height = self.frame.winfo_reqheight()
        self.root.geometry(f"{width}x{height}")
        self._size = (width, height)
        self._shown_at = (x, y)
        self._reveal(x, y, width, height)

    @staticmethod
    def _placement(card: dict, win) -> tuple[int, int]:
        """Right of the last card, as wide as the space allows (Mayhem shows four cards, which leave about a
        quarter of the window height free on each side at 16:9)."""
        return placement(card.get("cards_right"), win.left, win.width, win.height)
