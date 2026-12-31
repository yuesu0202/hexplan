"""Mechanics features, category fit, curated combos, previous-patch lookup and the new recommend helpers."""

import json
import random
import subprocess

import pytest

from hexplan import analysis, category
from hexplan import features as F
from hexplan.category import CategoryData, Features, evaluate, fit_prior, ols, prior
from hexplan.model import AugmentStats, Cell, Model
from hexplan.recommend import quest_items, resolve_item
from hexplan.sources import arammayhem, arammeta, read_csv
from hexplan.static import StaticData

AP_ITEM, AD_ITEM = "3089", "3031"


def make_static(n_aug=12):
    augs = {}
    for a in range(n_aug):
        kind = "Ability Power" if a % 2 == 0 else "Attack Damage"
        augs[str(1000 + a)] = {"name": f"Aug{a}", "rarity": "gold", "api_name": "", "display_tags": [],
                               "desc": f"Gain {kind}."}
    items = {AP_ITEM: {"name": "Rabadon's Deathcap", "total": 3500, "purchasable": True, "tags": ["SpellDamage"],
                       "into": [], "from": [], "stats": {"FlatMagicDamageMod": 130}, "desc": "130 Ability Power"},
             AD_ITEM: {"name": "Infinity Edge", "total": 3450, "purchasable": True, "tags": ["Damage"],
                       "into": [], "from": [], "stats": {"FlatPhysicalDamageMod": 65}, "desc": "65 Attack Damage"},
             "3157": {"name": "Zhonya's Hourglass", "total": 3250, "purchasable": True, "tags": [], "into": [],
                      "from": [], "stats": {}, "desc": ""}}
    info = {str(c): {"ddragon_id": f"Champ{c}", "tags": ["Mage"] if c % 2 == 0 else ["Fighter"], "partype": "Mana",
                     "range": 550 if c % 2 == 0 else 175, "info": {}, "passive": "",
                     "spells": {"Q": "Deals magic damage." if c % 2 == 0 else "Dashes and stuns."}}
            for c in range(20)}
    return StaticData(version="t", augments=augs, items=items, champions={k: f"C{k}" for k in info},
                      champion_info=info)


def make_model(seed=1, champs=20, augs=12, effect=0.03, games=4000):
    """AP champions (even ids, AP items) gain `effect` from AP augments (even ids) and lose it from AD ones."""
    rng = random.Random(seed)
    champions = {str(c): {"win": 0.5, "games": 1e6, "name": f"C{c}"} for c in range(champs)}
    stats = {}
    for c in range(champs):
        for a in range(augs):
            match = (c % 2) == (a % 2)
            p = 0.5 + rng.gauss(0, 0.01) + (effect if match else -effect)
            w = p + rng.gauss(0, (p * (1 - p) / games) ** 0.5)
            stats[(str(c), str(1000 + a))] = AugmentStats(str(c), str(1000 + a), "gold", Cell(games, w))
    return Model(champions, stats)


def make_cat(champs=20, augs=12):
    cat = CategoryData()
    for a in range(augs):
        pool = "pAP" if a % 2 == 0 else "pAD"
        cat.pools[str(1000 + a)] = [pool]
    cat.pool_label = {"pAP": "Ability Power", "pAD": "Attack Damage"}
    cat.pool_family = {"pAP": "stat", "pAD": "stat"}
    for c in range(champs):
        cat.weights[(str(c), "pAP")] = 200 if c % 2 == 0 else 50
        cat.weights[(str(c), "pAD")] = 50 if c % 2 == 0 else 200
        cat.usual_items[str(c)] = {AP_ITEM if c % 2 == 0 else AD_ITEM: 0.6}
    return cat


