"""The tier label on each augment card: where it is, what it says, when it goes, and that clicks and card reading
don't notice it."""

import sys

import numpy as np
import pytest

pytest.importorskip("rapidfuzz")
pytest.importorskip("cv2")

from test_live_loop import NAMES, Clock, Feed, GrayReader, Mouse, Rec, Screen, _run

from hexplan.live import i18n, overlay
from hexplan.live import layout as L
from hexplan.live.capture import Window
from hexplan.live.match import AugmentMatcher
from hexplan.live.runner import GameLog, LiveLoop, _union, read_frame, run_loop, title_like

SIZES = [(1280, 720), (1366, 768), (1920, 1080), (1920, 1200), (2560, 1440), (3840, 2160), (2560, 1080), (3440, 1440),
         (5120, 1440), (1024, 768)]
SMALL = L.Layout(spacing=0.28, half_width=0.12, y0=0.42, y1=0.46, centre=0.01)        # a measured layout


@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("count", [3, 4])
@pytest.mark.parametrize("layout", [L.DEFAULT, SMALL])
def test_labels_sit_on_the_top_edge_of_their_card(size, count, layout):
    w, h = size
    k = layout.spacing / L.DEFAULT.spacing
    labels, titles = layout.label_boxes(w, h, count), layout.boxes(w, h, count)
    assert None not in labels
    band = layout.band(w, h)                                      # the biggest area ever read from the screen
    for (x0, y0, x1, y1), t in zip(labels, titles):
        assert 0 <= x0 and x1 <= w and 0 <= y0 < y1 < band[1] < t[1]
        assert abs((x0 + x1) - (t[0] + t[2])) <= 2                # centred on its own card
        assert x1 - x0 < layout.spacing * h                       # not onto the next card
        middle = (t[1] + t[3]) / 2
        assert y1 <= middle - 0.198 * k * h                       # above the icon


def test_a_label_that_would_leave_the_screen_is_left_out():
    boxes = L.DEFAULT.label_boxes(900, 768, 4)                    # too narrow for four cards
    assert boxes[0] is None and boxes[3] is None and boxes[1] and boxes[2]


@pytest.mark.parametrize("size", SIZES[:-1])
@pytest.mark.parametrize("count", [3, 4])
def test_labels_on_the_screen_do_not_change_the_reading(size, count):
    w, h = size
    offer = ("1", "2", "3", "4")[:count]
    win = Window(1, 0, 0, w, h)
    screen = Screen()
    screen.offer = offer
    plain = screen.grab(win, (0, 0, w, h)).copy()
    drawn = plain.copy()
    for x0, y0, x1, y1 in L.DEFAULT.label_boxes(w, h, count):
        drawn[y0:y1, x0:x1] = (0x80, 0xDE, 0x4A)
        drawn[y0 + 2:y1 - 2, x0 + 10:x1 - 10:2] = 0
    assert (drawn != plain).any()
    ids, reads, n = read_frame(drawn, L.DEFAULT, GrayReader(), AugmentMatcher(NAMES))
    assert (ids, n) == (offer, count)
    assert (ids, reads, n) == read_frame(plain, L.DEFAULT, GrayReader(), AugmentMatcher(NAMES))
    for img in (plain, drawn):
        assert title_like(img, L.DEFAULT.boxes(w, h, count)) == count
    for x0, y0, x1, y1 in (_union(L.DEFAULT.boxes(w, h, 3) + L.DEFAULT.boxes(w, h, 4)), L.DEFAULT.band(w, h)):
        assert (drawn[y0:y1, x0:x1] == plain[y0:y1, x0:x1]).all()             # every pixel ever grabbed


