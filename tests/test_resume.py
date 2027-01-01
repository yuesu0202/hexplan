"""hexplan closed and started again in the middle of a game: its logged picks come back, but only for the same game."""

import json
from datetime import datetime, timedelta

import pytest

pytest.importorskip("rapidfuzz")
pytest.importorskip("cv2")

from test_live_loop import WIN, Clock, Feed, GrayReader, Mouse, NAMES, Rec, Screen, _run

from hexplan.live import layout as L
from hexplan.live.match import AugmentMatcher
from hexplan.live.report import games
from hexplan.live.runner import GameLog, LiveLoop
from hexplan.live.session import Offer

START = datetime(2027, 1, 1, 20, 0, 0)


class Game:
    """One game on one computer; start() is hexplan being started (again)."""

    def __init__(self, folder):
        self.folder, self.clock, self.screen, self.enemy = folder, Clock(), Screen(), "Garen"
        self.feed, self.began = Feed(self.clock), 0.0
        answer = self.feed.fetch

        def fetch():
            d = answer()
            d["allPlayers"].append({"riotId": "Someone#1", "championName": self.enemy, "team": "CHAOS", "items": []})
            d["gameData"]["gameTime"] = self.clock.t - self.began
            return d

        self.feed.fetch = fetch
        self.start()

    def start(self):
        self.mouse, self.said, log = Mouse(), [], GameLog(self.folder)
        log.now = lambda: START + timedelta(seconds=self.clock.t)
        self.loop = LiveLoop(Rec(), AugmentMatcher(NAMES), GrayReader(), L.DEFAULT, self.folder / "layout.json", log,
                             echo=self.said.append, feed=self.feed, grabber=self.screen, window_fn=lambda: WIN,
                             foreground_fn=lambda w: True, mouse=self.mouse, clock=self.clock)

    def run(self, seconds):
        _run(self.loop, self.clock, self.clock.t + seconds)

    def offer(self, cards, pick=None, level=3):
        self.feed.level, self.screen.offer = level, cards
        self.run(1.5)
        if pick is not None:
            self.close(pick)

    def close(self, pick):
        self.mouse.click_card(pick)
        self.run(0.4)
        self.screen.offer = None
        self.run(4)

    def restart(self, after=20.0):
        self.clock.t += after
        self.start()
        self.run(1.5)

    @property
    def session(self):
        return self.loop.session

    @property
    def log(self):
        return self.folder / "log.jsonl"


@pytest.fixture
def game(tmp_path):
    g = Game(tmp_path)
    g.run(5)
    g.offer(("1", "2", "3", "4"), pick=1)
    g.clock.t = 300.0
    g.offer(("5", "6", "7", "8"), pick=2, level=7)
    assert g.session.held == ["2", "7"]
    return g


def test_picks_and_round_come_back_after_a_restart(game):
    game.restart()
    assert game.session.held == ["2", "7"] and "picks so far: Mind to Matter, Infinite Recursion" in game.said[0]
    game.clock.t = 600.0
    game.offer(("1", "3", "4", "9"), pick=0, level=11)
    assert game.session.offers[-1].round == 3 and not game.session.offers[-1].estimated
    game.restart()                                                       # and once more
    assert game.session.held == ["2", "7", "1"]
    assert len(games(game.log)) == 1 and len(games(game.log)[0]["picks"]) == 3


def test_an_offer_that_passed_while_closed_counts_and_its_pick_is_not_made_up(game):
    game.feed.level = 15
    game.restart(after=500)
    game.offer(("1", "3", "4", "9"), level=15)
    assert game.session.held == ["2", "7"]
    assert game.session.offers[-1].round == 4 and game.session.offers[-1].estimated


