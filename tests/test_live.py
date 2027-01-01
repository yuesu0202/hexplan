"""hexplan live: layout, name matching, offers, rounds, the local feed, and recognition on a rendered image.
Images here are synthetic (drawn text), not game screenshots."""

import numpy as np
import pytest

pytest.importorskip("rapidfuzz")

from hexplan.live import layout as L
from hexplan.live.feed import parse
from hexplan.live.match import AugmentMatcher, is_stat_shard
from hexplan.live.overlay import short_plan
from hexplan.live.runner import find_titles, offer_ids, read_frame
from hexplan.live.session import Session
from hexplan.static import StaticData

NAMES = {"1": "Wooglet's Witchcap", "2": "Infinite Recursion", "3": "Eureka", "4": "Mystic Punch",
         "5": "Upgrade Zhonya's", "6": "Stats!", "7": "Stats on Stats!"}


def test_default_layout_matches_aramhex_calibration_at_16_9():
    boxes = L.DEFAULT.boxes(3840, 2160)
    ref = [(0.2309, 0.3869, 0.3923, 0.4335), (0.4231, 0.3869, 0.5845, 0.4335), (0.6152, 0.3869, 0.7767, 0.4335)]
    for b, r in zip(boxes, ref):
        # aramhex's calibrated boxes sit ~15 px right of centre at 4K; hexplan keeps the row centred (the game
        # centres it), which is well inside a title box.
        assert b == pytest.approx((r[0] * 3840, r[1] * 2160, r[2] * 3840, r[3] * 2160), abs=20)


def test_layout_scales_with_height_and_stays_centred_on_ultrawide():
    a = L.DEFAULT.boxes(1920, 1080)
    b = L.DEFAULT.boxes(2520, 1080)          # 21:9, same height: same boxes shifted by the extra half width
    assert [(x0 + 300, y0, x1 + 300, y1) for x0, y0, x1, y1 in a] == b
    four = L.DEFAULT.boxes(1920, 1080, 4)
    assert len(four) == 4 and (four[1][0] + four[2][2]) / 2 == pytest.approx(960, abs=1)


def test_measured_layout_round_trip(tmp_path):
    shifted = [(x0 + 40, y0 - 60, x1 + 40, y1 - 60) for x0, y0, x1, y1 in L.DEFAULT.boxes(2560, 1440)]
    text = [(x0 + 80, y0 + 5, x1 - 80, y1 - 5) for x0, y0, x1, y1 in shifted]   # text narrower than the box
    m = L.from_text_boxes(text, 2560, 1440)
    assert m and m.confirmed
    for got, want in zip(m.boxes(2560, 1440), shifted):
        assert got == pytest.approx(want, abs=3)
    L.save(m, tmp_path / "layout.json")
    assert L.load(tmp_path / "layout.json") == m
    assert L.load(tmp_path / "missing.json") == L.DEFAULT


def test_broken_layout_and_log_lines_are_skipped(tmp_path):
    from hexplan.live.report import games

    p = tmp_path / "layout.json"
    for broken in ('{"spacing": null, "half_width": null, "y0": null, "y1": null}', "[]", '{"spacing": 0.3'):
        p.write_text(broken, encoding="utf-8")
        assert L.load(p) == L.DEFAULT
    p.write_bytes('null\n5\n{"event": "game_start", "champion_id": "22"}\n{"reads": "钝'.encode()[:-1])
    assert [g["champion_id"] for g in games(p)] == ["22"]


def test_measured_layout_rejects_uneven_rows():
    assert L.from_text_boxes([(100, 400, 200, 440), (500, 400, 600, 440), (1400, 400, 1500, 440)], 1920, 1080) is None
    assert L.from_text_boxes([(100, 400, 200, 440), (150, 400, 250, 440)], 1920, 1080) is None


def test_matcher_exact_typos_truncation_and_short_names():
    m = AugmentMatcher(NAMES)
    assert m.match("Wooglet's Witchcap") == ("1", 100.0)
    assert m.match("WOOGLETS WITCHCAP")[0] == "1"
    assert m.match("Infinite Recurslon")[0] == "2"         # one misread letter
    assert m.match("Infinite Recur")[0] == "2"             # cut off by the box edge
    assert m.match("Eureka")[0] == "3"
    assert m.match("Eurela")[0] is None                    # short names need a closer read
    assert m.match("Stats!")[0] == "6" and m.match("Stats on Stats!")[0] == "7"
    assert m.match("12 / 3 / 20")[0] is None
    assert m.match("")[0] is None


def test_stat_shards_are_not_offers():
    assert is_stat_shard("Ability Haste Shard") and not is_stat_shard("Eureka")
    reads = [{"augment_id": "1", "shard": False}, {"augment_id": "2", "shard": True}, {"augment_id": "3", "shard": False}]
    assert offer_ids(reads) is None


def test_offer_needs_two_distinct_augments():
    r = lambda *ids: [{"augment_id": i, "shard": False} for i in ids]
    assert offer_ids(r("1", "2", "3")) == ("1", "2", "3")
    assert offer_ids(r("1", None, "3")) == ("1", None, "3")
    assert offer_ids(r("1", None, None)) is None
    assert offer_ids(r("1", "1", "3")) is None


