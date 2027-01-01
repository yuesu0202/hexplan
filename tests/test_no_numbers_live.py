"""Riot: "Products cannot display win rates for Augments". No win rate, lift or share of an augment or item in what the
live helper shows or prints, in any language."""

import re
from types import SimpleNamespace

import pytest

pytest.importorskip("rapidfuzz")

from test_live import CRIT_AUG, _two_builds

from hexplan.live import i18n
from hexplan.live.engine import format_text
from hexplan.recommend import WEAPON_OF_DESTINY, plan
from hexplan.sources import write_csv, write_json

NUMBER = re.compile(r"%|\d\.\d|[+-]\d|\bpp\b|\blift\b|\bpoints?\b|百分")


def _plans(tmp_path):
    """Every kind of plan line that is made from statistics."""
    st, groups = _two_builds(6.7)
    for iid, item in st.items.items():
        item.update(total=3000, into=[], desc="", purchasable=True)
    st.augments.update({WEAPON_OF_DESTINY: {"name": "Weapon of Destiny"}, "u": {"name": "Upgrade Deathcap"},
                        "q": {"name": "Quest", "desc": "Requirement: Possess Zhonya. Reward: x"}})
    popular = [{**r, "group": "pop", "group_name": "Tank", "core": "9+10", "group_games": 20000, "group_lift": -0.05}
               for r in groups["ap"]]
    am, tc = (tmp_path / "processed" / s for s in ("arammeta/16.24", "tencent/2027-01-01"))
    rows = [{"champion_id": "22", **r} for rs in (*groups.values(), popular) for r in rs]
    write_csv(am / "item_groups.csv", rows, list(rows[0]))
    write_csv(am / "champion_items.csv", [{"champion_id": "22", "kind": "item", "items": i, "pick": 0.17,
                                           "lift": -0.028} for i in ("3", "7")], ["champion_id", "kind", "items", "pick", "lift"])
    write_csv(tc / "skill_orders.csv", [{"champion_id": "22", "max_order": "Q>E>W", "games": 3427, "win": 0.464}],
              ["champion_id", "max_order", "games", "win"])
    write_csv(tc / "skill_sequences.csv", [{"champion_id": "22", "max_order": "Q>E>W", "rank": 1, "sequence": "QWE"}],
              ["champion_id", "max_order", "rank", "sequence"])
    write_json(am / "manifest.json", {"patch": "16.24"})
    write_json(tc / "manifest.json", {})
    model = SimpleNamespace(champions={"22": {"destiny_item": "6", "destiny_lift": 0.084}})
    return [[ln[2:] for ln in plan("22", a, st, tmp_path, model, owned=owned, aug=aug)]
            for a in (WEAPON_OF_DESTINY, "u", "q") for owned in ([], ["1"], ["1", "2"]) for aug in (None, CRIT_AUG)]


def test_no_number_in_any_plan_line(tmp_path):
    plans = _plans(tmp_path)
    lines = {ln for p in plans for ln in p}
    for kind in ("Weapon of Destiny: best first pick Infinity Edge.", "This augment upgrades Deathcap: build Deathcap.",
                 "Quest requirement: build Zhonya.", "Alternative for this augment (", "Popular but weaker (",
                 "Items (", "Next item (", "Finish the core (", "Skills: max Q>E>W (most played, 3427 games"):
        assert any(ln.startswith(kind) for ln in lines), kind            # the test sees all of them
    assert [ln for ln in lines if NUMBER.search(ln)] == []
    for lg in (i18n.EN, i18n.HANS, i18n.HANT):
        panel = {i18n.plan_line(ln, lg) for p in plans for ln in (*i18n.short_plan(p), i18n.item_note(p) or "")}
        assert panel and [ln for ln in panel if NUMBER.search(ln)] == []


def test_the_activity_list_has_tier_words_and_no_scores():
    card = {"champion": "Ashe", "round": 2, "patch": "16_24", "pick": "1", "reason": "Best.", "plan": ["Items (A): x"],
            "cards": [{"augment_id": "1", "name": "Erosion", "score": 3.5, "tier": "strong"},
                      {"augment_id": "2", "name": "With Haste", "score": -1.4, "tier": "weak"},
                      {"augment_id": None, "name": "?", "score": None, "tier": "not read"}]}
    text = format_text(card)
    assert "card 1 strong   Erosion <- pick" in text and "card 2 weak     With Haste\n" in text
    assert not NUMBER.search(text)