def test_an_offer_that_was_open_goes_on_or_is_closed_without_a_pick(game):
    game.clock.t = 600.0
    game.offer(("1", "3", "4", "9"), level=11)
    game.restart()                                                       # the cards are still there
    assert [o.round for o in game.session.offers] == [1, 2, 3]
    game.close(3)
    assert game.session.held == ["2", "7", "9"]
    game.clock.t = 800.0
    game.offer(("1", "3", "5", "6"), level=15)
    game.screen.offer = None                                             # taken while hexplan was closed
    game.restart()
    game.run(4)
    assert game.session.held == ["2", "7", "9"] and game.session.unknown_picks == 1


def test_cards_rerolled_while_closed_are_still_the_same_offer(game):
    game.clock.t = 600.0
    game.offer(("1", "3", "4", "9"), level=11)
    game.screen.offer = ("1", "3", "5", "6")                             # two of them, or more
    game.restart()
    assert [o.round for o in game.session.offers] == [1, 2, 3] and not game.session.offers[-1].estimated
    game.close(2)
    game.clock.t = 800.0
    game.screen.offer = ("2", "4", "7", "8")
    game.feed.level = 15
    game.run(1.5)
    assert game.session.offers[-1].round == 4 and game.session.held == ["2", "7", "5"]


def test_a_card_that_cannot_be_read_after_a_restart_is_no_pick(game):
    game.clock.t = 600.0
    game.offer(("1", "3", "4", "9"), level=11)
    game.screen.offer = ("1", "3", "5", "9")                             # the third was rerolled
    game.start()
    read = game.loop.reader.read_line
    game.loop.reader.read_line = lambda img: ("", 0.0) if read(img)[0] == NAMES["5"] else read(img)
    game.run(1.5)
    assert game.session.current.ids == ("1", "3", None, "9") and game.session.current.round == 3
    game.close(2)
    assert game.session.held == ["2", "7"] and game.session.unknown_picks == 1


@pytest.mark.parametrize("pick", [None, 2])
def test_an_offer_closed_in_the_log_but_still_there_goes_on(game, pick):
    game.clock.t = 600.0
    game.offer(("1", "3", "4", "9"), level=11)
    if pick is not None:
        game.mouse.click_card(pick)                                      # only looked like a pick
        game.run(0.4)
    game.screen.offer = None                                             # hidden
    game.run(4)
    assert game.session.held == (["2", "7"] if pick is None else ["2", "7", "4"])
    game.screen.offer = ("1", "3", "5", "9")                             # back, with the third card rerolled
    game.start()
    read = game.loop.reader.read_line
    game.loop.reader.read_line = lambda img: ("", 0.0) if read(img)[0] == NAMES["5"] else read(img)
    game.run(1.5)
    assert game.session.current.ids == ("1", "3", None, "9") and game.session.held == ["2", "7"]
    game.close(2)
    assert game.session.held == ["2", "7"]
    game.restart()
    assert game.session.held == ["2", "7"] and [o.round for o in game.session.offers] == [1, 2, 3]


def test_a_hidden_offer_rerolled_while_closed_is_not_the_next_round(game):
    game.clock.t = 600.0
    game.offer(("1", "3", "4", "9"), level=11)
    game.screen.offer = None
    game.run(4)
    game.screen.offer = ("2", "5", "6", "8")
    game.restart()
    assert [o.round for o in game.session.offers] == [1, 2, 3] and game.session.unknown_picks == 0


@pytest.mark.parametrize("failures", [1, 3, 9])
def test_the_game_answers_late_while_cards_are_up(game, failures):
    game.clock.t = 600.0
    game.offer(("1", "3", "4", "9"), level=11)
    answer, left = game.feed.fetch, [failures]

    def late():
        left[0] -= 1
        return None if left[0] >= 0 else answer()

    game.feed.fetch = late
    game.restart()
    game.run(15)
    if failures < 5:
        assert [o.round for o in game.session.offers] == [1, 2, 3] and game.session.held == ["2", "7"]
        game.restart()
        assert [o.round for o in game.session.offers] == [1, 2, 3]
    else:                                                                # too late: nothing is mixed up
        assert game.session.held == [] and len(game.session.offers) == 1
        game.restart()
        assert game.session.held == []