def test_session_rounds_rerolls_late_join_and_new_game():
    s = Session()
    s.on_feed(5.0)
    o, changed = s.on_offer(("1", "2", "3", "8"), 10.0, level=3)
    assert o.round == 1 and changed and not o.estimated
    o, changed = s.on_offer(("1", "2", "3", "8"), 10.3)
    assert o.round == 1 and not changed
    o, changed = s.on_offer(("1", "4", "3", "8"), 11.0)           # reroll of one card
    assert o.round == 1 and changed and o.rerolls == 1
    o, changed = s.on_offer(("1", None, "3", "8"), 11.3)           # one title misread for a moment: same offer
    assert o.ids == ("1", "4", "3", "8") and not changed
    assert s.on_nothing(12.0) is None
    closed = s.on_nothing(13.5)
    assert closed is o and closed.picked is None and s.unknown_picks == 1
    o, _ = s.on_offer(("5", "6", "7", "9"), 200.0)
    assert o.round == 2
    assert not s.on_feed(600.0)
    assert s.on_feed(3.0)                                          # game time went back: new game
    assert s.held == [] and s.unknown_picks == 0
    o, _ = s.on_offer(("1", "2", "3", "8"), 300.0)
    assert o.round == 1


def test_an_offer_read_in_parts_is_one_offer():
    s = Session()
    s.on_feed(5.0)
    s.on_offer((None, None, "6", "9"), 10.0, level=3)              # two cards are still turning over
    o, changed = s.on_offer(("2", "5", "6", "9"), 10.35, level=3)
    assert o.round == 1 and changed and o.rerolls == 0 and o.ids == ("2", "5", "6", "9") and len(s.offers) == 1
    halves = Session()
    halves.on_offer((None, None, "6", "9"), 10.0, level=3)
    halves.on_offer(("2", "5", None, None), 10.35, level=3)        # nothing to compare: still the same offer
    o2, _ = halves.on_offer(("2", "5", "6", "9"), 10.7, level=3)
    assert o2.round == 1 and len(halves.offers) == 1
    o, _ = s.on_offer(("2", "5", "7", "9"), 12.0, level=3)
    assert o.round == 1 and o.rerolls == 1
    o, _ = s.on_offer(("1", "3", "4", "9"), 200.0, level=7)        # one card in common is still a new offer
    assert o.round == 2


def test_late_join_estimates_round_from_level():
    from hexplan.live.session import round_from_level

    assert [round_from_level(lv) for lv in (None, 1, 3, 6, 7, 10, 11, 14, 15, 18)] == \
        [None, 1, 1, 1, 2, 2, 3, 3, 4, 4]
    late = Session()
    late.on_feed(400.0)
    o, _ = late.on_offer(("1", "2", "3", "8"), 1.0, level=11)
    assert o.round == 3 and o.estimated
    late.on_nothing(5.0)
    o, _ = late.on_offer(("5", "6", "7", "9"), 50.0, level=15)
    assert o.round == 4 and o.estimated


def test_started_just_after_the_first_pick_the_next_offer_is_not_round_1():
    s = Session()
    s.on_feed(70.0)                                                # not late yet, but the first offer is over
    s.on_feed(240.0)
    o, _ = s.on_offer(("1", "2", "3", "8"), 240.0, level=7)
    assert o.round == 2 and o.estimated
    s.on_nothing(245.0)
    o, _ = s.on_offer(("4", "5", "6", "7"), 400.0, level=11)
    assert o.round == 3
    slow = Session()                                               # still the first offer, at level 3
    slow.on_feed(70.0)
    slow.on_feed(95.0)
    assert slow.on_offer(("1", "2", "3", "8"), 95.0, level=3)[0].round == 1


def test_click_then_close_is_a_pick_click_then_change_is_a_reroll():
    s = Session()
    s.on_feed(5.0)
    s.on_offer(("1", "2", "3", "8"), 10.0)
    s.on_click(2)                                                  # reroll button under card 3
    s.on_offer(("1", "2", "4", "8"), 11.0)
    assert s.current.clicked is None and s.current.rerolls == 1
    s.on_click(1)
    closed = s.on_nothing(14.0)
    assert closed.picked == "2" and s.held == ["2"]
    s.on_offer(("5", "6", None, "9"), 100.0)
    s.on_click(2)                                                  # the unread card: pick unknown
    assert s.on_nothing(103.0).picked is None and s.held == ["2"]


STATIC = StaticData(
    champions={"103": "Ahri", "62": "Wukong", "22": "Ashe"},
    champion_info={"103": {"ddragon_id": "Ahri"}, "62": {"ddragon_id": "MonkeyKing"}, "22": {"ddragon_id": "Ashe"}},
    items={"3089": {"name": "Rabadon's Deathcap", "purchasable": True, "total": 3600, "into": [], "tags": []},
           "3157": {"name": "Zhonya's Hourglass", "purchasable": True, "total": 3250, "into": [], "tags": []}},
)


def _feed(**over):
    d = {
        "activePlayer": {"riotId": "Me#NA1", "level": 9, "currentGold": 1234.5,
                         "abilities": {"Q": {"abilityLevel": 5}, "W": {"abilityLevel": 1}, "E": {"abilityLevel": 2},
                                       "R": {"abilityLevel": 1}}},
        "allPlayers": [
            {"riotId": "Other#1", "championName": "Wukong", "rawChampionName": "game_character_displayname_MonkeyKing",
             "team": "CHAOS", "items": []},
            {"riotId": "Me#NA1", "championName": "Ahri", "rawChampionName": "game_character_displayname_Ahri",
             "team": "ORDER", "level": 9,
             "items": [{"itemID": 3089, "displayName": "Rabadon's Deathcap"},
                       {"itemID": 773157, "displayName": "Zhonya's Hourglass"}]},   # a variant id: falls back to the name
            {"riotId": "Ally#2", "championName": "Ashe", "rawChampionName": "game_character_displayname_Ashe",
             "team": "ORDER", "items": []},
        ],
        "events": {"Events": [{"EventName": "GameStart"}]},
        "gameData": {"gameMode": "KIWI", "gameTime": 321.4},
    }
    d.update(over)
    return d


