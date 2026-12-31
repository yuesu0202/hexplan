"""An item you hold is never recommended for buying again: not under another mode's id, not after it turned into
something else, in no line of any panel; and the panels change when you buy."""

import pytest

pytest.importorskip("rapidfuzz")
pytest.importorskip("cv2")

from test_live_loop import WIN, Clock, Feed, GrayReader, Mouse, NAMES, Rec, Screen, _run

from hexplan import matchup
from hexplan.item_groups import can_add, held_names, is_held, slots_full
from hexplan.live import i18n
from hexplan.live import layout as L
from hexplan.live.engine import Recommender
from hexplan.live.match import AugmentMatcher
from hexplan.live.runner import AFTER_PICK_S, GameLog, LiveLoop
from hexplan.recommend import item_lines, plan
from hexplan.static import StaticData

AD, AP, TANK = {"FlatPhysicalDamageMod": 50}, {"FlatMagicDamageMod": 80}, {"FlatHPPoolMod": 400}


def _it(name, stats=AD, total=3000, tags=(), from_=()):
    return {"name": name, "total": total, "tags": list(tags), "into": [], "from": list(from_), "stats": stats,
            "purchasable": True, "desc": ""}


ST = StaticData(items={
    "1": _it("Infinity Edge"), "223001": _it("Infinity Edge"), "2": _it("Kraken"), "3": _it("Rite of Ruin", AP),
    "120003": _it("Rite Of Ruin", AP), "4": _it("Bloodthirster"), "5": _it("Collector"), "6": _it("Navori"),
    "7": _it("Shiv"), "220007": _it("Shiv"), "8": _it("Rabadon's Deathcap", AP), "9": _it("Plate", TANK),
    "10": _it("Heart", TANK), "228002": _it("Wooglet's Witchcap", AP, 6000),
    "3004": _it("Manamune", from_=["3070"]), "3042": _it("Muramana"),
    "3070": _it("Tear of the Goddess", {}, 400), "323070": _it("Tear of the Goddess", {}, 400),
    "1001": _it("Boots", {}, 300, ["Boots"]), "3020": _it("Sorcerer's Shoes", {}, 1100, ["Boots"], ["1001"]),
    "3175": _it("Spellslinger's Shoes", {}, 1100, ["Boots"], ["3020"])},
    augments={"a": {"name": "Upgrade Infinity Edge", "desc": ""},
              "q": {"name": "Quest", "desc": "Requirement: Possess Infinity Edge and Bloodthirster. Reward: x"}})


def _group(core, options, lift=0.03, name="Crit", games=9000):
    return [{"core": core, "group_name": name, "group_games": games, "group_lift": lift, "option_item": o,
             "option_games": 5000, "option_lcb": 0.03 - n / 100, "option_lift": 0.03 - n / 100, "option_pick": 0.3}
            for n, o in enumerate(options)]


CRIT = {"a": _group("1+2", "456")}


def test_the_same_item_under_another_id_is_held():
    assert item_lines(CRIT, ST, ["223001"]) == item_lines(CRIT, ST, ["1"]) == \
        ["Finish the core (Crit): Kraken, then Bloodthirster (+3.0) or Collector (+2.0)"]
    assert is_held(ST, "3", held_names(ST, ["120003"]))                     # "Rite Of Ruin", "Rite of Ruin"
    assert not is_held(ST, "2", held_names(ST, ["1", "unknown"]))


def test_an_item_that_turned_or_was_upgraded_is_held():
    groups = {"a": _group("1+3042", "45")}
    assert item_lines(groups, ST, ["3004"])[0].startswith("Finish the core (Crit): Infinity Edge, then")
    assert item_lines(groups, ST, ["1", "3004"])[0].startswith("Next item (Crit, you have Infinity Edge + Manamune): ")
    assert item_lines(groups, ST, ["1", "3042"])[0].startswith("Next item (Crit, you have Infinity Edge + Muramana): ")
    assert is_held(ST, "3020", held_names(ST, ["3175"])) and not is_held(ST, "3175", held_names(ST, ["3020"]))
    assert can_add(ST, ["3004"], ["323070"])                                # another id's component is used up too


def test_a_build_with_a_held_item_shows_only_what_is_missing():
    # the second build is much weaker, so it is not "finish the core", but its line must not name Kraken again
    groups = {"best": _group("1+4", "83", 0.09), "weak": _group("2+5", "67", 0.01, "Other")}
    lines = item_lines(groups, ST, ["2", "8"])
    assert [ln.split(", then")[0] for ln in lines] == ["Items (Crit): Infinity Edge + Bloodthirster",
                                                       "Items (Other): Collector"]