def test_an_offer_that_waited_is_not_counted_twice(game):
    game.clock.t = 600.0
    game.offer(("1", "3", "4", "9"), level=15)                           # round 3, taken late
    game.restart()
    game.close(0)
    game.clock.t = 800.0
    game.offer(("2", "4", "5", "8"), level=16)
    assert [(o.round, o.estimated) for o in game.session.offers[2:]] == [(3, False), (4, False)]


def test_rerolled_cards_that_show_up_late_are_still_the_same_offer(game):
    game.clock.t = 600.0
    game.offer(("1", "3", "4", "9"), level=11)
    game.screen.offer = None                                             # dead, or another window over the cards
    game.restart()
    game.run(20)
    game.offer(("2", "5", "6", "9"), pick=0, level=11)
    assert [o.round for o in game.session.offers] == [1, 2, 3] and game.session.unknown_picks == 0
    game.restart()
    assert game.session.held == ["2", "7", "2"] and game.session.unknown_picks == 0


def test_the_next_offer_is_up_already_after_a_restart(game):
    game.clock.t = 600.0
    game.offer(("1", "3", "4", "9"), level=11)
    game.screen.offer, game.feed.level = ("2", "5", "6", "8"), 15
    game.restart(after=200)
    assert game.session.offers[-1].round == 4 and game.session.offers[-1].estimated
    assert game.session.unknown_picks == 1 and game.session.held == ["2", "7"]


def test_all_picks_or_none_after_a_damaged_line(game):
    game.log.write_bytes(game.log.read_bytes()[:-20] + b"\n")
    game.restart()
    game.clock.t = 600.0
    game.offer(("1", "3", "4", "9"), pick=0, level=11)
    game.restart()
    assert game.session.held == []                                       # not only the last one


def test_all_picks_or_none_when_an_earlier_run_does_not_fit(game):
    game.restart()
    game.clock.t = 600.0
    game.offer(("1", "3", "4", "9"), pick=0, level=11)
    _edit(game.log, lambda rows: [{**r, "game_time": r["game_time"] + 90} if n < 3 and "game_time" in r else r
                                  for n, r in enumerate(rows)])          # the clock was set right in between
    _edit(game.log, lambda rows: [{**r, "game_time": 400} if n in (3, 4) and "game_time" in r else r
                                  for n, r in enumerate(rows)])
    game.restart()
    assert game.session.held == []


def test_all_picks_or_none_when_the_game_answered_late(tmp_path):
    g = Game(tmp_path)
    answer, g.feed.fetch = g.feed.fetch, lambda: None
    g.run(6)
    g.offer(("1", "2", "3", "4"), pick=1)
    g.feed.fetch = answer
    g.run(3)
    g.clock.t = 300.0
    g.offer(("5", "6", "7", "8"), pick=2, level=7)
    g.restart()
    assert g.session.held == []                                          # not only the second


def test_a_reopened_offer_is_logged_in_every_game(game):
    """The log line must not depend on what an earlier game of the same run did."""
    for number in range(8):
        offer = Offer(("1", "3", "4", "9"), 3, 0.0, 0.0, reopened=1)
        game.session.on_offer = lambda *a, offer=offer: (offer, False)
        game.loop._on_offer(WIN, offer.ids, [{"text": "", "ocr": 0.0, "match": 0.0}] * 4, 4, game.clock.t)
        del offer, game.session.on_offer
    assert sum('"reopened"' in line for line in game.log.read_text(encoding="utf-8").splitlines()) == 8