def test_feed_parse_finds_me_champion_items_and_teams():
    st = parse(_feed(), STATIC)
    assert st.champion_id == "103" and st.level == 9 and st.gold == 1234.5
    assert st.items == ["3089", "3157"]
    assert st.abilities == {"Q": 5, "W": 1, "E": 2, "R": 1}
    assert st.allies == ["103", "22"] and st.enemies == ["62"]
    assert st.result is None and st.augments == [] and st.game_mode == "KIWI"


def test_champion_found_from_the_shown_name_in_any_client_language():
    """A real NA game (Seraphine, Chinese client): the internal name did not match, and the shown name 瑟菈纷 was
    compared with English names only, so the champion stayed unknown for the whole game."""
    from types import SimpleNamespace

    from hexplan.live.feed import _champion_id

    st = SimpleNamespace(champions={"147": "Seraphine", "145": "Kai'Sa", "36": "Dr. Mundo"},
                         champion_info={"147": {"ddragon_id": "Seraphine"}, "145": {"ddragon_id": "Kaisa"},
                                        "36": {"ddragon_id": "DrMundo"}},
                         champion_names={"zh_my": {"147": "瑟菈纷"}, "zh_cn": {"147": "星籁歌姬"}})
    assert _champion_id({"rawChampionName": "", "championName": "瑟菈纷"}, st) == "147"
    assert _champion_id({"rawChampionName": "game_character_displayname_Unexpected", "championName": "星籁歌姬"},
                        st) == "147"
    assert _champion_id({"rawChampionName": "", "rawSkinName": "game_character_skin_displayname_Seraphine_1"},
                        st) == "147"
    assert _champion_id({"championName": "KAISA"}, st) == "145"            # punctuation and case ignored
    assert _champion_id({"rawChampionName": "game_character_displayname_DrMundo"}, st) == "36"
    assert _champion_id({"championName": "Someone New"}, st) is None


def test_feed_parse_result_and_augment_fields():
    d = _feed(events={"Events": [{"EventName": "GameEnd", "Result": "Win"}]})
    d["activePlayer"]["augments"] = [{"displayName": "Eureka"}, {"id": 1234}]
    st = parse(d, STATIC)
    assert st.result == "Win" and st.augments == ["Eureka", "1234"]
    assert parse(None, STATIC) is None and parse({"activePlayer": {"riotId": "x"}, "allPlayers": []}, STATIC) is None


class GrayReader:
    """Stands in for OCR: each title box is painted one gray level that encodes the text."""

    def __init__(self, texts):
        self.texts = texts

    def read_line(self, img):
        return self.texts.get(int(round(float(img.mean()))), ""), 1.0

    def detect(self, img):
        return []


def _painted(width, height, layout, levels, count=3):
    frame = np.zeros((height, width, 3), np.uint8)
    for (x0, y0, x1, y1), level in zip(layout.boxes(width, height, count), levels):
        frame[y0:y1, x0:x1] = level
    return frame


def test_read_frame_reads_three_boxes_left_to_right():
    m = AugmentMatcher(NAMES)
    frame = _painted(2560, 1440, L.DEFAULT, [10, 20, 30])
    reader = GrayReader({10: "Mystic Punch", 20: "Eureka", 30: "Infinite Recursion"})
    ids, reads, count = read_frame(frame, L.DEFAULT, reader, m)
    assert ids == ("4", "3", "2") and count == 3
    assert read_frame(np.zeros((1440, 2560, 3), np.uint8), L.DEFAULT, reader, m)[0] is None


def test_find_titles_measures_layout_from_detected_row():
    from hexplan.live.ocr import TextBox

    class Det:
        def detect(self, img):
            return [TextBox((300, 380, 520, 410), "Mystic Punch", 1.0), TextBox((700, 382, 860, 408), "Eureka", 1.0),
                    TextBox((1030, 381, 1310, 409), "Infinite Recursion", 1.0),
                    TextBox((50, 20, 200, 40), "12 / 3 / 20", 1.0)]

    found = find_titles(np.zeros((10, 10, 3), np.uint8), (100, 0), 1920, 1080, Det(), AugmentMatcher(NAMES))
    assert found and found.confirmed
    centres = [(b[0] + b[2]) / 2 for b in found.boxes(1920, 1080)]
    assert centres == pytest.approx([506.7, 886.7, 1266.7], abs=2)     # evenly spaced around the measured row


def test_short_plan_keeps_item_links_first_and_shortens():
    plan = ["Quest requirement: build Rabadon's Deathcap (in 65% of this champion's games).",
            "Items (AP burst): Luden's Echo + Shadowflame, then Rite of Ruin (+3.4) or Rabadon's Deathcap (+0.6)",
            "Items (AP burn): Malignance + Shadowflame, then Stormsurge (-0.4)",
            "Skills: max Q>E>W (most played, 52.1% over 3720 games, CN server); usual order QWEQQRQEQEREEWW"]
    out = short_plan(plan)
    assert out[0].startswith("Quest requirement")
    assert out[1] == "Items (AP burst): Luden's Echo + Shadowflame, then Rite of Ruin or Rabadon's Deathcap"
    assert out[2] == "Skills: max Q>E>W, order QWEQQRQEQEREEWW"