def test_label_texts():
    assert [i18n.label_text("strong", True, lg) for lg in (i18n.EN, i18n.HANS, i18n.HANT)] == \
        ["Pick · strong", "首选 · 强", "首選 · 強"]
    assert [i18n.label_text("unsure", False, lg) for lg in (i18n.EN, i18n.HANS, i18n.HANT)] == \
        ["unsure", "不确定", "不確定"]
    for lg in (i18n.EN, i18n.HANS, i18n.HANT):
        for tier in ("strong", "good", "average", "weak", "no data", "not read"):
            assert i18n.label_text(tier, False, lg) == i18n.tier_word(tier, lg)          # as in the panel


class LabelScreen(Screen):
    """A card that can't be read (turning over) is a dark box without text."""

    def grab(self, win, region):
        offer, self.offer = self.offer, tuple(a or "1" for a in self.offer) if self.offer else None
        img = super().grab(win, (0, 0, win.width, win.height)).copy()
        self.offer = offer
        for (x0, y0, x1, y1), aid in zip(L.DEFAULT.boxes(win.width, win.height, len(offer or ())), offer or ()):
            if aid is None:
                img[y0:y1, x0:x1] = 1
        x0, y0, x1, y1 = region
        return img[y0:y1, x0:x1]


class Tiers(Rec):
    def recommend(self, *a, **kw):
        card = super().recommend(*a, **kw)
        for c, tier in zip(card["cards"], ("strong", "good", "average", "weak")):
            c["tier"] = tier if c["augment_id"] else "not read"
        return card


class Panel:
    """What is on the screen, from the messages the loop posts."""

    def __init__(self):
        self.up, self.labels = None, []

    def post(self, kind, *a):
        if kind == "show":
            self.up, self.labels = a[0], a[0]["labels"]
        elif kind == "hide":
            self.up, self.labels = None, []
        elif kind == "labels":
            self.labels = a[0]

    @property
    def words(self):
        return [x["text"] for x in self.labels]


FOUR = ["Pick · strong", "good", "average", "weak"]


def _game(tmp_path, offer=("1", "2", "3", "4"), left=0):
    g = type("Game", (), {})()
    g.clock, g.screen, g.mouse, g.panel, g.rec = Clock(), LabelScreen(), Mouse(), Panel(), Tiers()
    g.win, g.front = Window(1, left, 0, 1920, 1080), True
    g.loop = LiveLoop(g.rec, AugmentMatcher(NAMES), GrayReader(), L.DEFAULT, tmp_path / "layout.json",
                      GameLog(tmp_path), post=g.panel.post, echo=lambda s: None, feed=Feed(g.clock), grabber=g.screen,
                      window_fn=lambda: g.win, foreground_fn=lambda w: g.front, mouse=g.mouse, clock=g.clock)
    g.screen.offer = offer
    g.run = lambda s: _run(g.loop, g.clock, round(g.clock.t + s, 2))
    g.run(1)
    return g


def test_labels_come_with_the_offer_panel(tmp_path):
    g = _game(tmp_path, left=100)
    assert g.panel.words == FOUR and [x["pick"] for x in g.panel.labels] == [True, False, False, False]
    x0, y0, x1, y1 = L.DEFAULT.label_boxes(1920, 1080, 4)[2]
    assert g.panel.labels[2]["box"] == (x0 + 100, y0, x1 + 100, y1)                     # on the screen, not the window
    g.win = Window(1, 0, 50, 1920, 1080)                                                # the game window moved
    g.run(0.4)
    assert g.panel.labels[2]["box"] == (x0, y0 + 50, x1, y1 + 50)


def test_a_card_that_turns_over_loses_its_tier_at_once(tmp_path):
    g = _game(tmp_path)
    g.screen.offer = (None, "2", "3", "4")                       # the reroll button was pressed: no title right now
    g.loop.tick()
    assert g.panel.words == ["not read", "good", "average", "weak"]
    assert g.panel.up["cards"][0]["augment_id"] == "1"           # the panel itself still knows the old card
    g.screen.offer = ("5", "2", "3", "4")
    g.loop.tick()
    assert g.panel.up["cards"][0]["augment_id"] == "5"
    assert g.panel.words == ["strong", "Pick · good", "average", "weak"]