def test_the_report_drops_a_pick_that_was_only_a_hidden_offer(game):
    game.clock.t = 600.0
    game.offer(("1", "3", "4", "9"), pick=2, level=11)                   # looked like a pick
    game.screen.offer = ("1", "3", "5", "9")                             # back with a rerolled card
    game.restart()
    game.close(0)
    assert game.session.held == ["2", "7", "1"]
    assert [p["picked"] for p in games(game.log)[-1]["picks"]] == ["2", "7", "1"]


def test_hexplan_was_running_while_the_game_loaded(tmp_path):
    g = Game(tmp_path)
    g.began = 40.0                                                       # the game answers 0 s until then
    answer = g.feed.fetch
    g.feed.fetch = lambda: (lambda d: d["gameData"].update(gameTime=max(0, d["gameData"]["gameTime"])) or d)(answer())
    g.run(45)
    g.offer(("1", "2", "3", "4"), pick=1)
    g.restart()
    assert g.session.held == ["2"]


def test_a_hidden_offer_is_not_a_pick_after_a_restart(game):
    game.offer(("5", "6", "7", "8"), level=7)                            # the same cards again: it was only hidden
    game.screen.offer = None
    game.restart()
    assert game.session.held == ["2"]


@pytest.mark.parametrize("other", ["enemy", "moment", "ended"])
def test_nothing_comes_back_in_another_game(game, other):
    if other == "enemy":
        game.enemy = "Ahri"
    elif other == "moment":                                              # same champions again, 10 minutes later
        game.began, game.clock.t = 620.0, 920.0
    else:
        game.feed.result = "Win"
        game.run(2)
        game.feed.result = None
    game.restart()
    assert game.session.held == [] and not any("picks so far" in s for s in game.said)


def _edit(path, change):
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    path.write_text("".join(json.dumps(r) + "\n" for r in change(rows)), encoding="utf-8")


@pytest.mark.parametrize("damage", [
    lambda p: p.write_bytes(p.read_bytes()[:-20]),                                       # the last line is cut
    lambda p: p.write_bytes(p.read_bytes() + b"\xff\xfe\x00\n"),
    lambda p: p.write_bytes(p.read_bytes() + b'{"event": "pick"}\n5\n'),
    lambda p: p.write_bytes(p.read_bytes() + b"[" * 200_000 + b"\n"),
    lambda p: p.write_text(""),
    lambda p: p.unlink(),
    lambda p: _edit(p, lambda rows: [{k: v for k, v in r.items() if k != "champions"} for r in rows]),     # 0.5.0
    lambda p: _edit(p, lambda rows: [{**r, "time": "yesterday"} for r in rows]),
    lambda p: _edit(p, lambda rows: [{**r, "time": None, "game_time": None} for r in rows]),
    lambda p: _edit(p, lambda rows: [r for r in rows if r["event"] != "offer"]),         # picks without offers
    lambda p: _edit(p, lambda rows: [{**r, "picked": "9"} if r["event"] == "pick" else r for r in rows]),
    lambda p: _edit(p, lambda rows: [{**r, "offered": [1, 2, 3, 4]} if "offered" in r else r for r in rows]),
    lambda p: _edit(p, lambda rows: [{**r, "round": [1]} if "round" in r else r for r in rows]),
])
def test_an_old_or_damaged_log_restores_nothing_and_breaks_nothing(game, damage):
    damage(game.log)
    game.restart(after=0)
    assert game.session.held == [] and game.session.joined_late and not game.loop.errors and game.said


def test_a_long_log_is_read_from_its_end(game, monkeypatch):
    from hexplan.live import resume

    text = game.log.read_text(encoding="utf-8")
    game.log.write_text('{"event": "shop", "plan": "' + "x" * 500 + '"}\n' + text, encoding="utf-8")
    monkeypatch.setattr(resume, "TAIL", len(text.encode()) + 100)
    game.restart()
    assert game.session.held == ["2", "7"]


def test_no_player_names_in_the_log(game):
    text = game.log.read_text(encoding="utf-8")
    assert '"champions": ["103", "86"]' in text and "Me#1" not in text and "Someone" not in text
