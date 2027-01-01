"""A whole simulated game through LiveLoop: feed, screen, clicks and clock are fakes. Checks that offers are shown,
a reroll keeps the round, a click + close records the pick, held augments carry into the next offer, the panel
hides and comes back, and the log tells the story."""

import json
import threading
from collections import deque

import numpy as np
import pytest

pytest.importorskip("rapidfuzz")
pytest.importorskip("cv2")

from hexplan.live import layout as L
from hexplan.live.capture import Window
from hexplan.live.match import AugmentMatcher
from hexplan.live.report import games, report
from hexplan.live.runner import GameLog, LiveLoop, run_loop
from hexplan.static import StaticData

NAMES = {"1": "Blunt Force", "2": "Mind to Matter", "3": "Leg Day", "4": "Transmute: Gold", "5": "Eureka",
         "6": "Mystic Punch", "7": "Infinite Recursion", "8": "Typhoon", "9": "Witchcap"}
LEVEL = {a: 4 * (i + 1) for i, a in enumerate(NAMES)}            # dark background level that encodes each title
W, H = 1920, 1080
WIN = Window(1, 0, 0, W, H)
STATIC = StaticData(champions={"103": "Ahri", "86": "Garen"},
                    champion_info={"103": {"ddragon_id": "Ahri"}, "86": {"ddragon_id": "Garen"}},
                    champion_names={"zh_my": {"103": "阿狸"}})


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


class Screen:
    """Paints the current offer's title boxes with gray levels; GrayReader turns them back into names."""

    def __init__(self):
        self.offer: tuple | None = None

    def grab(self, win, region):
        frame = np.zeros((win.height, win.width, 3), np.uint8)
        if self.offer:
            for (x0, y0, x1, y1), aid in zip(L.DEFAULT.boxes(win.width, win.height, len(self.offer)), self.offer):
                frame[y0:y1, x0:x1] = LEVEL[aid]
                mid = (y0 + y1) // 2
                frame[mid - 2:mid + 2, x0 + 20:x1 - 20] = 255         # bright "text"
        else:
            frame[:] = 90                                             # gameplay: mid-grey scene
        x0, y0, x1, y1 = region
        return frame[y0:y1, x0:x1]


class GrayReader:
    def __init__(self):
        self.calls = 0

    def read_line(self, img):
        self.calls += 1
        level = int(np.median(img))
        name = next((NAMES[a] for a, lv in LEVEL.items() if lv == level), "")
        return name, 1.0 if name else 0.0

    def detect(self, img):
        return []


def test_title_check_skips_ocr_on_gameplay_frames(tmp_path):
    clock, screen = Clock(), Screen()
    reader = GrayReader()
    loop = LiveLoop(Rec(), AugmentMatcher(NAMES), reader, L.DEFAULT, tmp_path / "layout.json", GameLog(tmp_path),
                    echo=lambda s: None, feed=Feed(clock), grabber=screen, window_fn=lambda: WIN,
                    foreground_fn=lambda w: True, clock=clock)
    for i in range(30):                                      # ~10 s of changing gameplay
        screen.grab = (lambda lv: (lambda win, region: np.full((region[3] - region[1], region[2] - region[0], 3),
                                                               lv, np.uint8)))(60 + i)
        loop.tick()
        clock.t = round(clock.t + 0.35, 2)
    assert reader.calls <= 4 * 7                             # only the forced reads, about every 3 s


class Feed:
    def __init__(self, clock):
        self.clock, self.level, self.result = clock, 3, None

    def fetch(self):
        events = [{"EventName": "GameStart"}] + ([{"EventName": "GameEnd", "Result": self.result}]
                                                  if self.result else [])
        return {"activePlayer": {"riotId": "Me#1", "level": self.level, "abilities": {}},
                "allPlayers": [{"riotId": "Me#1", "championName": "阿狸",
                                "rawChampionName": "game_character_displayname_Ahri", "team": "ORDER",
                                "items": []}],
                "events": {"Events": events}, "gameData": {"gameMode": "KIWI", "gameTime": 20 + self.clock.t}}