class TextScreen(Screen):
    """Real game look: every title on the same dark background, only the letters differ (here thin strokes)."""

    def grab(self, win, region):
        img = np.full((win.height, win.width, 3), 20, np.uint8)
        for (x0, y0, x1, y1), aid in zip(L.DEFAULT.boxes(win.width, win.height, len(self.offer)), self.offer):
            img[y0 + 15:y0 + 35, x0 + 60:x1 - 60:12] = 230                     # what all titles have in common
            n = int(aid)
            img[y0 + 15:y0 + 35, x0 + 60 + 12 * n + 5:x0 + 60 + 12 * n + 8] = 230                 # one stroke tells
        x0, y0, x1, y1 = region
        return img[y0:y1, x0:x1]


class StrokeReader(GrayReader):
    def read_line(self, img):
        self.calls += 1
        n = [i for i in range(1, 10) if img[20, 60 + 12 * i + 6].min() > 200]
        return (NAMES[str(n[0])], 1.0) if n else ("", 0.0)


@pytest.mark.parametrize("card", range(4))
def test_one_new_title_among_four_is_noticed(tmp_path, card):
    g = _game(tmp_path)
    g.loop.grabber, g.loop.reader = g.screen, g.reader = TextScreen(), StrokeReader()
    g.screen.offer = ("1", "2", "3", "4")
    g.run(0.8)
    before, forced = g.reader.calls, g.loop.last_forced
    g.loop.tick()
    assert g.reader.calls == before or g.loop.last_forced != forced           # a still picture isn't read every time
    g.loop.last_forced = g.clock.t                                            # so the forced read doesn't hide a miss
    offer = ["1", "2", "3", "4"]
    offer[card] = "9"
    g.screen.offer = tuple(offer)
    g.loop.tick()
    assert [c["augment_id"] for c in g.panel.up["cards"]] == offer and g.loop.read_ids == tuple(offer)


def test_titles_are_read_again_after_a_click_and_every_few_seconds(tmp_path):
    g = _game(tmp_path)
    g.loop.last_forced, calls = g.clock.t, g.loop.reader.calls
    g.loop.tick()
    assert g.loop.reader.calls == calls                          # nothing changed on the screen
    g.mouse.click_card(0)
    g.loop.tick()
    g.loop.tick()
    assert g.loop.reader.calls > calls
    calls = g.loop.reader.calls
    g.run(3.5)
    assert g.loop.reader.calls > calls


def test_scores_of_other_cards_never_become_labels(tmp_path):
    g = _game(tmp_path)
    real = g.rec.recommend
    g.rec.recommend = lambda *a, **kw: 1 / 0
    g.loop.on_error = lambda *a: 1 / 0                           # the error can't be written down either
    g.screen.offer = ("9", "2", "3", "4")
    with pytest.raises(ZeroDivisionError):
        g.loop.tick()
    assert g.panel.labels == []
    g.rec.recommend = real
    g.run(1)
    assert g.panel.labels == []                                  # the scores still are those of the old cards


def test_old_labels_are_gone_while_new_cards_are_scored(tmp_path):
    g = _game(tmp_path)
    real, seen = g.rec.recommend, []
    g.rec.recommend = lambda *a, **kw: seen.append(list(g.panel.labels)) or real(*a, **kw)
    g.screen.offer = ("9", "2", "3", "4")
    g.loop.tick()
    assert seen == [[]] and len(g.panel.labels) == 4


def test_cards_gone_means_labels_gone_before_the_panel(tmp_path):
    g = _game(tmp_path)
    g.screen.offer = None
    g.loop.tick()
    assert g.panel.up and g.panel.labels == []                   # the panel waits two seconds, in case they come back
    g.screen.offer = ("1", "2", "3", "4")
    g.loop.tick()
    assert g.panel.words == FOUR