def test_text_tags_and_profiles():
    assert F.text_tags("Gain Ability Haste equal to #% Ability Power.") == {"haste", "ap"}
    assert "on_hit" in F.text_tags("Your basic attacks apply on-hit effects")
    assert "cc" in F.text_tags("Stuns the target") and "mobility" in F.text_tags("Dash forward")
    s = make_static()
    assert F.augment_profile(s, "1000") == {"ap": 1.0}
    assert F.augment_profile(s, "1000", {"1000": ["Crowd Control"]}) == {"ap": 1.0, "cc": 1.0}
    assert F.augment_profile(s, "1999", {}, {"1999": "Gain Armor."}) == {"resists": 1.0}   # fallback description
    assert F.kit_profile(s, "1")["melee"] == 1.0 and F.kit_profile(s, "0")["ranged"] == 1.0
    assert F.build_profile(s, {AP_ITEM: 3, AD_ITEM: 1}) == {"ap": 0.75, "ad": 0.25}
    mean = F.centre({"x": {"ap": 1.0}, "y": {}})
    assert F.fit({"ap": 1.0}, {"ap": 1.0}, mean) == pytest.approx(0.5)
    assert F.matches({"ap": 1.0, "ad": 1.0}, {"ap": 1.0}, mean) == ["ap"]
    assert F.shared({"ap": 1, "cc": 1}, {"cc": 1}) == ["cc"]


def test_ols_recovers_coefficients():
    rng = random.Random(0)
    xs = [[rng.gauss(0, 1), rng.gauss(0, 1)] for _ in range(500)]
    ys = [2 * a - 0.5 * b + rng.gauss(0, 0.01) for a, b in xs]
    assert ols(xs, ys) == pytest.approx([2, -0.5], abs=0.01)


def test_category_fit_finds_planted_effect():
    s, m, cat = make_static(), make_model(), make_cat()
    feats = Features(m, s, cat)
    x_match, x_miss = feats.x("0", "1000"), feats.x("0", "1001")      # AP champion: AP augment vs AD augment
    assert x_match["items"] > 0 > x_miss["items"]
    assert x_match["pool_weight"] > 0 > x_miss["pool_weight"]
    assert x_match["pool_data"] > 0 > x_miss["pool_data"]           # learned from the other AP augments
    # The augment mean leaves the champion out.
    lifts = [m.stats[(str(c), "1000")].overall.win - 0.5 for c in range(1, 20)]
    assert feats.aug_mean("1000", "0") == pytest.approx(sum(lifts) / len(lifts))
    f = fit_prior(feats)
    assert f["beta"]["pool_data"] > 0 or f["beta"]["items"] > 0
    assert prior(feats, "0", "1000", f["beta"]) > prior(feats, "0", "1001", f["beta"])


def test_evaluate_prefers_category_prior_when_effect_is_real():
    s, cat = make_static(), make_cat()
    new, old = make_model(seed=1, games=4000), make_model(seed=2, games=4000)
    ev = evaluate(Features(new, s, cat), old)
    sim = ev["simulated"]
    assert sim["cells"] == 240
    removed = sim[100]["error_removed_vs_zero"]
    assert removed["category"] > removed["augment"] - 0.05 and removed["category"] > 0.3
    assert sim[100]["pick_agreement"]["category"] >= sim[100]["pick_agreement"]["zero"]


def test_model_prior_changes_shrinkage_target():
    m = make_model()
    s = m.stats[("0", "1000")]
    before = m.overall_lift(s)
    m.set_prior({("0", "1000"): 0.10}, k=1e9, source="test")     # huge K: the score is the prior
    assert m.overall_lift(s) == pytest.approx(10.0, abs=0.01) and before != pytest.approx(10.0, abs=0.5)


def test_curated_check_by_label():
    m = make_model()
    combos = [{"champion_id": "0", "augment_ids": ["1000"], "types": ["god"]},      # AP aug on AP champ: good
              {"champion_id": "0", "augment_ids": ["1001"], "types": ["trap"]},     # AD aug on AP champ: bad
              {"champion_id": "0", "augment_ids": ["1000", "1002"], "types": ["strong"]}]
    cur = analysis.curated_check(m, combos)
    assert cur["single"]["god"]["pct"] > 0.5 > cur["single"]["trap"]["pct"]
    assert cur["multi_combos"] == 1
    assert "god" in "\n".join(analysis.render_curated(cur))
    assert analysis._ordinal(83) == "83rd" and analysis._ordinal(11) == "11th" and analysis._ordinal(42) == "42nd"


