"""A small always-on-top window beside the cards: the pick, the scores and the plan.

tkinter (in the standard library), so no extra GUI dependency. The window sits right of the cards, can be dragged,
hides on right-click and whenever no offer is on screen or the game isn't in front. "Data: AramMeta" is a
clickable link to the champion's arammeta page next to the numbers, as arammeta's data terms ask.
Other threads talk to it only through post(); tkinter itself runs on the main thread.
"""

from __future__ import annotations

import queue
import re
import webbrowser

BG = "#15171c"
FG = "#e5e7eb"
DIM = "#9ca3af"
LINK = "#7cb3ff"
VERDICT_COLOR = {"best": "#4ade80", "ok": FG, "reroll": DIM, "nodata": DIM, "unread": DIM}
WIDTH_H = 0.30          # window width as a share of the game window height


def short_plan(plan: list[str], limit: int = 4) -> list[str]:
    """Item links first (quest, upgrade, Weapon of Destiny), then the first item group and the skill order, each
    shortened to fit the small window."""
    links = [p for p in plan if not p.startswith(("Items (", "Skills:"))]
    items = [p for p in plan if p.startswith("Items (")][:1]
    skills = [p for p in plan if p.startswith("Skills:")]
    out = links + [re.sub(r"\s*\([+-]\d+(?:\.\d+)?\)", "", p) for p in items]
    for p in skills:
        m = re.match(r"Skills: max (\S+).*usual order (\S+)", p)
        out.append(f"Skills: max {m.group(1)}, order {m.group(2)}" if m else p.split(" (")[0])
    return out[:limit]


class Overlay:
    def __init__(self):
        import tkinter as tk

        self.tk = tk
        self.root = tk.Tk()
        self.root.title("hexplan")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        try:
            self.root.attributes("-alpha", 0.93)
        except tk.TclError:
            pass
        self.root.configure(bg=BG)
        self.root.withdraw()
        self.frame = tk.Frame(self.root, bg=BG, padx=10, pady=8)
        self.frame.pack(fill="both", expand=True)
        self._q: queue.Queue = queue.Queue()
        self._drag = None
        self._moved: tuple[int, int] | None = None
        self._stopping = False
        for w in (self.root, self.frame):
            w.bind("<ButtonPress-1>", self._start_drag)
            w.bind("<B1-Motion>", self._do_drag)
            w.bind("<Button-3>", lambda e: self.root.withdraw())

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
                elif kind == "hide":
                    self.root.withdraw()
                elif kind == "quit":
                    self._stopping = True
            if self._stopping or should_stop():
                self.root.destroy()
                return
            self.root.after(100, poll)

        self.root.after(100, poll)
        self.root.mainloop()

    def _start_drag(self, e):
        self._drag = (e.x_root - self.root.winfo_x(), e.y_root - self.root.winfo_y())

    def _do_drag(self, e):
        if self._drag:
            x, y = e.x_root - self._drag[0], e.y_root - self._drag[1]
            self.root.geometry(f"+{x}+{y}")
            self._moved = (x, y)

    def _label(self, text, fg=FG, bold=False, size=10, wrap=0, parent=None):
        lbl = self.tk.Label(parent or self.frame, text=text, fg=fg, bg=BG, anchor="w", justify="left",
                            font=("Segoe UI", size, "bold" if bold else "normal"), wraplength=wrap)
        lbl.pack(fill="x", anchor="w")
        lbl.bind("<ButtonPress-1>", self._start_drag)
        lbl.bind("<B1-Motion>", self._do_drag)
        lbl.bind("<Button-3>", lambda e: self.root.withdraw())
        return lbl

    def _show(self, card: dict, win) -> None:
        for child in self.frame.winfo_children():
            child.destroy()
        width = max(300, int(WIDTH_H * win.height))
        wrap = width - 24
        rnd = f"round {card['round']}" if card.get("round") else "round unknown"
        self._label(f"{card['champion']} · {rnd}", fg=DIM, size=9)
        pick = card.get("pick")
        positions = ("L", "M", "R", "4")
        if pick:
            pos = next(p for p, c in zip(positions, card["cards"]) if c.get("augment_id") == pick)
            name = next(c["name"] for c in card["cards"] if c.get("augment_id") == pick)
            self._label(f"Pick {pos}: {name}", fg=VERDICT_COLOR["best"], bold=True, size=12, wrap=wrap)
        for pos, c in zip(positions, card["cards"]):
            score = f"{c['score']:+.1f}" if c.get("score") is not None else "—"
            chosen = pick and c.get("augment_id") == pick
            fg = VERDICT_COLOR["best"] if chosen else (DIM if c["verdict"] in ("reroll", "nodata", "unread") else FG)
            self._label(f"{pos}  {c['name']}  {score}", fg=fg, bold=bool(chosen), wrap=wrap)
        if card.get("reason") or card.get("advice"):
            self._label(card.get("reason") or card["advice"], fg=DIM, size=9, wrap=wrap)
        for line in short_plan(card.get("plan", [])):
            self._label("· " + line, size=9, wrap=wrap)
        if card.get("credit_url"):
            link = self._label(card.get("credit_text", "Data: AramMeta"), fg=LINK, size=9)
            link.configure(cursor="hand2")
            url = card["credit_url"]
            link.bind("<ButtonPress-1>", lambda e: webbrowser.open(url))
        self._label("pp = win-rate points vs this champion's average · right-click to hide", fg=DIM, size=8, wrap=wrap)
        self.root.update_idletasks()
        if self._moved:
            x, y = self._moved
        else:
            x = win.left + win.width - width - int(0.02 * win.height)
            y = win.top + int(0.14 * win.height)
        self.root.geometry(f"{width}x{self.frame.winfo_reqheight()}+{x}+{y}")
        self.root.deiconify()
        self.root.lift()
        self.root.attributes("-topmost", True)