def test_real_ocr_on_rendered_titles():
    pytest.importorskip("rapidocr")
    from PIL import Image, ImageDraw, ImageFont

    try:
        font = ImageFont.truetype("C:/Windows/Fonts/segoeuib.ttf", 30)
    except OSError:
        pytest.skip("font not available")
    from hexplan.live.ocr import Reader

    w, h = 1920, 1080
    img = Image.new("RGB", (w, h), (24, 26, 34))
    d = ImageDraw.Draw(img)
    titles = ["Wooglet's Witchcap", "Infinite Recursion", "Eureka"]
    for (x0, y0, x1, y1), t in zip(L.DEFAULT.boxes(w, h), titles):
        tw = d.textlength(t, font=font)
        d.text(((x0 + x1) / 2 - tw / 2, (y0 + y1) / 2 - 20), t, font=font, fill=(240, 228, 196))
    frame = np.array(img)[:, :, ::-1].copy()
    ids, reads, _ = read_frame(frame, L.DEFAULT, Reader(), AugmentMatcher(NAMES))
    assert ids == ("1", "2", "3"), reads


def test_matcher_chinese_names_and_shards():
    m = AugmentMatcher({"1": ["Titan's Resolve", "泰坦的坚决", "泰坦的堅決"], "2": ["Apex Inventor", "尖端发明家"],
                        "3": ["Eureka", "灵光乍现"], "4": ["Stats!", "属性!"]})
    assert m.match("泰坦的坚决")[0] == "1"
    assert m.match("泰坦的堅決")[0] == "1"                 # traditional
    assert m.match("尖端发明x")[0] == "2"                  # one misread character in five
    assert m.match("灵光乍")[0] == "3"                     # cut off: three of four characters
    assert m.match("属性")[0] == "4"                       # punctuation dropped, still exact
    assert m.match("属牲")[0] is None                      # short names need an exact read
    assert is_stat_shard("韧性碎片") and not is_stat_shard("泰坦的坚决")


def test_panel_sits_right_of_four_cards_or_at_the_edge():
    from hexplan.live.overlay import MIN_WIDTH, placement

    w, h = 2560, 1440
    right = L.DEFAULT.boxes(w, h, 4)[-1][2] + int(0.02 * h)
    x, width = placement(right, 0, w, h)
    assert x > right and x + width <= w and width >= MIN_WIDTH
    x, width = placement(1900, 0, 1920, 1080)           # no room: pinned to the right edge at minimum width
    assert width == MIN_WIDTH and x + width <= 1920
    x, width = placement(None, 100, 1920, 1080)
    assert x + width <= 100 + 1920


def test_real_game_zh_my_titles_match():
    """Titles read from a real NA game in the Simplified Chinese client (zh_MY names, 16.24)."""
    m = AugmentMatcher({"1007": ["Blunt Force", "钝击"], "1056": ["Mind to Matter", "化虚为实"],
                        "3055": ["Ultimate Recursion", "终极循环往复", "终极循环"], "1305": ["Leg Day", "练腿日"],
                        "1237": ["Transmute: Gold", "质变：黄金阶", "质变：金色"],
                        "1386": ["Spin Me Right Round", "极速回旋"]})
    reads = ["钝击", "化虚为实", "终极循环", "练腿日", "质变：金色", "极速回旋"]
    assert [m.match(t)[0] for t in reads] == ["1007", "1056", "3055", "1305", "1237", "1386"]


SHARED = {"2076": ["Stay Resolute", "坚定不移"], "3263": ["Steadfaster Presence", "坚定不移"],
          "1": ["Leg Day", "练腿日"], "2": ["Eureka", "尤里卡"], "3": ["Blunt Force", "钝击"]}
RARITY = {"2076": "silver", "3263": "gold", "1": "gold", "2": "gold", "3": "silver"}


def _ids(*titles):
    from hexplan.live.runner import read_cards

    left = list(titles)
    reader = type("R", (), {"read_line": lambda self, img: (left.pop(0), 1.0)})()
    boxes = [(0, 0, 1, 1)] * len(titles)
    return [r["augment_id"] for r in read_cards(np.zeros((1, 1, 3), np.uint8), boxes, reader,
                                                AugmentMatcher(SHARED, RARITY))]


def test_shared_title_is_settled_by_the_rarity_of_the_other_cards():
    assert _ids("练腿日", "坚定不移", "尤里卡") == ["1", "3263", "2"]           # a gold offer
    assert _ids("坚定不移", "钝击", "") == ["2076", "3", None]                # a silver one
    assert _ids("Stay Resolute", "钝击") == ["2076", "3"]                    # the English title is not shared
    assert _ids("练腿日", "坚定不移", "钝击")[1] == "2076|3263"                # rarities differ: no guess
    assert _ids("", "坚定不移", "")[1] == "2076|3263"                        # nothing to compare with


def test_a_shared_title_keeps_its_card_when_the_others_change():
    s = Session()
    s.on_feed(10)
    first, _ = s.on_offer(("1", "2", "3263", "5"), 1.0)
    s.on_click(2)
    offer, changed = s.on_offer(("3", "2", "2076|3263", "5"), 2.0)        # card 1 rerolled to another rarity
    assert offer is first and changed and offer.rerolls == 1 and offer.ids == ("3", "2", "3263", "5")
    s.on_nothing(9.0)
    assert s.held == ["3263"]

    offer, _ = s.on_offer(("6", "2076|3263", "7"), 20.0)                  # not settled at first ...
    s.on_click(1)
    offer, changed = s.on_offer(("6", "2076", "7"), 21.0)                 # ... then it is: not a reroll
    assert changed and offer.round == 2 and offer.rerolls == 0 and offer.clicked == 1
    s.on_nothing(29.0)
    assert s.on_offer(("6", "2076|3263", "7"), 30.0)[0] is offer and offer.reopened == 1


