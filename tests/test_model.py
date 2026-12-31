"""Model and analysis on synthetic data with known effects, so we can check the estimators recover them."""

import json
import math
import random

import pytest

from hexplan import analysis
from hexplan.model import Model, score_offers
from hexplan.recommend import resolve_augment, upgrade_item
from hexplan.sources import write_csv
from hexplan.sources.arammeta import AUGMENT_FIELDS, CHAMPION_FIELDS
from hexplan.static import StaticData

TAU_AUG, TAU_ROUND = 0.03, 0.01


def synth(tmp, seed, true=None, champs=40, augs=60, games=(400, 20000)):
    """Write champions.csv / champion_augments.csv. `true` holds the true lifts and round deviations so a second
    patch can share them (an independent sample of the same effects)."""
    rng = random.Random(seed)
    if true is None:
        true = {(c, a): (rng.gauss(0, TAU_AUG), [rng.gauss(0, TAU_ROUND) for _ in range(4)])
                for c in range(champs) for a in range(augs)}
    champ_rows, aug_rows = [], []
    for c in range(champs):
        base = 0.5 + rng.gauss(0, 0.02)
        champ_rows.append({"champion_id": str(c), "name": f"C{c}", "games": 10 ** 6, "wr": base, "raw_wr": base})
        for a in range(augs):
            lift, devs = true[(c, a)]
            row = {"champion_id": str(c), "augment_id": str(1000 + a), "rarity": ["silver", "gold", "prismatic"][a % 3]}
            n_tot = w_tot = 0
            for k in range(4):
                n = rng.randint(*games) // 4
                p = min(0.99, max(0.01, base + lift + devs[k]))
                w = p + rng.gauss(0, math.sqrt(p * (1 - p) / n))
                row.update({f"r{k + 1}_games": n, f"r{k + 1}_raw_wr": w, f"r{k + 1}_wr": w})
                n_tot += n
                w_tot += w * n
            raw = w_tot / n_tot
            row.update(games=n_tot, wr=(raw * n_tot + base * 20) / (n_tot + 20))   # arammeta's pair_k = 20
            row["lift"] = row["wr"] - base
            aug_rows.append(row)
    write_csv(tmp / "champions.csv", champ_rows, CHAMPION_FIELDS)
    write_csv(tmp / "champion_augments.csv", aug_rows, AUGMENT_FIELDS)
    return true


def test_shrinkage_recovers_true_variances(tmp_path):
    synth(tmp_path, 1)
    m = Model.load(tmp_path)
    assert math.sqrt(m.shrink.tau2_aug) == pytest.approx(TAU_AUG, rel=0.15)
    # Round deviations here are centred within each champion's round baseline, which removes a little variance.
    assert math.sqrt(m.shrink.tau2_round) == pytest.approx(TAU_ROUND, rel=0.25)
    assert m.shrink.k_aug == pytest.approx(0.25 / m.shrink.tau2_aug)


def test_no_round_effect_means_no_round_weight(tmp_path):
    rng = random.Random(3)
    true = {(c, a): (rng.gauss(0, TAU_AUG), [0.0] * 4) for c in range(30) for a in range(45)}
    synth(tmp_path, 3, true=true, champs=30, augs=45)
    m = Model.load(tmp_path)
    # Pure noise: tau2_round is near zero (it can land slightly above or below), so K_round is huge or infinite.
    assert m.shrink.k_round > 20000


def test_scoring_verdicts_and_round_comparison(tmp_path):
    synth(tmp_path, 2)
    m = Model.load(tmp_path)
    offer = ["1000", "1003", "1006"]
    res = score_offers(m, "0", offer + ["9999"], rnd=2)
    by = {r["augment_id"]: r for r in res["results"]}
    assert by["9999"]["verdict"] == "nodata" and "may not be offered" in by["9999"]["reasons"][0]
    assert [r["verdict"] for r in res["results"]].count("best") == 1
    assert res["best"] == max(offer, key=lambda a: by[a]["score"])
    assert all(0 < by[a]["round_weight"] < 1 for a in offer)
    no_round = score_offers(m, "0", offer)
    assert all(r.get("round_weight") is None for r in no_round["results"])
    # The same augment offered twice is a perfect tie.
    tie = score_offers(m, "0", ["1000", "1000"])
    assert tie["ties"] == ["1000"] and "near tie" in tie["advice"]