def test_no_warning_about_a_build_that_is_started():
    groups = {"a": _group("1+4", "83", 0.09), "b": _group("7+4", "56", 0.08),
              "c": _group("2+5", "67", 0.01, "Pop", 30000)}
    assert item_lines(groups, ST)[-1].startswith("Popular but weaker (Pop): Kraken + Collector")
    assert not any(ln.startswith("Popular") for ln in item_lines(groups, ST, ["2", "8"]))


def test_a_complete_build_goes_on_with_other_good_items_of_the_same_kind():
    usual = [{"kind": "item", "items": i, "pick": "0.2", "lift": str(n / 100)} for n, i in enumerate("6783")]
    held = ["1", "2", "4", "5"]
    assert item_lines({"a": _group("1+2", "45")}, ST, held, usual=usual) == \
        ["Next item (other good items): Shiv (+1.0)"]         # Navori: not above average; no AP items
    other = {"a": _group("1+2", "45"), "b": _group("7+8", "56", 0.0)}
    assert item_lines(other, ST, held, usual=usual) == ["Next item (other good items): Navori (+2.0)"]
    line = "Next item (other good items): Shiv or Navori"
    assert i18n.short_plan([line]) == [line]
    assert i18n.plan_line(line, i18n.HANS) == "下一件（其他合适的装备）：Shiv 或 Navori"
    assert i18n.plan_line(line, i18n.HANT) == "下一件（其他合適的裝備）：Shiv 或 Navori"


def test_other_good_items_suit_the_build_and_are_not_held_under_another_id():
    usual = [{"kind": "item", "items": i, "pick": "0.2", "lift": "0.05"} for i in ("3", "7", "9")]
    other = lambda held, core: item_lines({"a": _group(core, core[0])}, ST, held, usual=usual)
    assert other(["1", "2"], "1+2") == ["Next item (other good items): Shiv (+5.0) or Plate (+5.0)"]
    assert other(["1", "2", "220007"], "1+2") == ["Next item (other good items): Plate (+5.0)"]
    assert other(["9", "10"], "9+10") == []                                # a tank gets no damage items
    assert other(["1", "2", "7", "9"], "1+2") == []                         # Rite of Ruin is AP: nothing left to say


def test_an_item_that_rules_out_every_known_core_still_gets_advice():
    static = StaticData(items={"1": _it("Stridebreaker"), "2": _it("Titanic Hydra"), "3": _it("Heartsteel"),
                               "4": _it("Collector")})
    assert item_lines({"a": _group("3+2", "4")}, static, ["1"]) == ["Next item (other good items): Collector (+3.0)"]


def test_items_that_data_dragon_does_not_call_finished_take_a_slot():
    static = StaticData(items={**ST.items, "3172": _it("Gunmetal Greaves", total=1100, tags=["NonbootsMovement"]),
                               "3041": _it("Mejai's Soulstealer", AP, 1500)})
    five = ["2", "4", "5", "6", "7"]
    assert slots_full(static, five + ["3172"]) and slots_full(static, five + ["3041"])
    assert not slots_full(static, five + ["3070"])
    static.items["2161"] = _it("Bandle Juice", {}, 1000, ["Consumable"])
    assert not slots_full(static, five + ["2161"])


def test_the_item_panel_shows_only_what_you_still_need(tmp_path):
    am = tmp_path / "processed" / "arammeta" / "16.24"
    am.mkdir(parents=True)
    (am / "manifest.json").write_text('{"patch": "16.24"}', encoding="utf-8")
    (am / "champion_items.csv").write_text("champion_id,kind,items,pick,lift\n22,item,1,0.3,0.02\n", encoding="utf-8")
    r = Recommender.__new__(Recommender)
    r.static, r.data_root, r.model, r.am = ST, tmp_path, None, am
    r.client_locale = r.locale = "en_us"
    r.forced_locale, r._ctx, r.item_ids = None, {"22": (None, None)}, {}
    r.item_ids = {"Infinity Edge": "1", "Bloodthirster": "4"}
    out = r._panel_plan(["- Next item (Crit, you have Infinity Edge): Bloodthirster"], ["223001"])
    assert "Infinity Edge" in out["panel_plan"][0] and out["panel_icons"] == [["4"]]       # pictures: only what to buy
    assert r._panel_plan(["- Quest requirement: Bloodthirster; your slots are full without it."])["panel_icons"] == [[]]
    links = lambda items: [ln for ln in r.shop("22", items, ["a"])["panel_plan"] if "augment" in ln]
    assert len(links([])) == 1 and links(["223001"]) == [] and links(["2", "4", "5", "6", "7", "9"]) == []