def test_arammayhem_build_tables(tmp_path):
    s = make_static()
    s.augments["2000"] = {"name": "Aug0", "rarity": "gold", "api_name": "", "display_tags": [], "desc": ""}  # same name
    raw = tmp_path / "raw" / "rel1"
    raw.mkdir(parents=True)
    (raw / "combos.json").write_text(json.dumps({"rows": [
        {"comboId": 1, "championId": "Champ0", "augmentNames": [{"en": "Aug0"}, {"en": "Nope"}], "types": ["god"],
         "url": "u"},
        {"comboId": 2, "championId": "Unknown", "augmentNames": [{"en": "Aug1"}], "types": []}]}), encoding="utf-8")
    man = arammayhem.build_tables(raw, tmp_path / "out", s, prefer={"0": {"2000"}})
    assert man["rows"]["combos"] == 1 and man["rows_with_unresolved"] == 2
    rows = arammayhem.load_combos(tmp_path / "out" / "rel1")
    assert rows[0]["augment_ids"] == ["2000"] and rows[0]["types"] == ["god"]       # prefers the id with data
    assert read_csv(tmp_path / "out" / "rel1" / "combos.csv")[0]["unresolved"] == "Nope"


def test_parse_pools():
    pools, weights, descs = arammeta.parse_pools({
        "pools": [{"id": "p1", "family": "stat", "label_en": "Ability Haste", "augs": [1300, 1001]}],
        "champs": {"103": [["p1", 200], ["bad"]]},
        "augs": {"1300": {"en": "Eureka", "desc_en": "Gain haste."}}})
    assert [p["augment_id"] for p in pools] == ["1300", "1001"]
    assert weights == [{"champion_id": "103", "pool_id": "p1", "weight": 200}]
    assert descs == [{"augment_id": "1300", "name": "Eureka", "desc": "Gain haste."}]


def test_previous_patch_commit(tmp_path):
    repo = tmp_path / "r"
    (repo / "docs" / "api").mkdir(parents=True)

    def git(*a):
        return subprocess.run(["git", *a], cwd=repo, check=True, capture_output=True, text=True).stdout.strip()

    git("init", "-q")
    git("config", "user.email", "t@example.com")
    git("config", "user.name", "t")
    commits = {}
    for i, patch in enumerate(["16.22", "16.23", "16.23", "16.24", "16.24"]):
        (repo / "docs" / "api" / "tier-list.json").write_text(json.dumps({"patch_prefix": patch, "i": i}))
        git("add", "-A")
        git("commit", "-q", "-m", f"c{i}")
        commits[i] = git("rev-parse", "HEAD")
    assert arammeta.previous_patch_commit(repo, "16.24") == (commits[2], "16.23")
    assert arammeta.previous_patch_commit(repo, "16.22") is None       # nothing older in the history


def test_resolve_item_and_quest_items():
    s = make_static()
    s.augments["1156"] = {"name": "Wooglet's Witchcap", "rarity": "prismatic", "api_name": "", "display_tags": [],
                          "desc": "Immediate: Gain Needlessly Large Rod. Requirement: Possess Rabadon's Deathcap and "
                                  "Zhonya's Hourglass. Reward: Gain Wooglet's Witchcap."}
    assert resolve_item(s, "rabadon's deathcap") == AP_ITEM
    assert resolve_item(s, "infinity") == AD_ITEM
    assert resolve_item(s, "nothing") is None
    assert quest_items(s, "1156") == [AP_ITEM, "3157"]
    assert quest_items(s, "1000") == []


def test_credit_links_to_champion_page():
    s = make_static()
    assert arammeta.credit(s, "0") == "Data: AramMeta (https://arammeta.com/en/champions/champ0/?ref=hexplan)"
    assert arammeta.credit(s, "999") == arammeta.ATTRIBUTION and "?ref=hexplan" in arammeta.ATTRIBUTION