def test_shared_title_that_stays_unsure_is_not_scored_and_shows_both_names(tmp_path):
    import json

    from hexplan.live import i18n
    from hexplan.live.engine import Recommender
    from hexplan.live.report import report
    from hexplan.model import AugmentStats, Cell, Model
    from hexplan.static import StaticData

    r = Recommender.__new__(Recommender)
    r.static = StaticData(champions={"22": "Ashe"}, items={},
                          augments={a: {"name": n[0], "rarity": "gold"} for a, n in SHARED.items()},
                          augment_names={"zh_my": {a: n[1] for a, n in SHARED.items()}})
    r.model = Model({"22": {"win": 0.5, "games": 9e4}},
                    {("22", a): AugmentStats("22", a, "gold", Cell(5000, w), {})
                     for a, w in (("1", 0.52), ("2076", 0.6), ("3263", 0.6))})
    r.locale, r.combos, r._ctx, r.patch, r.data_root = "en_us", [], {"22": (None, None)}, "16.24", tmp_path
    card = r.recommend("22", ["1", "2076|3263"], 1)
    assert card["pick"] == "1" and card["cards"][1]["score"] is None and card["cards"][1]["tier"] == "unsure"
    assert r.recommend(None, ["1", "2076|3263"], 1)["cards"][1]["tier"] == "unsure"
    assert card["cards"][1]["name"] == "Stay Resolute / Steadfaster Presence"
    r.forced_locale = r.client_locale = None
    assert r.detect_locale([{"augment_id": "2076|3263", "text": "坚定不移"}]) == "zh_my"      # it still tells the language
    r.locale = "zh_my"
    assert r.display_name("2076|3263") == "坚定不移"
    assert len({i18n.tier_word("unsure", lg) for lg in (i18n.EN, i18n.HANS, i18n.HANT)}) == 3

    log = tmp_path / "log.jsonl"
    log.write_text('{"event": "game_start", "champion_id": "22"}\n{"event": "pick", "picked": "2076|3263", '
                   '"recommended": "1", "followed": false}\n', encoding="utf-8")
    (tmp_path / "static").mkdir()
    (tmp_path / "static" / "static.json").write_text(json.dumps(r.static.__dict__), encoding="utf-8")
    assert "Stay Resolute / Steadfaster Presence" in report(log, tmp_path)


def test_update_reason(tmp_path):
    import json as _json
    import os
    import time as _time

    from hexplan.live.runner import update_reason

    assert update_reason(tmp_path, "16.24.1") == "no statistics downloaded yet"
    (tmp_path / "static").mkdir()
    (tmp_path / "static" / "static.json").write_text("{}", encoding="utf-8")
    am = tmp_path / "processed" / "arammeta" / "16.24"
    am.mkdir(parents=True)
    (am / "manifest.json").write_text(_json.dumps({"patch": "16.24"}), encoding="utf-8")
    assert update_reason(tmp_path, "16.24.1") is None
    assert update_reason(tmp_path, "17.1.1") == "game patch 17.1 is out; statistics are for 16.24"
    old = _time.time() - 20 * 86400
    os.utime(am / "manifest.json", (old, old))
    assert update_reason(tmp_path, "16.24.1") == "statistics are 20 days old"


def test_panel_language_follows_the_client():
    from hexplan.live import i18n

    assert [i18n.lang(x) for x in ("en_us", "zh_my", "zh_cn", "zh_tw", None)] == \
        ["en", "zh_hans", "zh_hans", "zh_hant", "en"]
    H = i18n.HANS
    assert i18n.t("pick", H, n="2", name="钝击") == "选第2张：钝击"
    assert i18n.t("round", "zh_hant", n=3) == "第3輪"
    assert i18n.tier_word("strong", H) == "强" and i18n.tier_word("strong", "en") == "strong"
    assert i18n.archetype("AS / on-hit / Heartsteel", H) == "攻速命中/Heartsteel"
    assert i18n.archetype("AP burst / AP burn", H) == "法术爆发/持续法伤"
    pl = lambda s: i18n.plan_line(s, H, lambda en: "命运之武")
    assert pl("Items (Crit): Kraken + Collector, then Infinity Edge or Bloodthirster") == \
        "出装（暴击）：Kraken + Collector，然后 Infinity Edge 或 Bloodthirster"
    assert pl("Next item (Crit, you have Kraken + Collector): Infinity Edge (+1.0) or Bloodthirster (+0.5)") \
        .startswith("下一件（暴击，已有 Kraken + Collector）：")
    assert pl("Finish the core (AP burst): Shadowflame, then Rabadon's Deathcap") == \
        "补完核心（法术爆发）：Shadowflame，然后 Rabadon's Deathcap"
    assert pl("Skills: max Q>E>W, order QWEQQRQEQEREEWW") == "加点：主Q>E>W，顺序 QWEQQRQEQEREEWW"
    assert pl("Quest requirement: build Sunfire Aegis (not among this champion's usual items).") == \
        "任务要求：出Sunfire Aegis。"
    assert pl("Weapon of Destiny: best first pick Trinity Force (lift +2.0 pp).") == "命运之武：首选Trinity Force。"
    assert pl("Something new") == "Something new"                       # unknown lines stay as they are
    assert i18n.plan_line("Skills: max Q>E>W, order QWE", "en") == "Skills: max Q>E>W, order QWE"