class Mouse:
    def __init__(self):
        self.clicks = deque()
        self.active = threading.Event()

    def click_card(self, index, count=4):
        x0, y0, x1, y1 = L.DEFAULT.boxes(W, H, count)[index]
        self.clicks.append((0.0, (x0 + x1) // 2, int(0.55 * H)))

    def take(self):
        out = list(self.clicks)
        self.clicks.clear()
        return out


class Rec:
    """Stands in for Recommender: picks the lowest id, names in English."""

    def __init__(self):
        self.static, self.locale, self.calls = STATIC, "en_us", []

    def locale_from_champions(self, shown):
        name = shown[0][1]
        self.locale = "zh_my" if name == "阿狸" else "en_us"
        return self.locale

    def champion_display(self, cid):
        return "阿狸" if self.locale == "zh_my" else "Ahri"

    def prepare(self, cid):
        pass

    def display_name(self, aid):
        return NAMES.get(aid, "?")

    def detect_locale(self, reads):
        return self.locale

    def shop(self, cid, items=None, held=None, enemies=None, stat_bonus=False):
        return None                                  # no item panel unless a test sets one

    def recommend(self, cid, offered, rnd, items=None, held=None, round_estimated=False, enemies=None):
        self.calls.append({"offered": offered, "round": rnd, "held": list(held or [])})
        known = [a for a in offered if a]
        pick = min(known, key=int)
        cards = [{"augment_id": a, "name": NAMES.get(a, "?"), "score": 1.0, "tier": "good", "hints": []}
                 for a in offered]
        return {"champion": "Ahri", "round": rnd, "round_estimated": round_estimated, "patch": "16.24",
                "cards": cards, "best": pick, "tie_break": None, "pick": pick, "plan": [], "reason": "test",
                "held": [NAMES[h] for h in held or []]}


def _run(loop, clock, until, step=0.35):
    while clock.t < until:
        loop.tick()
        clock.t = round(clock.t + step, 2)


def test_whole_game(tmp_path):
    clock, screen, mouse, rec = Clock(), Screen(), Mouse(), Rec()
    feed = Feed(clock)
    posts, echoes = [], []
    log = GameLog(tmp_path)
    loop = LiveLoop(rec, AugmentMatcher(NAMES), GrayReader(), L.DEFAULT, tmp_path / "layout.json", log,
                    post=lambda *m: posts.append(m[0]), echo=echoes.append, feed=feed, grabber=screen,
                    window_fn=lambda: WIN, foreground_fn=lambda w: True, mouse=mouse, clock=clock)

    _run(loop, clock, 2)                                     # in game, no offer
    assert rec.locale == "zh_my" and not posts

    screen.offer = ("1", "2", "3", "4")                      # round 1
    _run(loop, clock, 4)
    assert posts == ["show"] and rec.calls[-1]["round"] == 1 and mouse.active.is_set()
    mouse.click_card(2)                                      # reroll button under card 3 ...
    _run(loop, clock, 4.4)
    assert posts[-1] == "hide"
    screen.offer = ("1", "2", "5", "4")                      # ... card 3 changed: a reroll, panel back
    _run(loop, clock, 6)
    assert posts[-1] == "show" and rec.calls[-1]["round"] == 1 and len(rec.calls) == 2
    mouse.click_card(1)                                      # pick card 2
    _run(loop, clock, 6.8)
    screen.offer = None
    _run(loop, clock, 10)
    assert loop.session.held == ["2"] and not mouse.active.is_set()

    feed.level = 7
    screen.offer = ("6", "7", "8", "9")                      # round 2: held augment passed on
    _run(loop, clock, 12)
    assert rec.calls[-1] == {"offered": ["6", "7", "8", "9"], "round": 2, "held": ["2"]}
    mouse.click_card(0)
    mouse.click_card(3)                                      # the last click before the offer closes counts
    _run(loop, clock, 12.5)
    screen.offer = None
    _run(loop, clock, 16)
    assert loop.session.held == ["2", "9"]

    feed.result = "Win"
    _run(loop, clock, 18)
    events = [json.loads(l) for l in (tmp_path / "log.jsonl").read_text(encoding="utf-8").splitlines()]
    kinds = [e["event"] for e in events]
    assert kinds == ["game_start", "offer", "offer", "pick", "offer", "pick", "game_end"]
    picks = [e for e in events if e["event"] == "pick"]
    assert [p["picked"] for p in picks] == ["2", "9"]
    assert [p["followed"] for p in picks] == [False, False]   # the fake recommends the lowest id
    assert events[-1]["held"] == ["2", "9"] and events[-1]["result"] == "Win"
    assert any("Picked: Mind to Matter" in e for e in echoes)

    g = games(tmp_path / "log.jsonl")
    assert len(g) == 1 and g[0]["result"] == "Win" and len(g[0]["picks"]) == 2
    text = report(tmp_path / "log.jsonl")
    assert "1 games logged (1 finished, 1 won)" in text and "Followed the recommendation in 0 of 2" in text


def test_stray_click_hides_then_panel_returns(tmp_path):
    clock, screen, mouse, rec = Clock(), Screen(), Mouse(), Rec()
    posts = []
    loop = LiveLoop(rec, AugmentMatcher(NAMES), GrayReader(), L.DEFAULT, tmp_path / "layout.json", GameLog(tmp_path),
                    post=lambda *m: posts.append(m[0]), echo=lambda s: None, feed=Feed(clock), grabber=screen,
                    window_fn=lambda: WIN, foreground_fn=lambda w: True, mouse=mouse, clock=clock)
    screen.offer = ("1", "2", "3", "4")
    _run(loop, clock, 1)
    mouse.click_card(0)
    _run(loop, clock, 1.5)
    assert posts[-1] == "hide"
    _run(loop, clock, 5)                                     # still up: the click wasn't a pick
    assert posts[-1] == "show"


def test_game_window_in_background_hides_panel(tmp_path):
    clock, screen, rec = Clock(), Screen(), Rec()
    posts = []
    front = {"yes": True}
    loop = LiveLoop(rec, AugmentMatcher(NAMES), GrayReader(), L.DEFAULT, tmp_path / "layout.json", GameLog(tmp_path),
                    post=lambda *m: posts.append(m[0]), echo=lambda s: None, feed=Feed(clock), grabber=screen,
                    window_fn=lambda: WIN, foreground_fn=lambda w: front["yes"], mouse=None, clock=clock)
    screen.offer = ("1", "2", "3", "4")
    _run(loop, clock, 1)
    front["yes"] = False
    _run(loop, clock, 2)
    assert posts == ["show", "hide"]


def _mouse_loop(tmp_path, **kw):
    clock, screen, mouse = Clock(), Screen(), Mouse()
    game = {"win": WIN, "front": True}
    loop = LiveLoop(Rec(), AugmentMatcher(NAMES), GrayReader(), L.DEFAULT, tmp_path / "layout.json", GameLog(tmp_path),
                    echo=lambda s: None, grabber=screen, window_fn=lambda: game["win"],
                    foreground_fn=lambda w: game["front"], mouse=mouse, clock=clock, **{"feed": Feed(clock), **kw})
    screen.offer = ("1", "2", "3", "4")
    _run(loop, clock, 2)
    assert mouse.active.is_set()
    return loop, clock, screen, mouse, game


def test_a_card_clicked_just_before_minimizing_is_the_pick(tmp_path):
    loop, clock, screen, mouse, game = _mouse_loop(tmp_path)
    mouse.click_card(2)
    game["win"] = None                                       # minimized: no window to map the click to yet
    _run(loop, clock, 10)
    game["win"], screen.offer = WIN, None
    _run(loop, clock, 14)
    assert loop.session.held == ["3"]


def test_a_new_game_starts_without_clicks_from_the_last_one(tmp_path):
    loop, clock, screen, mouse, game = _mouse_loop(tmp_path)
    mouse.click_card(2)
    game["win"] = None                                       # the game closes with the offer up
    _run(loop, clock, 30)
    screen.offer = None
    loop.feed = Feed(Clock())                                # the next one starts: game time is low again
    _run(loop, clock, 32)
    assert not mouse.active.is_set() and not mouse.clicks
    game["win"] = WIN
    _run(loop, clock, 36)
    assert not mouse.active.is_set() and loop.session.held == []


def test_the_first_click_back_in_the_game_counts(tmp_path):
    loop, clock, screen, mouse, game = _mouse_loop(tmp_path)
    game["front"] = False
    _run(loop, clock, 30)
    assert mouse.active.is_set()                             # the watcher waits for the game to be in front
    game["front"] = True
    mouse.click_card(1)                                      # before the cards are read again
    screen.offer = None
    _run(loop, clock, 34)
    assert loop.session.held == ["2"]


def test_a_card_clicked_just_before_switching_away_is_the_pick(tmp_path):
    loop, clock, screen, mouse, game = _mouse_loop(tmp_path)
    mouse.click_card(2)                                      # made in the game, not handled yet ...
    game["front"] = False                                    # ... when the player switches away
    _run(loop, clock, 10)
    game["front"], screen.offer = True, None
    _run(loop, clock, 14)
    assert loop.session.held == ["3"]


def test_clicks_are_not_read_after_the_game_ends_or_the_helper_stops(tmp_path):
    loop, clock, screen, mouse, _ = _mouse_loop(tmp_path)
    loop.feed.result = "Win"                                 # the game ends with the cards still up
    _run(loop, clock, 4)
    assert not mouse.active.is_set()

    mouse.active.set()                                       # Stop pressed while a tick was turning it on
    stop = threading.Event()
    t = threading.Thread(target=run_loop, args=(loop, stop), kwargs={"paused": lambda: True})
    t.start()
    stop.wait(0.2)
    stop.set()
    t.join(2)
    assert not mouse.active.is_set()


def test_a_click_before_stop_is_not_a_pick_after_start(tmp_path):
    loop, clock, screen, mouse, _ = _mouse_loop(tmp_path)
    mouse.click_card(1)                                      # a stray click: the cards stay
    _run(loop, clock, 4)
    loop.stop_mouse()                                        # Stop; the real pick is not seen
    screen.offer = None
    _run(loop, clock, 10)                                    # Start
    assert loop.session.held == [] and loop.session.unknown_picks == 1


def test_clicks_stop_when_the_api_goes_away_and_the_cards_close(tmp_path):
    loop, clock, screen, mouse, _ = _mouse_loop(tmp_path)
    loop.feed.fetch = lambda: None
    screen.offer = None
    _run(loop, clock, 6)
    assert not mouse.active.is_set()


def test_mouse_watcher_reads_nothing_outside_the_game(monkeypatch):
    from hexplan.live import mouse as M

    # (game in front, button down) at each poll
    polls = deque([(True, 0), (True, 1), (True, 0),          # a click in the game
                   (False, 1), (False, 0), (False, 1),       # clicks elsewhere, the last one held ...
                   (True, 1), (True, 0),                     # ... while the game comes to the front
                   (True, 1), (True, 0)])                    # another click in the game
    read = []

    class KeyState:
        def __call__(self, button):
            in_front, down = polls.popleft()
            read.append(in_front)
            if not polls:
                watcher.stop()
            return -0x8000 if down else 0

    class User32:
        GetAsyncKeyState = KeyState()

        def GetSystemMetrics(self, i):
            return 0

        def GetCursorPos(self, pt):
            return 1

    def in_front():
        if not polls[0][0]:
            polls.popleft()
            return False
        return True

    monkeypatch.setattr(M.sys, "platform", "linux")          # no polling thread: _run is called here
    monkeypatch.setattr(M.ctypes, "windll", type("W", (), {"user32": User32()})(), raising=False)
    watcher = M.MouseWatcher(in_front=in_front)
    watcher.active.set()
    watcher._run()
    assert read == [True] * 7 and len(watcher.take()) == 2


def test_feed_and_scoring_errors_do_not_stop_card_reading(tmp_path):
    clock, screen = Clock(), Screen()
    errors, posts = [], []

    class BadFeed:
        def fetch(self):
            return {"activePlayer": {"riotId": "x"}, "allPlayers": "not a list"}   # parse() will fail

    class BadRec(Rec):
        def recommend(self, *a, **k):
            raise ValueError("broken data")

    loop = LiveLoop(BadRec(), AugmentMatcher(NAMES), GrayReader(), L.DEFAULT, tmp_path / "layout.json",
                    GameLog(tmp_path), post=lambda *m: posts.append(m), echo=lambda s: None, feed=BadFeed(),
                    grabber=screen, window_fn=lambda: WIN, foreground_fn=lambda w: True, clock=clock,
                    on_error=lambda where, tb: errors.append(where))
    screen.offer = ("1", "2", "3", "4")
    _run(loop, clock, 2)
    assert "feed" in errors and "recommend" in errors
    shown = [m for m in posts if m[0] == "show"]
    assert shown and [c["name"] for c in shown[0][1]["cards"]] == ["Blunt Force", "Mind to Matter", "Leg Day",
                                                                   "Transmute: Gold"]


def test_picked_panel_comes_back_after_another_window(tmp_path):
    clock, screen, mouse, rec = Clock(), Screen(), Mouse(), Rec()
    up, front = [None], {"yes": True}
    rec.after_pick = lambda cid, aid, items=None, enemies=None: {"after_pick": True, "lang": rec.locale,
                                                                 "panel_plan": ["Items (AP): x"]}
    loop = LiveLoop(rec, AugmentMatcher(NAMES), GrayReader(), L.DEFAULT, tmp_path / "layout.json", GameLog(tmp_path),
                    post=lambda *m: up.__setitem__(0, m[1] if m[0] == "show" else None), echo=lambda s: None,
                    feed=Feed(clock), grabber=screen, window_fn=lambda: WIN, foreground_fn=lambda w: front["yes"],
                    mouse=mouse, clock=clock)
    loop.item_panel = False
    screen.offer = ("1", "2", "3", "4")
    _run(loop, clock, 1)
    mouse.click_card(1)
    _run(loop, clock, 1.4)
    screen.offer = None
    while not (up[0] and up[0].get("after_pick")):
        _run(loop, clock, clock.t + 0.35)
    ends = loop.after_until
    front["yes"] = False
    _run(loop, clock, clock.t + 1)
    assert up[0] is None
    rec.locale = "en_us"                                         # the language setting was changed there
    loop.relocalize()
    front["yes"] = True
    _run(loop, clock, clock.t + 1)
    assert up[0]["after_pick"] and up[0]["lang"] == "en_us" and loop.after_until == ends
    _run(loop, clock, ends + 1)
    assert up[0] is None


def test_reopened_offer_undoes_the_pick_and_after_pick_panel_times_out(tmp_path):
    clock, screen, mouse, rec = Clock(), Screen(), Mouse(), Rec()
    shown = []
    rec.after_pick = lambda cid, aid, items=None, enemies=None: {"after_pick": True, "lang": "en", "champion": "Ahri",
                                                    "picked": NAMES[aid], "panel_plan": ["Items (AP): x"]}
    log = GameLog(tmp_path)
    loop = LiveLoop(rec, AugmentMatcher(NAMES), GrayReader(), L.DEFAULT, tmp_path / "layout.json", log,
                    post=lambda *m: shown.append((m[0], (m[1] if len(m) > 1 else {}).get("after_pick"))),
                    echo=lambda s: None, feed=Feed(clock), grabber=screen, window_fn=lambda: WIN,
                    foreground_fn=lambda w: True, mouse=mouse, clock=clock)
    screen.offer = ("1", "2", "3")
    _run(loop, clock, 2)
    mouse.click_card(1, count=3)
    _run(loop, clock, 2.4)
    screen.offer = None
    _run(loop, clock, 6)
    assert loop.session.held == ["2"] and ("show", True) in shown          # "Picked: Mind to Matter" panel
    _run(loop, clock, 16)
    assert shown[-1] == ("hide", None)                                     # gone after AFTER_PICK_S
    screen.offer = ("1", "2", "3")                                         # the same cards again
    _run(loop, clock, 18)
    assert loop.session.held == [] and shown[-1] == ("show", None)
    kinds = [json.loads(l)["event"] for l in (tmp_path / "log.jsonl").read_text(encoding="utf-8").splitlines()]
    assert kinds.count("reopened") == 1
    g = games(tmp_path / "log.jsonl")
    assert g[0]["picks"] == []                                             # the pick was undone in the report too


def test_item_panel_while_you_can_buy(tmp_path):
    """ARAM: you buy at the start and while dead. The item panel shows then (with the enemy team from the feed),
    stays a few seconds after respawning, hides after that, and gives way to an augment offer."""
    from hexplan.live.runner import SHOP_AFTER_RESPAWN_S

    clock, screen, rec = Clock(), Screen(), Rec()
    feed = Feed(clock)
    feed.dead, feed.start = False, 100.0                     # joined after the first minute
    base_fetch = feed.fetch

    def fetch():
        d = base_fetch()
        d["gameData"]["gameTime"] = feed.start + clock.t
        d["allPlayers"][0]["isDead"] = feed.dead
        d["allPlayers"].append({"riotId": "Foe#1", "championName": "Garen", "team": "CHAOS",
                                "rawChampionName": "game_character_displayname_Garen", "items": [], "isDead": False})
        return d

    feed.fetch = fetch
    calls, posts = [], []
    rec.shop = lambda cid, items=None, held=None, enemies=None, stat_bonus=False: (calls.append(enemies) or
                                                                 {"shop": True, "lang": "en", "champion": "Ahri",
                                                                  "panel_plan": ["Items (AP): x"], "plan": ["x"]})
    loop = LiveLoop(rec, AugmentMatcher(NAMES), GrayReader(), L.DEFAULT, tmp_path / "layout.json",
                    GameLog(tmp_path), post=lambda *m: posts.append((m[0], (m[1] if len(m) > 1 else {}).get("shop"))),
                    echo=lambda s: None, feed=feed, grabber=screen, window_fn=lambda: WIN,
                    foreground_fn=lambda w: True, clock=clock)
    _run(loop, clock, 3)
    assert posts == []                                       # alive, after the start: can't buy
    feed.dead = True
    _run(loop, clock, 6)
    assert posts == [("show", True)] and calls[-1] == [("86", [])]       # once, with the enemy team
    feed.dead = False
    _run(loop, clock, 6 + SHOP_AFTER_RESPAWN_S - 2)
    assert posts[-1] == ("show", True)                        # still in the fountain
    _run(loop, clock, 6 + SHOP_AFTER_RESPAWN_S + 2)
    assert posts[-1] == ("hide", None)
    feed.dead = True
    _run(loop, clock, 24)
    assert posts[-1] == ("show", True)
    n = len(calls)
    loop.show_numbers = True                                   # the setting changes the panel's text: drawn again
    _run(loop, clock, 24.5)
    assert rec.show_numbers and len(calls) == n + 1
    screen.offer = ("1", "2", "3", "4")                        # an offer while dead takes the panel
    _run(loop, clock, 26)
    assert posts[-1] == ("show", None)


def test_item_panel_goes_when_the_game_stops_answering(tmp_path):
    clock, rec, posts = Clock(), Rec(), []
    feed = Feed(clock)
    answer, up, dead = feed.fetch, {"yes": True}, {"yes": True}

    def fetch():
        d = answer()
        d["gameData"]["gameTime"] = 300 + clock.t
        d["allPlayers"][0]["isDead"] = dead["yes"]
        return d if up["yes"] else None

    feed.fetch = fetch
    rec.shop = lambda *a, **k: {"shop": True, "lang": "en", "champion": "Ahri", "panel_plan": ["x"], "plan": ["x"]}
    loop = LiveLoop(rec, AugmentMatcher(NAMES), GrayReader(), L.DEFAULT, tmp_path / "layout.json", GameLog(tmp_path),
                    post=lambda *m: posts.append(m[0]), echo=lambda s: None, feed=feed, grabber=Screen(),
                    window_fn=lambda: WIN, foreground_fn=lambda w: True, clock=clock)
    _run(loop, clock, 5)
    up["yes"] = False
    _run(loop, clock, 9)
    assert posts == ["show"]                                  # a short gap doesn't matter
    _run(loop, clock, 20)
    assert posts == ["show", "hide"]
    up["yes"] = True
    _run(loop, clock, 23)
    assert posts == ["show", "hide", "show"]
    up["yes"] = False
    _run(loop, clock, 60)
    up["yes"], dead["yes"] = True, False                       # respawned some time in between: not in the fountain now
    _run(loop, clock, 63)
    assert posts == ["show", "hide", "show", "hide"]


def test_language_change_redraws_the_offer_panel_once_without_logging_it_again(tmp_path):
    clock, screen, rec = Clock(), Screen(), Rec()
    posts = []
    loop = LiveLoop(rec, AugmentMatcher(NAMES), GrayReader(), L.DEFAULT, tmp_path / "layout.json", GameLog(tmp_path),
                    post=lambda *m: posts.append(m[0]), echo=lambda s: None, feed=Feed(clock), grabber=screen,
                    window_fn=lambda: WIN, foreground_fn=lambda w: True, mouse=Mouse(), clock=clock)
    screen.offer = ("1", "2", "3", "4")
    _run(loop, clock, 2)
    assert posts == ["show"] and len(rec.calls) == 1
    loop.relocalize()                                        # the app's language box changed
    _run(loop, clock, 3)
    assert posts == ["show", "show"] and len(rec.calls) == 2   # drawn again, once
    _run(loop, clock, 5)
    assert posts == ["show", "show"]
    offers = [l for l in (tmp_path / "log.jsonl").read_text(encoding="utf-8").splitlines() if '"offer"' in l]
    assert len(offers) == 1


@pytest.mark.parametrize("client", ["en_us", "zh_my", "zh_tw"])
def test_client_language_when_the_own_champion_has_one_name_in_two_languages(tmp_path, client):
    from hexplan.live.engine import Recommender

    shown = {"en_us": ["Ashe", "Garen"], "zh_my": ["艾希", "盖伦"], "zh_tw": ["艾希", "蓋倫"]}
    rec = Recommender.__new__(Recommender)
    rec.static = StaticData(champions={"22": "Ashe", "86": "Garen"},
                            champion_info={"22": {"ddragon_id": "Ashe"}, "86": {"ddragon_id": "Garen"}},
                            champion_names={loc: dict(zip(("22", "86"), n)) for loc, n in shown.items()})
    rec.client_locale = rec.locale = "en_us"
    rec.forced_locale, rec._ctx = None, {"22": None}
    clock = Clock()
    feed = Feed(clock)
    data = feed.fetch()
    data["allPlayers"] = [{"riotId": f"{who}#1", "championName": name, "rawChampionName": f"displayname_{raw}",
                           "team": team, "items": []}
                          for who, name, raw, team in zip(("Me", "You"), shown[client], ("Ashe", "Garen"),
                                                          ("ORDER", "CHAOS"))]
    feed.fetch = lambda: data
    loop = LiveLoop(rec, AugmentMatcher(NAMES), GrayReader(), L.DEFAULT, tmp_path / "layout.json", GameLog(tmp_path),
                    echo=lambda s: None, feed=feed, grabber=Screen(), window_fn=lambda: None, clock=clock)
    loop.tick()
    assert rec.locale == client


def test_language_setting_and_client_language_are_kept_apart():
    from hexplan.live.engine import Recommender

    r = Recommender.__new__(Recommender)
    r.client_locale, r.forced_locale, r.locale = "zh_my", None, "zh_my"
    assert r.set_forced_locale("en_us") == "en_us"           # the setting wins
    assert r.set_forced_locale(None) == "zh_my"              # Auto: back to the client's language


def test_stop_in_one_game_and_start_in_a_later_one(tmp_path):
    clock, screen, mouse, rec = Clock(), Screen(), Mouse(), Rec()
    feed, start = Feed(clock), {"at": 0.0}
    answer = feed.fetch

    def fetch():
        d = answer()
        d["gameData"]["gameTime"] = clock.t - start["at"]
        return d

    feed.fetch = fetch
    loop = LiveLoop(rec, AugmentMatcher(NAMES), GrayReader(), L.DEFAULT, tmp_path / "layout.json", GameLog(tmp_path),
                    echo=lambda s: None, feed=feed, grabber=screen, window_fn=lambda: WIN,
                    foreground_fn=lambda w: True, mouse=mouse, clock=clock)
    screen.offer = ("1", "2", "3", "4")
    _run(loop, clock, 2)
    mouse.click_card(1)
    _run(loop, clock, 2.8)
    screen.offer = None
    _run(loop, clock, 10)
    assert loop.session.held == ["2"]
    clock.t = 400.0                                            # stopped and started again in the same game
    _run(loop, clock, 405)
    assert loop.session.held == ["2"]
    clock.t, start["at"] = 2000.0, 1000.0                      # stopped; the next game is already at 1000 s
    _run(loop, clock, 2005)
    assert loop.session.held == [] and loop.session.joined_late
    events = [json.loads(l)["event"] for l in (tmp_path / "log.jsonl").read_text(encoding="utf-8").splitlines()]
    assert events.count("game_start") == 2