def test_a_click_on_a_card_removes_the_labels(tmp_path):
    g = _game(tmp_path)
    g.mouse.click_card(0)
    g.loop.tick()
    assert g.panel.up is None and g.panel.labels == []
    g.screen.offer = None
    g.rec.after_pick = lambda *a, **kw: {"after_pick": True, "champion": "Ahri", "picked": "x", "panel_plan": ["y"]}
    g.run(3)
    assert g.panel.up["after_pick"] and g.panel.labels == []     # the "Picked" panel has none


def test_labels_go_with_the_game_window_and_come_back(tmp_path):
    g = _game(tmp_path)
    g.front = False
    g.loop.tick()
    assert g.panel.labels == []
    g.front = True
    g.run(4)
    assert g.panel.words == FOUR
    g.win = None
    g.loop.tick()
    assert g.panel.labels == []


def test_a_screen_that_cannot_be_read_removes_the_labels(tmp_path):
    g = _game(tmp_path)

    def broken(win, region):
        raise OSError("no screen")

    g.screen.grab = broken
    with pytest.raises(OSError):
        g.loop.tick()
    assert g.panel.labels == []


def test_stop_removes_panel_and_labels_and_start_brings_them_back(tmp_path):
    import threading

    g = _game(tmp_path)
    stop = threading.Event()                                     # Stop was pressed while a tick put the panel up
    run_loop(g.loop, stop, paused=lambda: stop.set() or True)
    assert g.panel.up is None and g.panel.labels == []
    g.run(4)
    assert g.panel.words == FOUR


def test_label_setting(tmp_path):
    g = _game(tmp_path)
    g.loop.card_labels = False
    g.loop.tick()
    assert g.panel.up and g.panel.labels == []
    g.loop.card_labels = True
    g.loop.tick()
    assert g.panel.words == FOUR


def test_unread_cards_and_a_failed_score_show_no_tier(tmp_path):
    g = _game(tmp_path, offer=("1", None, "3", "4"))
    assert g.panel.words[1] == "not read"
    g.rec.locale, g.rec.recommend = "en_us", lambda *a, **kw: 1 / 0
    g.loop.relocalize()
    g.run(1)
    assert g.panel.words == ["no data", "not read", "no data", "no data"]


# --- the windows (Windows only; here with a fake Tk and a fake user32) ---

class User32:
    def __init__(self, keeps=True):
        self.style, self.shown, self.keeps = {}, {}, keeps

    def functions(self):
        def set_(hwnd, _, style):
            if self.keeps:
                self.style[hwnd] = style
        return self, lambda hwnd, _: self.style.get(hwnd, 0), set_

    def ShowWindow(self, hwnd, cmd):
        assert cmd == overlay.SW_HIDE
        self.shown.pop(hwnd, None)

    def SetWindowPos(self, hwnd, after, x, y, w, h, flags):
        assert flags & overlay.SWP_NOACTIVATE
        self.shown[hwnd] = (after, x, y, w, h)


class FakeTk:
    handles = 0

    class Toplevel:
        def __init__(self):
            FakeTk.handles += 1
            self.hwnd = FakeTk.handles

        def wm_frame(self):
            return hex(self.hwnd)

        def __getattr__(self, name):
            return lambda *a, **kw: None

    class Label:
        def __init__(self, top, **kw):
            self.kw = kw

        def pack(self, **kw):
            pass

        def configure(self, **kw):
            self.kw.update(kw)


def _windows(monkeypatch, **kw):
    user32 = User32(**kw)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(overlay, "_user32", user32.functions)
    return user32, overlay.CardLabels(FakeTk)


LABELS = [{"text": "Pick · strong", "tier": "strong", "pick": True, "box": (10, 20, 210, 55)},
          {"text": "weak", "tier": "weak", "pick": False, "box": (400, 20, 600, 55)}]