def test_reason_in_chinese_and_trap_combos_are_not_a_reason():
    from hexplan.live import i18n
    from hexplan.live.engine import _reason

    cards = [{"augment_id": "1", "name": "钝击", "combos": [{"with": ["练腿日"], "types": ["trap"]}]},
             {"augment_id": "2", "name": "化虚为实"}]
    out = {"cards": cards, "best": "1", "tie_break": None, "pick": "1", "round": 2}
    res = {"advice": "", "ties": []}
    text = lambda c: i18n.t("combo", i18n.HANS, others=" + ".join(c["with"]), tag=i18n.combo_tag(c["types"], i18n.HANS))
    assert _reason(out, res, i18n.HANS, text) == "本轮这名英雄的最佳选择。"
    cards[0]["combos"][0]["types"] = ["god"]
    assert _reason(out, res, i18n.HANS, text) == "这名英雄的最佳选择，与 练腿日 组合（神级，精选）。"
    out.update(tie_break="2", pick="2")
    assert _reason(out, {"advice": "", "ties": ["2"]}, i18n.HANS, text) == "与钝击很接近；化虚为实更适合这名英雄和当前出装。"


@pytest.mark.parametrize("missing", ["no data", "not read"])
def test_a_weak_card_is_not_called_the_best_when_another_card_has_no_score(missing):
    from hexplan.live import i18n
    from hexplan.live.engine import _reason

    cards = [{"augment_id": "1", "name": "A", "score": -0.8, "tier": "weak"},
             {"augment_id": "2", "name": "B", "score": -3.0, "tier": "weak"},
             {"augment_id": None if missing == "not read" else "3", "name": "?", "score": None, "tier": missing}]
    out = {"cards": cards, "best": "1", "tie_break": None, "pick": "1", "round": 2}
    advice = "take 1" if missing == "no data" else "all below the champion's average: consider a reroll"
    ties = []
    say = lambda lg=i18n.EN: _reason(out, {"advice": advice, "ties": ties}, lg)
    assert say() == "Weak on this champion, but the best of the cards with a score."
    assert say(i18n.HANS) == "这名英雄用它偏弱，但在有评分的卡片中最好。"
    assert say(i18n.HANT) == "這名英雄用它偏弱，但在有評分的卡片中最好。"
    ties, out["pick"], out["tie_break"] = ["2"], "2", "2"      # the lower score is picked because it fits better
    assert say() == "Weak on this champion, like the other cards with a score; near tie, this one fits better."
    assert say(i18n.HANS) == "有评分的卡片在这名英雄上都偏弱；很接近，这个更合适。"
    ties, out["pick"], out["tie_break"] = [], "1", None
    cards[1].update(score=None, tier="no data")
    assert say() == "Weak on this champion; there is no score for the other cards."
    assert say(i18n.HANT) == "這名英雄用它偏弱；其他卡片沒有評分。"
    cards[0].update(score=-0.2, tier="average")
    advice = "take 1"
    assert say() == "Best for this champion in this round."


def test_same_cards_after_close_is_a_reopen_not_a_pick():
    s = Session()
    s.on_feed(5.0)
    s.on_offer(("1", "2", "3"), 10.0, level=7)
    s.on_click(1)
    closed = s.on_nothing(13.0)
    assert closed.picked == "2" and s.held == ["2"]
    o, changed = s.on_offer(("1", "2", "3"), 40.0)              # back after dying: same cards
    assert o is closed and changed and o.reopened == 1 and o.picked is None and s.held == []
    assert o.round == 1                                          # still the same round
    s.on_click(0)
    s.on_nothing(44.0)
    assert s.held == ["1"]
    o, _ = s.on_offer(("4", "5", "6"), 300.0)                    # a new round
    assert o.round == 2 and o.reopened == 0


def test_stat_anvil_is_not_an_offer_and_clipped_chinese_titles_need_a_near_exact_match():
    from hexplan.live.runner import best_reading

    m = AugmentMatcher({"3265": ["Fortified", "坚不可破"], "1048": ["Jeweled Gauntlet", "宝石手套"]})
    assert m.match("片坚不")[0] is None                          # pieces of two titles
    assert m.match("宝石手")[0] == "1048"                        # a clipped title
    r = lambda text, aid, shard=False: {"text": text, "augment_id": aid, "shard": shard, "conf": 1.0}
    four = [r("生", None), r("片魔法", "9"), r("片坚不", "3265"), r("片", None)]
    three = [r("物理防御碎片", None, True), r("魔法穿透碎片", None, True), r("坚不可摧碎片", None, True)]
    assert best_reading([(four, 4), (three, 3)])[0] is None
    good3 = [r("a", "1"), r("b", "2"), r("c", "3")]
    part4 = [r("x", None), r("a", "1"), r("b", "2"), r("y", None)]
    assert best_reading([(part4, 4), (good3, 3)])[0] == ("1", "2", "3")


def test_upgrade_lines_name_the_effect_and_the_item_only_once(tmp_path):
    from hexplan.live import i18n
    from hexplan.recommend import plan

    rare = "This augment upgrades Immolate, which is not among this champion's usual items (Sunfire Aegis): x"
    build = "This augment upgrades Immolate: build Sunfire Aegis, in 2% of this champion's games"
    assert i18n.plan_line(build, i18n.HANS) == "这个海克斯会强化献祭：出Sunfire Aegis。"
    assert i18n.plan_line(build, i18n.HANT) == "這個海克斯會強化獻祭：出Sunfire Aegis。"
    assert i18n.plan_line(rare, i18n.HANS).startswith("这个海克斯会强化献祭，但它不是")
    assert i18n.plan_line(build.replace("Immolate", "Sheen"), i18n.HANS).startswith("这个海克斯会强化Sheen：")
    item = lambda name, desc="": {"name": name, "total": 3000, "into": [], "desc": desc, "purchasable": True}
    st = StaticData(items={"1": item("Thornmail"), "2": item("Sunfire Aegis", "Immolate"),
                           "3": item("Hollow Radiance", "Immolate")},
                    augments={"7": {"name": "Upgrade Thornmail"}, "8": {"name": "Upgrade Immolate"}})
    first = lambda aid: plan("22", aid, st, tmp_path, None)[0]
    assert first("7") == ("- This augment upgrades Thornmail, which is not among this champion's usual items: "
                          "only take it if you plan to build it.")
    assert "usual items (Sunfire Aegis, Hollow Radiance): only" in first("8")
    am = tmp_path / "processed" / "arammeta" / "16.24"                # the statistics can list an item twice
    am.mkdir(parents=True)
    (am / "manifest.json").write_text("{\"patch\": \"16.24\"}", encoding="utf-8")
    (am / "champion_items.csv").write_text("champion_id,kind,items,pick,lift\n22,item,1,0.17,0.01\n"
                                           "22,item,1,0.17,0.01\n22,item,2,0.1,0.01\n22,item,3,0.05,0.01\n",
                                           encoding="utf-8")
    assert first("7").startswith("- This augment upgrades Thornmail: build Thornmail, in 17%")