def test_planned_build_fills_empty_slots():
    usual = {AP_ITEM: 0.6, AD_ITEM: 0.2}
    b = F.planned_build({AD_ITEM: 1.0}, usual, slots=5)
    assert b[AD_ITEM] == 1.0 and b[AP_ITEM] == pytest.approx(4.0)     # 4 free slots, all from the other usual item
    assert F.planned_build({}, usual, slots=2) == {AP_ITEM: pytest.approx(1.5), AD_ITEM: pytest.approx(0.5)}
    assert F.planned_build({"1": 1, "2": 1, "3": 1, "4": 1, "5": 1}, usual) == {k: 1.0 for k in "12345"}


def test_item_lines_follow_what_you_own():
    from hexplan.recommend import item_lines
    from hexplan.static import StaticData

    st = StaticData(items={i: {"name": n} for i, n in
                           {"1": "Luden", "2": "Shadowflame", "3": "Rite", "4": "Deathcap", "5": "Malignance",
                            "6": "Stormsurge"}.items()})
    row = lambda core, games, opt, og, lcb, lift: {"core": core, "group_name": "AP", "group_games": games,
                                                    "option_item": opt, "option_games": og, "option_lcb": lcb,
                                                    "option_lift": lift}
    groups = {"a": [row("1+2", 9000, "3", 5000, 0.03, 0.034), row("1+2", 9000, "4", 4000, 0.01, 0.006)],
              "b": [row("5+2", 5000, "4", 3000, 0.0, -0.001), row("5+2", 5000, "6", 2000, -0.01, -0.004)]}
    assert item_lines(groups, st)[0] == "Items (AP): Luden + Shadowflame, then Rite (+3.4) or Deathcap (+0.6)"
    assert item_lines(groups, st, ["1", "2", "3"]) == ["Next item (AP, you have Luden + Shadowflame): Deathcap (+0.6)"]
    assert item_lines(groups, st, ["5"]) == ["Finish the core (AP): Shadowflame, then Deathcap (-0.1) or Stormsurge (-0.4)"]
    assert len(item_lines(groups, st, ["99"])) == 2                       # nothing relevant owned: the usual groups


def test_item_lines_only_name_items_that_can_be_held_together():
    from hexplan.live import i18n
    from hexplan.recommend import item_lines
    from hexplan.static import StaticData

    st = StaticData(items={i: {"name": n, "from": f} for i, n, f in
                           [("1", "Luden", []), ("2", "Shadowflame", []), ("3", "Void Staff", ["9"]),
                            ("4", "Cryptbloom", ["9"]), ("5", "Deathcap", []), ("6", "Terminus", []),
                            ("7", "Kraken", []), ("8", "Mortal Reminder", []), ("9", "Blighting Jewel", [])]})
    row = lambda name, core, games, opt, lcb: {"core": core, "group_name": name, "group_games": games,
                                               "option_item": opt, "option_games": 5000, "option_lcb": lcb,
                                               "option_lift": lcb}
    ap = [row("AP", "1+2", 9000, "3", 0.03), row("AP", "1+2", 9000, "4", 0.02), row("AP", "1+2", 9000, "5", 0.01)]
    on_hit = [row("On-hit", "7+6", 8000, "8", 0.02)]
    groups = {"a": ap, "b": on_hit}
    # Void Staff and Cryptbloom exclude each other; Terminus excludes Mortal Reminder: a core without "then"
    assert item_lines(groups, st) == ["Items (AP): Luden + Shadowflame, then Void Staff (+3.0) or Deathcap (+1.0)",
                                      "Items (On-hit): Kraken + Terminus"]
    assert item_lines(groups, st, ["1", "2", "4"]) == ["Next item (AP, you have Luden + Shadowflame): Deathcap (+1.0)"]
    assert "Void Staff" in item_lines(groups, st, ["1", "2", "9"])[0]     # its own component doesn't exclude it
    assert item_lines(groups, st, ["7", "4"]) == \
        ["Items (AP): Luden + Shadowflame, then Deathcap (+1.0)"]          # no Terminus next to Cryptbloom
    assert item_lines({"a": ap[:1]}, st, ["1", "2", "3"]) == []           # all bought: no empty "Finish the core"
    assert i18n.plan_line("Items (Crit): Kraken + Terminus", i18n.HANS) == "出装（暴击）：Kraken + Terminus"
    assert i18n.plan_line("Items for this augment (Crit): Kraken + Terminus", i18n.HANT) == \
        "配合此海克斯（暴擊）：Kraken + Terminus"