def test_label_windows_let_clicks_through_and_never_take_focus(monkeypatch):
    user32, windows = _windows(monkeypatch)
    windows.show(LABELS, below=99)
    assert list(user32.shown.values()) == [(99, 10, 20, 200, 35), (99, 400, 20, 200, 35)]
    for hwnd in user32.shown:
        for bit in (overlay.WS_EX_TRANSPARENT, overlay.WS_EX_LAYERED, overlay.WS_EX_NOACTIVATE):
            assert user32.style[hwnd] & bit
    best, other = (lbl.kw["bg"] for _, lbl, _ in windows.slots[:2])
    assert best == overlay.VERDICT_COLOR["best"] != other
    windows.show(LABELS[:1])
    assert len(user32.shown) == 1
    windows.hide()
    assert user32.shown == {}


def test_no_labels_when_windows_does_not_let_clicks_through(monkeypatch):
    user32, windows = _windows(monkeypatch, keeps=False)
    windows.show(LABELS)
    assert user32.shown == {}
    user32, windows = _windows(monkeypatch)
    user32.style.clear()                                         # something reset the styles: set again before showing
    windows.show(LABELS)
    assert all(user32.style[h] & overlay.WS_EX_TRANSPARENT for h in user32.shown) and len(user32.shown) == 2


def test_a_label_that_fails_does_not_stop_the_panel(monkeypatch):
    user32, windows = _windows(monkeypatch)
    ov = overlay.Overlay.__new__(overlay.Overlay)
    ov.labels, ov._up, ov._hwnd = windows, True, 99
    ov._show_labels(LABELS)
    assert len(user32.shown) == 2
    ov._show_labels([LABELS[0], {"text": "broken"}])
    assert user32.shown == {}                                    # none left, and no error for the message loop


def test_labels_for_all_cards_or_none(monkeypatch):
    make, made = overlay.CardLabels._make, []

    def third_fails(self):
        made.append(1)
        if len(made) == 3:
            raise RuntimeError("no more windows")
        return make(self)

    monkeypatch.setattr(overlay.CardLabels, "_make", third_fails)
    _, windows = _windows(monkeypatch)
    assert windows.slots == []


def test_right_click_hides_the_labels_too():
    shown = []
    ov = overlay.Overlay.__new__(overlay.Overlay)
    ov.labels = type("Labels", (), {"show": lambda self, labels, below=None: shown.append(labels),
                                    "hide": lambda self: shown.append("hidden")})()
    ov._hwnd, ov.root = None, type("Root", (), {"__getattr__": lambda self, n: lambda *a, **kw: None})()
    ov._reveal(0, 0, 10, 10)
    ov._show_labels(LABELS)
    ov._hide()                                                   # right-click on the panel
    ov._show_labels(LABELS)                                      # the loop doesn't know, and changes a label
    assert shown == [LABELS, "hidden", []]


def test_the_offer_panel_has_tier_words_and_no_scores():
    """Riot: "Products cannot display win rates for Augments". Drawn without a window."""
    from types import SimpleNamespace

    from hexplan.live.overlay import Overlay

    panel, texts = Overlay.__new__(Overlay), []
    panel.frame = SimpleNamespace(winfo_children=list)
    panel._placement, panel._finish, panel._credit = lambda *a: (0, 300), lambda *a: None, lambda *a: None
    panel._label = lambda text, **kw: texts.append(text)
    cards = [{"augment_id": str(i), "name": f"Card {i}", "score": score, "tier": word}
             for i, (score, word) in enumerate(((3.5, "strong"), (-1.1, "weak")))]
    panel._show({"champion": "Ashe", "round": 2, "cards": cards, "pick": "0", "show_numbers": True}, None)
    assert "1  Card 0  ·  strong" in texts and "2  Card 1  ·  weak" in texts
    assert not any(x in t for t in texts for x in ("3.5", "1.1", "win-rate"))