def test_upgrade_links_cover_components_and_item_effects():
    from hexplan.recommend import upgrade_items

    items = {"3057": {"name": "Sheen", "total": 700, "into": ["3078", "3100"], "desc": ""},
             "3078": {"name": "Trinity Force", "total": 3333, "into": [], "desc": "Spellblade"},
             "3100": {"name": "Lich Bane", "total": 3100, "into": [], "desc": "Spellblade"},
             "6676": {"name": "The Collector", "total": 3000, "into": [], "desc": ""},
             "3068": {"name": "Sunfire Aegis", "total": 2700, "into": [], "desc": "Immolate After taking damage"},
             "223068": {"name": "Sunfire Aegis", "total": 2700, "into": [], "desc": "Immolate"}}
    st = StaticData(items=items, augments={"a": {"name": "Upgrade Sheen"}, "b": {"name": "Upgrade Collector"},
                                           "c": {"name": "Upgrade Immolate"}, "d": {"name": "Blunt Force"}})
    assert upgrade_items(st, "a") == ("Sheen", ["3078", "3100"])
    assert upgrade_items(st, "b") == ("Collector", ["6676"])
    assert upgrade_items(st, "c") == ("Immolate", ["3068"])       # not the mode copy 223068
    assert upgrade_items(st, "d") == ("", [])


def _two_builds(gap):
    """An AP build that is the best one, and a crit build that wins `gap` points less and fits a crit augment."""
    items = {"1": {"name": "Luden", "tags": ["SpellDamage"]}, "2": {"name": "Shadowflame", "tags": ["SpellDamage"]},
             "3": {"name": "Deathcap", "tags": ["SpellDamage"]},
             "4": {"name": "Runaan", "tags": ["AttackSpeed", "CriticalStrike"]},
             "5": {"name": "Kraken", "tags": ["AttackSpeed", "OnHit"]},
             "6": {"name": "Infinity Edge", "tags": ["CriticalStrike", "Damage"]},
             "7": {"name": "Zhonya", "tags": ["SpellDamage"]}, "8": {"name": "Boots", "tags": ["Boots"]},
             "9": {"name": "Rarely", "tags": ["SpellDamage"]},
             "10": {"name": "Seraph's Embrace", "tags": ["SpellDamage"]},
             "11": {"name": "Archangel's Staff", "tags": ["SpellDamage"]}}
    row = lambda g, name, core, lift, opt, pick: {"group": g, "group_name": name, "core": core, "group_games": 9000,
                                                  "group_lift": lift, "option_item": opt, "option_games": 5000,
                                                  "option_pick": pick, "option_lcb": 0.01, "option_lift": 0.01}
    worse = 0.03 - gap / 100
    return StaticData(items=items), {
        "ap": [row("ap", "AP burst", "1+2", 0.03, "3", 0.5), row("ap", "AP burst", "1+2", 0.03, "7", 0.2),
               row("ap", "AP burst", "1+2", 0.03, "9", 0.01), row("ap", "AP burst", "1+2", 0.03, "10", 0.1)],
        "crit": [row("crit", "Crit", "4+5", worse, "6", 0.5), row("crit", "Crit", "4+5", worse, "7", 0.01)]}


CRIT_AUG = {"crit": 1.0, "attack_speed": 1.0}
BEST = "Items (AP burst): Luden + Shadowflame, then Deathcap (+1.0) or Zhonya (+1.0)"


@pytest.mark.parametrize("gap, first", [(1.9, True), (2.0, True), (2.04, True), (2.1, False), (6.7, False)])
def test_an_augments_text_switches_the_build_only_within_two_points(gap, first):
    from hexplan.recommend import item_lines

    st, groups = _two_builds(gap)
    lines = item_lines(groups, st, aug=CRIT_AUG)
    core = "Runaan + Kraken, then Infinity Edge (+1.0) or Zhonya (+1.0)"
    if first:
        assert lines == [f"Items for this augment (Crit): {core}", BEST]
    else:
        assert lines == [BEST, f"Alternative for this augment (Crit, {gap} points weaker on average): {core}"]


@pytest.mark.parametrize("gap", [1.0, 6.7])
def test_held_items_of_the_best_build_keep_it(gap):
    from hexplan.recommend import item_lines

    st, groups = _two_builds(gap)
    says = lambda owned: " / ".join(item_lines(groups, st, owned, CRIT_AUG))
    assert "this augment" not in says(["3"]) and says(["3"]).startswith("Items (AP burst)")    # one item is enough
    assert "this augment" not in says(["7"])                 # Zhonya: 20% there, 1% in the crit build
    assert "this augment" not in says(["3", "6"])            # one of each: stay
    assert "this augment (Crit" in says(["6"]) and "this augment (Crit" in says(["8"])        # its own item, boots
    assert "this augment (Crit" in says(["9"])               # 1% of the best build's players: says nothing
    assert "this augment" not in says(["11"])                # turns into Seraph's Embrace


