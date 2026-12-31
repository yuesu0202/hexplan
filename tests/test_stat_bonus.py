"""When the item panel suggests Stat Bonus (the Stat Anvil): only when no item is left to buy."""

import csv

import pytest

pytest.importorskip("rapidfuzz")
pytest.importorskip("cv2")

from test_live_loop import WIN, Clock, Feed, GrayReader, NAMES, Rec, Screen, _run

from hexplan import stat_bonus as SB
from hexplan.live import i18n
from hexplan.live import layout as L
from hexplan.live.engine import Recommender
from hexplan.live.match import AugmentMatcher
from hexplan.live.runner import GameLog, LiveLoop
from hexplan.static import StaticData

AD = {"FlatPhysicalDamageMod": 50}
ITEMS = {str(n): {"name": f"Item{n}", "total": 3000, "tags": [], "into": [], "from": [], "stats": AD, "desc": "",
                  "purchasable": True} for n in range(1, 10)}
ITEMS[SB.ITEM] = {"name": "Stat Bonus", "total": 750, "tags": ["Consumable"], "into": [], "from": [], "stats": {},
                  "desc": "", "purchasable": True}
ST = StaticData(items=ITEMS, champions={"103": "Ahri"}, champion_names={"zh_my": {"103": "阿狸"}},
                item_names={"zh_my": {SB.ITEM: "属性加成"}, "zh_tw": {SB.ITEM: "能力值加成"}},
                augments={"up": {"name": "Upgrade Item9", "desc": ""}})


def test_when_stat_bonus_can_be_bought():
    can = lambda mode="KIWI", level=9, gold=750, static=ST: SB.can_buy(static, mode, level, gold)
    assert can() and can(level=18, gold=3000)
    assert not can(level=8) and not can(gold=749) and not can(mode="ARAM") and not can(static=StaticData())


@pytest.fixture
def rec(tmp_path):
    am = tmp_path / "processed" / "arammeta" / "16.24"
    am.mkdir(parents=True)
    (am / "manifest.json").write_text('{"patch": "16.24"}', encoding="utf-8")
    group = {"champion_id": "103", "group": "g", "group_name": "AD", "core": "1+2", "group_games": 9000,
             "group_lift": 0.02, "option_item": "3", "option_games": 5000, "option_pick": 0.5, "option_lcb": 0.02,
             "option_lift": 0.02}
    with (am / "item_groups.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, group)
        w.writeheader()
        w.writerow(group)
    (am / "champion_items.csv").write_text("champion_id,kind,items,pick,lift\n103,item,9,0.1,-0.01\n", encoding="utf-8")
    r = Recommender.__new__(Recommender)
    r.static, r.data_root, r.model, r.am = ST, tmp_path, None, am
    r.client_locale = r.locale = "en_us"
    r.forced_locale, r._ctx, r.item_ids = None, {"103": (None, None)}, {"Stat Bonus": SB.ITEM}
    return r


def test_only_when_no_item_is_left(rec):
    first = lambda items, bonus=True, held=(): (rec.shop("103", items, list(held), stat_bonus=bonus)["panel_plan"]
                                                 or [None])[0]
    assert first(["1", "2"]) == "Next item (AD, you have Item1 + Item2): Item3"          # an item comes first
    assert first(["1", "2", "3"]) == "No other item to suggest: buy Stat Bonus (750 gold)"
    assert first(["1", "2", "3"], held=["up"]).startswith("This augment upgrades Item9")  # still one to build
    enemy = rec.shop("103", ["1", "2", "3"], [], [("1", ["4", "5"]), ("2", ["4", "5"])], True)["panel_plan"]
    assert enemy and enemy[0].startswith("Enemy damage mostly physical")                 # it names armor to buy
    full = ["4", "5", "6", "7", "8", "9"]
    assert first(full) == "Slots full: buy Stat Bonus (750 gold)"
    assert first(full, bonus=False) is None and first(["1", "2", "3"], bonus=False) is None
    assert rec.shop("22", [], [], stat_bonus=True)["panel_plan"] == []                    # no data: say nothing


def test_the_line_uses_the_clients_name_and_shows_the_picture(rec):
    full = ["4", "5", "6", "7", "8", "9"]
    said = {}
    for loc in ("zh_my", "zh_tw"):
        rec.set_forced_locale(loc)
        said[loc] = [rec.shop("103", items, [], stat_bonus=True)["panel_plan"][0] for items in (full, ["1", "2", "3"])]
    assert said["zh_my"] == ["装备栏已满：可以买属性加成（750金币）", "没有其他推荐的装备：可以买属性加成（750金币）"]
    assert said["zh_tw"] == ["裝備欄已滿：可以買能力值加成（750金幣）", "沒有其他推薦的裝備：可以買能力值加成（750金幣）"]
    assert rec.shop("103", full, [], stat_bonus=True)["panel_icons"][0] == [SB.ITEM]
    assert i18n.item_note([SB.line(ST, True)]) is None                                    # never under a card


@pytest.mark.parametrize("helps", [True, False])
def test_the_panel_follows_the_gold_only_when_the_advice_changes(tmp_path, helps):
    clock, asked, up = Clock(), [], []
    rec = Rec()
    rec.static = ST
    rec.shop = lambda cid, items, held, enemies, stat_bonus: (
        asked.append(stat_bonus) or {"shop": True, "plan": [],
                                     "panel_plan": ["item"] if not helps else ["buy"] if stat_bonus else []})
    feed = Feed(clock)
    fetch, me = feed.fetch, {"level": 9, "currentGold": 700.0}

    def with_gold():
        data = fetch()
        data["activePlayer"].update(me)
        return data

    feed.fetch = with_gold
    loop = LiveLoop(rec, AugmentMatcher(NAMES), GrayReader(), L.DEFAULT, tmp_path / "layout.json", GameLog(tmp_path),
                    post=lambda *m: up.append(m[0]), echo=lambda s: None, feed=feed, grabber=Screen(),
                    window_fn=lambda: WIN, foreground_fn=lambda w: True, mouse=None, clock=clock)
    _run(loop, clock, 3)
    assert asked == [False] and up == ([] if helps else ["show"])
    me["currentGold"] = 760.0
    _run(loop, clock, 6)
    assert asked == [False, True] and up == ["show"]             # once, not for every bit of gold
    me["currentGold"] = 10.0                                     # bought
    _run(loop, clock, 9)
    assert asked == [False, True, False] and up == (["show", "hide"] if helps else ["show"])