def test_a_finished_quest_keeps_the_two_items_it_used(tmp_path):
    ups = StaticData(items=ST.items, augments={
        "z": {"name": "Upgrade Rabadon's Deathcap", "desc": ""},
        "w": {"name": "Quest", "desc": "Requirement: Possess Rabadon's Deathcap and Infinity Edge. Reward: x"}})
    lines = lambda a: [ln for ln in plan("22", a, ups, tmp_path, None, ["228002"]) if "Deathcap" in ln]
    assert lines("z") == lines("w") == []                                   # not to build, and not "you have" either
    names = held_names(ST, ["228002"])
    assert is_held(ST, "8", names) and not is_held(ST, "3", names)          # Rabadon's Deathcap went into Wooglet's


def test_nothing_is_recommended_with_full_slots():
    full = ["1", "2", "3", "7", "8", "3020"]
    assert slots_full(ST, full) and item_lines(CRIT, ST, full) == []
    assert not slots_full(ST, full[:5] + ["3070"])                          # a component makes room
    assert item_lines(CRIT, ST, full[:5] + ["3070"])


def test_upgrade_and_quest_lines_say_what_you_have(tmp_path):
    links = lambda a, owned: [ln for ln in plan("22", a, ST, tmp_path, None, owned)
                              if "upgrades" in ln or "Quest" in ln]
    assert links("a", ["223001"]) == ["- This augment upgrades Infinity Edge: you have Infinity Edge."]
    assert links("q", ["223001"]) == ["- Quest requirement: you have Infinity Edge.",
                                      "- Quest requirement: build Bloodthirster (not among this champion's "
                                      "usual items)."]
    up, quest = links("a", ["1"])[0][2:], links("q", ["1"])[0][2:]
    assert [i18n.plan_line(x, i18n.HANS) for x in (up, quest)] == \
        ["这个海克斯会强化Infinity Edge：已有Infinity Edge。", "任务要求：已有Infinity Edge。"]
    assert [i18n.plan_line(x, i18n.HANT) for x in (up, quest)] == \
        ["這個海克斯會強化Infinity Edge：已有Infinity Edge。", "任務要求：已有Infinity Edge。"]


def test_upgrade_and_quest_lines_with_full_slots(tmp_path):
    full = ["2", "3", "7", "8", "9", "10"]
    lines = [ln[2:] for a in "aq" for ln in plan("22", a, ST, tmp_path, None, full) if "slots" in ln]
    assert lines == ["This augment upgrades Infinity Edge: your slots are full without it.",
                     "Quest requirement: Infinity Edge; your slots are full without it.",
                     "Quest requirement: Bloodthirster; your slots are full without it."]
    assert [i18n.plan_line(x, i18n.HANS) for x in lines[:2]] == \
        ["这个海克斯会强化Infinity Edge：装备栏已满，没有这件。", "任务要求：Infinity Edge；装备栏已满，没有这件。"]
    assert [i18n.plan_line(x, i18n.HANT) for x in lines[:2]] == \
        ["這個海克斯會強化Infinity Edge：裝備欄已滿，沒有這件。", "任務要求：Infinity Edge；裝備欄已滿，沒有這件。"]


def test_enemy_lines_skip_an_item_held_under_another_id():
    usual = {"1": 0.5, "4": 0.4}
    names = lambda owned: matchup._candidates(ST, lambda i: i in ("1", "223001", "4"), "ad", usual, set(owned))
    assert names([]) == ["1", "4"] and names(["223001"]) == ["4"]


# --- the panels change when you buy ---

class Shopper(Rec):
    """Every panel says which items it was made for."""

    left = ("A", "B")

    def _say(self, items):
        left = [i for i in self.left if i not in (items or [])]
        return {"champion": "Ahri", "lang": "en", "plan": left, "panel_plan": left}

    def shop(self, cid, items=None, held=None, enemies=None, stat_bonus=False):
        return {"shop": True, **self._say(items)}

    def after_pick(self, cid, aid, items=None, enemies=None):
        return {"after_pick": True, "picked": aid, **self._say(items)}

    def recommend(self, cid, offered, rnd, items=None, *a, **kw):
        return {**super().recommend(cid, offered, rnd, items, *a, **kw), **self._say(items)}


