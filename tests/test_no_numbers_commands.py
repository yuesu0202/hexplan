"""Riot: "Products cannot display win rates for Augments". `hexplan recommend` and `hexplan show` rate augments and
builds in words: no win rate, lift or share."""

import re

from test_model import synth

from hexplan import recommend, show
from hexplan.model import Model, score_offers, tier
from hexplan.sources import write_csv, write_json
from hexplan.static import StaticData

NUMBER = re.compile(r"%|\d\.\d|[+-]\d|\bpp\b|\blift\b|\bpoints?\b|win rate")


def _data(tmp_path):
    am, tc = (tmp_path / "processed" / s for s in ("arammeta/16", "tencent/2027-01-01"))
    synth(am, 2, champs=6, augs=30, games=(300, 20000))
    row = lambda group, core, games, lift, option: {
        "champion_id": "0", "group": group, "group_name": group, "core": core, "group_games": games, "group_wr": 0.5,
        "group_lift": lift, "option_item": option, "option_games": 900, "option_wr": 0.55, "option_lift": 0.05,
        "option_lcb": 0.04, "option_pick": 0.3}
    rows = [row("AP", "1+2", 9000, -0.03, "3"), row("Crit", "4+5", 4000, 0.04, "3")]
    write_csv(am / "item_groups.csv", rows, list(rows[0]))
    write_json(am / "manifest.json", {"patch": "16", "games": 1000})
    tables = {"skill_orders": {"champion_id": "0", "max_order": "Q>E>W", "games": 3427, "win": 0.464},
              "skill_sequences": {"champion_id": "0", "max_order": "Q>E>W", "rank": 1, "sequence": "QWE"},
              "core_builds": {"champion_id": "0", "items": "1+2+3", "win": 0.51, "pick": 0.034}}
    for table, r in tables.items():
        write_csv(tc / f"{table}.csv", [r], list(r))
    write_json(tc / "manifest.json", {"stat_date": "20261230"})
    items = {str(i): {"name": f"Item {i}", "total": 3000, "tags": [], "into": [], "from": [], "stats": {}, "desc": "",
                      "purchasable": True} for i in range(1, 6)}
    return StaticData(champions={"0": "Ahri"}, items=items,
                      augments={str(1000 + a): {"name": f"Augment {a}", "rarity": "gold"} for a in range(31)})


def test_recommend_rates_augments_in_words(tmp_path):
    st, offer = _data(tmp_path), ["1000", "1003", "1006", "1030"]
    model = Model.load(tmp_path / "processed" / "arammeta" / "16")
    for rnd in (None, 2):
        text = recommend.render("0", offer, rnd, st, tmp_path)
        scores, _, rest = text.partition("Plan with ")
        assert rest and not NUMBER.search(scores), scores                 # the plan: the same lines as in the panels
        for r in score_offers(model, "0", offer, rnd)["results"]:
            name = st.augment_name(r["augment_id"])
            assert f"{r['verdict'].upper():<7} {name}: {tier(r['score'])}\n" in text
        assert "overall: " in scores and ("round 2: " in scores) == (rnd == 2)


def test_show_rates_augments_and_builds_in_words(tmp_path):
    text = show.render("0", _data(tmp_path), tmp_path)
    assert not NUMBER.search(text), text
    assert re.search(r"- Augment \d+ +(strong|good) +\d+ games  \| R1 \w+ +R2 \w+ +R3 \w+ +R4 \w+\n", text)
    for line in ("- AP: Item 1 + Item 2  (weak, 9000 games)", "- Crit: Item 4 + Item 5  (strong, 4000 games)",
                 "    + Item 3", "- max Q>E>W: 3427 games", "- core build: Item 1 > Item 2 > Item 3\n"):
        assert line in text, line


def test_show_and_recommend_give_an_augment_the_same_word(tmp_path, monkeypatch):
    st = _data(tmp_path)
    model = Model.load(tmp_path / "processed" / "arammeta" / "16")
    words = lambda: dict(re.findall(r"- (Augment \d+) +(\w+) +\d+ games", show.render("0", st, tmp_path, 50, 0)))
    shown = words()
    want = {st.augment_name(a).split(" (")[0]: s for (c, a), s in model.stats.items() if c == "0"}
    assert shown == {n: tier(model.overall_lift(s)) for n, s in want.items()} and len(shown) == 30
    monkeypatch.setattr(Model, "overall_lift", lambda *a: 1.0)
    assert set(words().values()) == {"good"}                # the word is hexplan's rating, not the source's raw lift
    assert tier(-0.5049) == tier(-0.5) == "average"         # the edge: scores are rounded before they get a word


def test_the_rare_lines_of_recommend_have_words_too(tmp_path, monkeypatch):
    from test_category import make_cat, make_model, make_static

    from hexplan.category import Features

    am, st = tmp_path / "processed" / "arammeta" / "16", make_static()
    synth(am, 2, champs=6, augs=6)
    write_json(am / "manifest.json", {"patch": "16"})
    write_csv(am / "item_groups.csv", [], ["champion_id", "group"])
    feats = Features(make_model(), st, make_cat())
    monkeypatch.setattr(recommend, "_context", lambda *a: (feats, {"beta": {"items": 1.0}}))
    text = recommend.render("0", ["1000", "1000", "1001", "1008"], 2, st, tmp_path, items=["Infinity Edge"])
    scores = text.partition("Plan with ")[0]
    assert not NUMBER.search(scores), scores
    assert re.search(r"on other champions: (strong|good|average|weak) on average\n", scores)
    assert "with your items: worse (" in scores and "with your items: better (" in scores
    assert "near tie with Aug0: pick by playstyle)" in scores