def test_calibration_file_overrides_k_round(tmp_path):
    synth(tmp_path, 4, champs=5, augs=9)
    (tmp_path / Model.CALIBRATION).write_text(json.dumps({"k_round": 5000, "old_patch": "16.23"}), encoding="utf-8")
    assert Model.load(tmp_path).shrink.k_round == 5000
    assert "16.23" in Model.load(tmp_path).shrink.k_round_source
    assert Model.load(tmp_path, calibrated=False).shrink.k_round != 5000
    default = Model.load(tmp_path, calibrated=False).shrink.k_round
    for broken in ('{"k_ro', "null"):                                    # the default until it is written again
        (tmp_path / Model.CALIBRATION).write_text(broken, encoding="utf-8")
        assert Model.calibration(tmp_path) == {} and Model.load(tmp_path).shrink.k_round == default


def test_replication_matches_prediction_when_effects_are_stable(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir(), b.mkdir()
    true = synth(a, 10)
    synth(b, 11, true=true)            # same true effects, independent games
    rep = analysis.replication(Model.load(a), Model.load(b), min_games=100)
    assert rep["lift"]["observed_r"] == pytest.approx(rep["lift"]["predicted_r"], abs=0.05)
    rd = rep["round_deviation"]
    assert rd["observed_r"] == pytest.approx(rd["predicted_r"], abs=0.08)
    # Calibrating on the observed r recovers roughly the true stable variance.
    assert math.sqrt(rd["tau2_stable"]) == pytest.approx(TAU_ROUND, rel=0.35)


def test_calibrate_tau2_inverts_the_prediction():
    pairs = [(1e-4, 2e-4), (5e-5, 5e-5), (3e-4, 1e-4)]
    tau2 = 1e-4
    r = analysis.predicted_r(tau2, pairs)
    v1, v2 = (1e-4 + 5e-5 + 3e-4) / 3, (2e-4 + 5e-5 + 1e-4) / 3
    assert r == pytest.approx(tau2 / math.sqrt((tau2 + v1) * (tau2 + v2)))
    assert analysis.calibrate_tau2(r, pairs) == pytest.approx(tau2, rel=1e-3)
    assert analysis.calibrate_tau2(-0.1, pairs) is None
    assert analysis.predicted_r(0.0, pairs) == 0.0


def test_pearson():
    assert analysis.pearson([1, 2, 3], [2, 4, 6]) == pytest.approx(1.0)
    assert analysis.pearson([1, 2], [1, 2]) is None


def test_decision_impact_runs(tmp_path):
    synth(tmp_path, 5, champs=6, augs=12)
    imp = analysis.decision_impact(Model.load(tmp_path), offers=200)
    assert set(imp["changed_share_by_round"]) == {1, 2, 3, 4}
    assert all(0 <= v <= 1 for v in imp["changed_share_by_round"].values())


def test_cross_server(tmp_path):
    synth(tmp_path, 6, champs=8, augs=15)
    m = Model.load(tmp_path)
    cn = {key: (s.overall.win - m.champions[s.champion_id]["win"], s.overall.games) for key, s in m.stats.items()}
    cs = analysis.cross_server(m, cn)
    assert cs["r"] == pytest.approx(1.0) and cs["same_sign_share_when_both_over_2pp"] == 1.0


def test_resolve_augment_prefers_ids_with_data_and_upgrade_link():
    s = StaticData(augments={"7": {"name": "Erosion", "rarity": "silver", "api_name": ""},
                             "1028": {"name": "Erosion", "rarity": "silver", "api_name": "ARAM_Erosion"},
                             "1500": {"name": "Upgrade Zhonya's", "rarity": "silver", "api_name": ""}},
                   items={"3157": {"name": "Zhonya's Hourglass", "total": 3250, "purchasable": True, "tags": [],
                                   "into": [], "from": []},
                          "2420": {"name": "Seeker's Armguard", "total": 1600, "purchasable": True, "tags": [],
                                   "into": ["3157"], "from": []}})
    assert resolve_augment(s, "erosion", prefer={"1028"}) == "1028"   # Arena and Mayhem share the name
    assert resolve_augment(s, "erosion", prefer=set()) == "7"
    assert resolve_augment(s, "1028", prefer=set()) == "1028"
    assert resolve_augment(s, "nothing", prefer=set()) is None
    assert upgrade_item(s, "1500") == "3157"
    assert upgrade_item(s, "1028") is None


def test_names_in_a_chinese_client_and_names_without_letters():
    from hexplan.recommend import resolve_item
    from hexplan.show import find_champion

    item = lambda name: {"name": name, "total": 1300, "purchasable": True, "tags": [], "into": [], "from": []}
    s = StaticData(champions={"62": "Wukong", "20": "Nunu & Willump", "36": "Dr. Mundo"},
                   champion_info={"62": {"ddragon_id": "MonkeyKing"}, "20": {"ddragon_id": "Nunu"}},
                   champion_names={"zh_cn": {"62": "齐天大圣"}, "zh_tw": {"62": "悟空"}},
                   augments={"5": {"name": "???"}, "1100": {"name": "Eureka"}, "1200": {"name": "Erosion"},
                             "1300": {"name": "Eruption"}},
                   augment_names={"zh_cn": {"1100": "尤里卡", "1200": "侵蚀", "1300": "爆发"},
                                  "zh_my": {"1100": "尤里卡", "1200": "腐蚀", "1300": "侵蚀"}},
                   items={"1038": item("B. F. Sword"), "772139": item(""), "3134": item("Serrated Dirk"),
                          "2020": item("The Brutalizer"), "221038": item("B.F. Swords")},
                   item_names={"zh_cn": {"1038": "暴风之剑", "221038": "暴风之剑", "772139": "", "2020": "残暴之力"},
                               "zh_my": {"3134": "残暴之力"}})
    every = {"5", "1100", "1200", "1300"}
    assert resolve_augment(s, "尤里卡", every) == resolve_augment(s, "eureka", every) == "1100"
    assert resolve_augment(s, "海克斯", every) is None          # not "???", whose name has no letters
    assert resolve_augment(s, "???", every) == "5"
    assert resolve_augment(s, "!!", every) is None and resolve_augment(s, "", every) is None
    assert resolve_augment(s, "侵蚀", every) is None            # a different augment in each client: don't guess
    assert resolve_augment(s, "侵蚀", {"1300"}) is None         # also when only one has data for this champion
    s.augments.update({"308": {"name": "Firefox"}, "1308": {"name": "FireFox"}})
    assert resolve_augment(s, "Firefox", {"1308"}) == "1308"   # the one with data, whatever the exact spelling
    assert resolve_item(s, "暴风之剑") == resolve_item(s, "bf sword") == "1038"
    assert resolve_item(s, "无尽之刃") is None and resolve_item(s, "") is None
    assert resolve_item(s, "残暴之力") is None                  # two items; a mode's copy of one item is no problem
    s.augment_names["zh_cn"].update({"1200": "罪恶快感", "1300": "罪恶快感！"})
    assert resolve_augment(s, "罪恶快感", every) == "1200" and resolve_augment(s, "罪恶快感！", every) == "1300"
    assert [find_champion(s, q) for q in ("MonkeyKing", "悟空", "齐天大圣", "wukong")] == ["62"] * 4
    assert find_champion(s, "nunu") == "20" and find_champion(s, "Dr Mundo") == "36"
    assert find_champion(s, "???") is None and find_champion(s, "阿狸") is None