def _game(tmp_path, offer=None):
    g = type("Game", (), {})()
    g.clock, g.screen, g.mouse, g.up, g.shows = Clock(), Screen(), Mouse(), None, 0

    def post(kind, *a):
        if kind != "labels":
            g.up, g.shows = (a[0], g.shows + 1) if kind == "show" else (None, g.shows)

    feed, g.items = Feed(g.clock), []
    g.loop = LiveLoop(Shopper(), AugmentMatcher(NAMES), GrayReader(), L.DEFAULT, tmp_path / "layout.json",
                      GameLog(tmp_path), post=post, echo=lambda s: None, feed=feed, grabber=g.screen,
                      window_fn=lambda: WIN, foreground_fn=lambda w: True, mouse=g.mouse, clock=g.clock)
    poll = g.loop._poll_feed

    def with_items(now):
        poll(now)
        if g.loop.state:
            g.loop.state.items = list(g.items)

    g.loop._poll_feed = with_items
    g.screen.offer = offer
    g.run = lambda s: _run(g.loop, g.clock, round(g.clock.t + s, 2))
    g.run(1.5)
    return g


def test_item_panel_follows_what_you_buy_and_goes_when_nothing_is_left(tmp_path):
    g = _game(tmp_path)
    assert g.up["panel_plan"] == ["A", "B"]
    g.items = ["A"]
    g.loop.tick()
    assert g.up["panel_plan"] == ["B"]
    g.items = ["A", "B"]
    g.loop.tick()
    assert g.up is None                                          # not the old advice
    g.items = ["A"]                                              # sold again
    g.loop.tick()
    assert g.up["panel_plan"] == ["B"]


def test_offer_panel_follows_what_you_buy_without_logging_the_offer_again(tmp_path):
    g = _game(tmp_path, ("1", "2", "3", "4"))
    assert g.up["panel_plan"] == ["A", "B"] and g.shows == 1
    g.items = ["A"]
    g.run(0.7)
    assert g.up["panel_plan"] == ["B"] and g.shows == 2          # once
    assert (tmp_path / "log.jsonl").read_text(encoding="utf-8").count('"event": "offer"') == 1
    g.mouse.click_card(0)
    g.loop.tick()
    g.items = []
    g.loop.tick()
    assert g.up is None                                          # a click hid it: buying doesn't bring it back at once
    g.run(3)
    assert g.up["panel_plan"] == ["A", "B"]


def test_potions_and_moved_items_do_not_redraw_a_panel(tmp_path):
    g = _game(tmp_path, ("1", "2", "3", "4"))
    g.loop.rec.static = StaticData(champions=g.loop.rec.static.champions, champion_info=g.loop.rec.static.champion_info,
                                   champion_names=g.loop.rec.static.champion_names,
                                   items={"P": {"name": "Potion", "tags": ["Consumable"]}})
    g.items = ["A", "C", "P"]
    g.run(0.7)
    shows = g.shows
    g.items = ["C", "A"]
    g.run(0.7)
    assert g.shows == shows


def test_a_failing_update_of_the_picked_panel_is_tried_once(tmp_path):
    g = _game(tmp_path, ("1", "2", "3", "4"))
    g.mouse.click_card(1)
    g.loop.tick()
    g.screen.offer = None
    while not (g.up and g.up.get("after_pick")):
        g.run(0.35)
    calls = []
    g.loop.rec.after_pick = lambda *a, **kw: calls.append(1) or 1 / 0
    g.items = ["A"]
    g.run(1.5)
    assert len(calls) == 1 and g.loop.after_until is None
    assert not (g.up or {}).get("after_pick")                    # not the advice from before; the item panel may come


def test_picked_panel_follows_what_you_buy_and_still_ends_on_time(tmp_path):
    g = _game(tmp_path, ("1", "2", "3", "4"))
    g.mouse.click_card(1)
    g.loop.tick()
    g.screen.offer = None
    while not (g.up and g.up.get("after_pick")):
        g.run(0.35)
    ends = g.loop.after_until
    g.run(1)
    g.items = ["A"]
    g.loop.tick()
    assert g.up["after_pick"] and g.up["panel_plan"] == ["B"] and g.loop.after_until == ends <= g.clock.t + AFTER_PICK_S
    g.items = ["A", "B"]
    g.loop.tick()
    assert g.up is None