def test_a_staff_that_transforms_does_not_exclude_what_it_becomes():
    from hexplan.recommend import item_lines
    from hexplan.static import StaticData

    st = StaticData(items={i: {"name": n, "from": []} for i, n in           # as in Data Dragon: no link between them
                           {"3003": "Archangel's Staff", "3040": "Seraph's Embrace", "1": "Rod of Ages",
                            "2": "Riftmaker", "3": "Sterak's Gage"}.items()})
    groups = {"a": [{"core": "1+3040", "group_name": "AP", "group_games": 9000, "option_item": o, "option_games": 5000,
                     "option_lcb": 0.02, "option_lift": 0.02} for o in ("3", "2")]}
    assert item_lines(groups, st, ["3003"]) == ["Finish the core (AP): Rod of Ages, then Riftmaker (+2.0)"]
    assert item_lines(groups, st, ["1", "3003"]) == \
        ["Next item (AP, you have Rod of Ages + Archangel's Staff): Riftmaker (+2.0)"]       # it turns by itself


def test_transformed_items_follow_the_rules_of_the_item_you_buy():
    from hexplan.item_groups import can_add
    from hexplan.static import StaticData

    st = StaticData(items={i: {"name": n, "from": f} for i, n, f in
                           [("3070", "Tear of the Goddess", []), ("3003", "Archangel's Staff", ["3070"]),
                            ("3040", "Seraph's Embrace", []), ("3004", "Manamune", ["3070"]), ("3042", "Muramana", [])]})
    assert not can_add(st, ["3042"], ["3003"])                # Manamune can't be bought next to Archangel's Staff ...
    assert can_add(st, ["3042"], ["3040"]) and can_add(st, ["3042"], ["3003", "3040"])   # ... but next to Seraph's
    assert can_add(st, ["3040"], ["3070"]) and can_add(st, ["3042"], ["3004"])           # its own parts
    assert can_add(st, ["3040", "3042"], [])


def test_the_upgrade_line_names_items_that_can_be_bought(tmp_path):
    from hexplan.model import Model
    from hexplan.recommend import plan
    from hexplan.sources import write_csv, write_json
    from hexplan.static import StaticData

    sheen = {"3078": "Trinity Force", "3508": "Essence Reaver", "3100": "Lich Bane"}
    st = StaticData(augments={"1996": {"name": "Upgrade Sheen"}}, items={
        "3057": {"name": "Sheen", "total": 900, "into": list(sheen), "from": [], "desc": ""},
        **{i: {"name": n, "total": 3000, "into": [], "from": ["3057"], "desc": ""} for i, n in sheen.items()}})
    am = tmp_path / "processed" / "arammeta" / "16.24"
    write_csv(am / "champion_items.csv", [{"champion_id": "81", "kind": "item", "items": i, "pick": p, "lift": 0.01}
                                          for i, p in (("3078", 0.6), ("3508", 0.3))],
              ["champion_id", "kind", "items", "pick", "lift"])
    write_csv(am / "item_groups.csv", [], ["champion_id", "group"])
    write_json(am / "manifest.json", {})

    def upgrades(owned):
        lines = plan("81", "1996", st, tmp_path, Model({}, {}), owned=owned)
        return [ln.split(", in")[0] for ln in lines if "upgrades" in ln]

    assert upgrades([]) == ["- This augment upgrades Sheen: build Trinity Force"]      # not "(or Essence Reaver)"
    assert upgrades(["3057"]) == upgrades([])
    assert upgrades(["3508"]) == ["- This augment upgrades Sheen: you have Essence Reaver."]
    assert upgrades(["3100"]) == ["- This augment upgrades Sheen: you have Lich Bane."]     # no other one fits now