def test_a_half_held_core_of_a_much_weaker_build_is_left_for_the_best_one():
    from hexplan.recommend import item_lines

    st, near = _two_builds(1.0)
    _, far = _two_builds(6.7)
    first = lambda groups, owned: item_lines(groups, st, owned)[0]
    assert first(far, ["4", "3"]).startswith("Items (AP burst)")          # one of each: the better build
    assert first(near, ["4", "3"]).startswith("Finish the core (Crit)")
    assert first(far, ["4"]).startswith("Finish the core (Crit)")         # nothing of the better build
    assert first(far, ["4", "6", "3"]).startswith("Finish the core (Crit)")


def test_an_alternative_build_in_the_panel_in_three_languages():
    from hexplan.live import i18n
    from hexplan.recommend import item_lines

    st, groups = _two_builds(6.7)
    lines = item_lines(groups, st, aug=CRIT_AUG)
    show = lambda lg, numbers: [i18n.plan_line(x, lg) for x in i18n.short_plan(lines, numbers=numbers)][1]
    core = "Runaan + Kraken"
    assert show(i18n.EN, False) == \
        f"Alternative for this augment (Crit, clearly weaker on average): {core}, then Infinity Edge or Zhonya"
    assert show(i18n.EN, True).startswith("Alternative for this augment (Crit, 6.7 points weaker on average): ")
    assert show(i18n.HANS, False) == f"此海克斯的备选（暴击，平均明显较弱）：{core}，然后 Infinity Edge 或 Zhonya"
    assert show(i18n.HANS, True).startswith("此海克斯的备选（暴击，平均低 6.7 个百分点）：")
    assert show(i18n.HANT, False) == f"此海克斯的備選（暴擊，平均明顯較弱）：{core}，然後 Infinity Edge 或 Zhonya"
    assert show(i18n.HANT, True).startswith("此海克斯的備選（暴擊，平均低 6.7 個百分點）：")
    assert "6.7" not in i18n.item_note(lines) and "6.7" in i18n.item_note(lines, numbers=True)     # under the card
    assert i18n.plan_line("Alternative for this augment (Crit, clearly weaker on average): A + B", i18n.HANS) == \
        "此海克斯的备选（暴击，平均明显较弱）：A + B"


def test_item_advice_fits_the_augment():
    from hexplan.live import i18n
    from hexplan.recommend import item_lines

    items = {"1": {"name": "Luden", "tags": ["SpellDamage"]}, "2": {"name": "Shadowflame", "tags": ["SpellDamage"]},
             "3": {"name": "Deathcap", "tags": ["SpellDamage"]},
             "4": {"name": "Runaan", "tags": ["AttackSpeed", "CriticalStrike"]},
             "5": {"name": "Kraken", "tags": ["AttackSpeed", "OnHit"]},
             "6": {"name": "Infinity Edge", "tags": ["CriticalStrike", "Damage"]}}
    st = StaticData(items=items)
    row = lambda g, name, core, games, opt, pick, lcb: {"group": g, "group_name": name, "core": core,
                                                       "group_games": games, "option_item": opt, "option_games": 5000,
                                                       "option_pick": pick, "option_lcb": lcb, "option_lift": 0.01}
    groups = {"ap": [row("ap", "AP burst", "1+2", 9000, "3", 0.5, 0.02)],
              "crit": [row("crit", "Crit", "4+5", 4000, "6", 0.5, 0.02)]}
    assert item_lines(groups, st)[0].startswith("Items (AP burst)")
    crit = {"crit": 1.0, "attack_speed": 1.0, "health": 1.0}
    assert item_lines(groups, st, aug=crit)[0] == "Items for this augment (Crit): Runaan + Kraken, then Infinity Edge (+1.0)"
    assert item_lines(groups, st, aug={"health": 1.0, "sustain": 1.0})[0].startswith("Items (AP burst)")
    assert i18n.item_note(["Items for this augment (Crit): Runaan + Kraken, then Infinity Edge (+1.0)",
                           "Skills: max Q>W>E"]) == "Items for this augment (Crit): Runaan + Kraken, then Infinity Edge"
    assert i18n.item_note(["Items (AP burst): Luden + Shadowflame, then Deathcap", "Skills: x"]) is None
    assert i18n.plan_line("Items for this augment (Crit): Runaan + Kraken, then Infinity Edge", i18n.HANS) == \
        "配合此海克斯（暴击）：Runaan + Kraken，然后 Infinity Edge"
    assert i18n.plan_line("This augment upgrades Sheen: build Lich Bane (or Trinity Force), in 2% of this "
                          "champion's games, lift +2.5 pp.", i18n.HANS) == "这个海克斯会强化Sheen：出Lich Bane 或 Trinity Force。"


def test_the_numbers_setting_reaches_the_panel_and_the_note_under_the_card():
    from hexplan.live.engine import Recommender
    from hexplan.live import i18n

    rec = Recommender.__new__(Recommender)
    rec.static, rec.locale, rec.augment_by_english = StaticData(), "en_us", {}
    line = "Alternative for this augment (Crit, 6.7 points weaker on average): Runaan + Kraken"
    rec._plan_lines = lambda *a, **k: [line]
    for on in (False, True):
        rec.show_numbers = on
        assert ("6.7" in str(rec._panel_plan([line])["panel_plan"])) == on
    assert len(i18n.short_plan(["link 1", "link 2", "link 3", "Items (A): x", line, "Skills: max Q (x)"])) == 6