def test_item_groups_rank_by_lift_and_flag_a_weaker_popular_build():
    """Ashe in 16.24: the most played build (AP) wins about 6.6 points less than crit, so crit comes first and the
    AP build is named as popular but weaker."""
    from hexplan.live import i18n
    from hexplan.recommend import item_lines, ranked_groups
    from hexplan.static import StaticData

    st = StaticData(items={i: {"name": n} for i, n in
                           {"1": "Malignance", "2": "Mandate", "3": "Deathcap", "4": "Yun Tal", "5": "Runaan",
                            "6": "Bloodthirster", "7": "Rare"}.items()})
    row = lambda name, core, games, lift, opt: {"group_name": name, "core": core, "group_games": games,
                                                "group_lift": lift, "option_item": opt, "option_games": 5000,
                                                "option_lcb": 0.01, "option_lift": 0.02}
    groups = {"ap": [row("AP", "1+2", 290000, -0.019, "3")], "crit": [row("Crit", "4+5", 75000, 0.047, "6")],
              "odd": [row("Odd", "7+3", 9000, 0.09, "6")]}           # too rarely played to come first
    assert [g[0]["group_name"] for g in ranked_groups(groups)] == ["Crit", "AP", "Odd"]
    lines = item_lines(groups, st)
    assert lines[0] == "Items (Crit): Yun Tal + Runaan, then Bloodthirster (+2.0)"
    assert lines[1].startswith("Items (AP)")                         # shown as the second build: no warning
    groups["mid"] = [row("Mid", "4+6", 60000, 0.03, "3")]
    lines = item_lines(groups, st)
    assert lines[-1] == "Popular but weaker (AP): Malignance + Mandate, wins 6.6 pp less than the first build"
    assert i18n.item_note(lines) is None                              # not an augment-specific note
    assert i18n.short_plan(lines)[-1] == "Popular but weaker (AP): Malignance + Mandate"
    assert i18n.plan_line("Popular but weaker (AP): Malignance + Mandate", i18n.HANS) == \
        "热门但胜率较低（AP）：Malignance + Mandate，不建议"
    groups["ap"][0]["group_lift"] = 0.04                              # close to the best: no warning
    assert not any(ln.startswith("Popular") for ln in item_lines(groups, st))


def test_the_live_helper_loads_the_features_once_for_all_champions(monkeypatch, tmp_path):
    pytest.importorskip("rapidfuzz")
    from hexplan import category
    from hexplan.live.engine import Recommender
    from hexplan.sources import write_json

    s, m, cat = make_static(), make_model(), make_cat()
    loads = []
    monkeypatch.setattr(category.CategoryData, "load", classmethod(lambda cls, am: loads.append(am) or cat))
    write_json(tmp_path / "category.json", {"beta": {k: 0.5 for k in category.PREDICTORS}, "k": 100.0, "name": "x",
                                            "tested_against": "y"})
    rec = Recommender.__new__(Recommender)
    rec.static, rec.model, rec.am, rec._ctx = s, m, tmp_path, {}
    for cid in ("0", "1", "2", "1"):
        rec.prepare(cid)
    assert len(loads) == 1 and rec._ctx["0"][0] is rec._ctx["2"][0]
    alone = make_model()                                     # and the prior is the one a fresh start gives
    fresh = Recommender.__new__(Recommender)
    fresh.static, fresh.model, fresh.am, fresh._ctx = s, alone, tmp_path, {}
    fresh.prepare("2")
    mine = {k: v for k, v in m.prior.items() if k[0] == "2"}
    assert mine and mine == alone.prior
