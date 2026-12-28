"""Does context help? Tests that need only aggregate data.

1. Replication across patches: if a champion x augment x round deviation is real, the previous patch (an independent
   sample of games) should predict it. Same for overall lifts. Compared with the correlation the shrinkage model
   predicts from its own tau^2 and the sampling noise.
2. Decision impact: on random offers of three same-rarity augments, how often the round changes the best pick.
3. Cross-server: champion x augment lifts on TW (arammeta) vs CN (aramhex-data, CC BY-NC 4.0).

Outputs summary statistics only (no per-augment win rates).
"""

from __future__ import annotations

import json
import math
import random
from pathlib import Path

from .model import Model, score_offers

MIN_GAMES = 300


def pearson(xs: list[float], ys: list[float]) -> float | None:
    n = len(xs)
    if n < 3:
        return None
    mx, my = sum(xs) / n, sum(ys) / n
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    sxx = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    return sxy / math.sqrt(sxx * syy) if sxx and syy else None


def _round_dev(m: Model, s, k):
    c, d = s.rounds.get(k), m.round_dev(s, k)
    if not c or d is None:
        return None
    return d, c.games, s.overall.games, m.champions[s.champion_id]["win"]


def replication(new: Model, old: Model, min_games: int = MIN_GAMES) -> dict:
    """Correlation of overall lifts and of round deviations between two patches, and what the model predicts."""
    lift_new, lift_old, lift_noise = [], [], []
    dev_new, dev_old, noise_pairs = [], [], []
    t_a, t_r = new.shrink.tau2_aug, new.shrink.tau2_round
    for key, s in new.stats.items():
        o = old.stats.get(key)
        if not o or o.champion_id not in old.champions:
            continue
        b_n, b_o = new.champions[s.champion_id]["win"], old.champions[o.champion_id]["win"]
        if s.overall.games >= min_games and o.overall.games >= min_games:
            lift_new.append(s.overall.win - b_n)
            lift_old.append(o.overall.win - b_o)
            lift_noise.append((b_n * (1 - b_n) / s.overall.games, b_o * (1 - b_o) / o.overall.games))
        for k in s.rounds:
            dn, do = _round_dev(new, s, k), _round_dev(old, o, k)
            if not dn or not do or dn[1] < min_games or do[1] < min_games:
                continue
            dev_new.append(dn[0])
            dev_old.append(do[0])
            v_n = dn[3] * (1 - dn[3]) * max(1 / dn[1] - 1 / dn[2], 0)
            v_o = do[3] * (1 - do[3]) * max(1 / do[1] - 1 / do[2], 0)
            noise_pairs.append((v_n, v_o))
    r_dev = pearson(dev_new, dev_old)
    tau2_stable = calibrate_tau2(r_dev, noise_pairs) if r_dev is not None and noise_pairs else None
    return {"min_games": min_games,
            "lift": {"cells": len(lift_new), "observed_r": pearson(lift_new, lift_old),
                     "predicted_r": predicted_r(t_a, lift_noise)},
            "round_deviation": {"cells": len(dev_new), "observed_r": r_dev,
                                "predicted_r": predicted_r(t_r, noise_pairs),
                                "tau2_stable": tau2_stable,
                                "k_round_calibrated": (0.25 / tau2_stable) if tau2_stable else None}}


def predicted_r(tau2: float, noise_pairs: list[tuple[float, float]]) -> float | None:
    """Pearson r expected across cells when every cell's true effect (variance tau2) is the same in both samples and
    only sampling noise differs: tau2 / sqrt((tau2 + mean v1)(tau2 + mean v2)). Pooled, because Pearson pools the
    variances; averaging per-cell reliabilities overstates r when cell sizes differ a lot."""
    if not noise_pairs or tau2 <= 0:
        return 0.0 if noise_pairs else None
    v1 = sum(a for a, _ in noise_pairs) / len(noise_pairs)
    v2 = sum(b for _, b in noise_pairs) / len(noise_pairs)
    return tau2 / math.sqrt((tau2 + v1) * (tau2 + v2))


def calibrate_tau2(r_obs: float, noise_pairs: list[tuple[float, float]]) -> float | None:
    """The stable variance tau^2 for which predicted_r equals r_obs (bisection; predicted_r increases with tau^2)."""
    if r_obs <= 0 or r_obs >= 1:
        return None
    pred = lambda t: predicted_r(t, noise_pairs)
    lo, hi = 1e-9, 1.0
    for _ in range(100):
        mid = math.sqrt(lo * hi)
        lo, hi = (mid, hi) if pred(mid) < r_obs else (lo, mid)
    return math.sqrt(lo * hi)


def decision_impact(m: Model, offers: int = 20000, min_games: int = 1000, seed: int = 7) -> dict:
    """Random offers of 3 same-rarity augments with >= min_games overall: share where the round changes the pick."""
    rng = random.Random(seed)
    pools: dict[tuple[str, str], list[str]] = {}
    for (cid, aid), s in m.stats.items():
        if s.overall.games >= min_games:
            pools.setdefault((cid, s.rarity), []).append(aid)
    keys = [k for k, v in pools.items() if len(v) >= 3]
    changed = {k: 0 for k in (1, 2, 3, 4)}
    gaps = []
    for _ in range(offers):
        cid, rarity = rng.choice(keys)
        offer = rng.sample(pools[(cid, rarity)], 3)
        base = score_offers(m, cid, offer)["best"]
        for k in changed:
            res = score_offers(m, cid, offer, k)
            if res["best"] != base:
                changed[k] += 1
                by_id = {r["augment_id"]: r for r in res["results"]}
                gaps.append(by_id[res["best"]]["score"] - by_id[base]["score"])
    return {"offers": offers, "min_games": min_games, "k_round": m.shrink.k_round,
            "changed_share_by_round": {k: v / offers for k, v in changed.items()},
            "mean_gain_when_changed_pp": sum(gaps) / len(gaps) if gaps else 0.0}


def load_cn_lifts(aramhex_bundled: Path) -> dict[tuple[str, str], tuple[float, float]]:
    """aramhex-data (CN): {(champion, augment): (lift, games)} from heroes.json and hero_augments.json."""
    heroes = json.loads((aramhex_bundled / "heroes.json").read_text(encoding="utf-8"))
    ha = json.loads((aramhex_bundled / "hero_augments.json").read_text(encoding="utf-8"))
    out = {}
    for cid, augs in ha.items():
        base = (heroes.get(cid) or {}).get("win_rate")
        if base is None:
            continue
        for aid, x in augs.items():
            if x.get("games") and x.get("win_rate") is not None:
                out[(str(cid), str(aid))] = (x["win_rate"] - base, x["games"])
    return out


def cross_server(tw: Model, cn: dict[tuple[str, str], tuple[float, float]], min_games: int = 1000) -> dict:
    xs, ys = [], []
    for key, s in tw.stats.items():
        c = cn.get(key)
        if c and s.overall.games >= min_games and c[1] >= min_games:
            xs.append(s.overall.win - tw.champions[s.champion_id]["win"])
            ys.append(c[0])
    # Same-sign share among cells where both lifts are clearly away from zero.
    clear = [(x, y) for x, y in zip(xs, ys) if abs(x) > 0.02 and abs(y) > 0.02]
    return {"min_games": min_games, "cells": len(xs), "r": pearson(xs, ys),
            "same_sign_share_when_both_over_2pp": (sum(1 for x, y in clear if x * y > 0) / len(clear)) if clear else None,
            "cells_over_2pp": len(clear)}


def render(results: dict) -> str:
    sh = results["shrinkage"]
    rep, imp = results.get("replication"), results["decision_impact"]
    f = lambda x: "n/a" if x is None else f"{x:.2f}"
    lines = ["# hexplan findings", "", f"Generated from: {results['sources']}", "",
             f"## Shrinkage estimated from the data ({results.get('new_patch', '?')}, TW)",
             f"- Augment lift: tau = {math.sqrt(max(sh['tau2_aug'], 0)) * 100:.2f} pp, K_aug = {sh['k_aug']:.0f} games "
             f"({sh['cells_aug']} cells). aramhex uses a fixed k = 300.",
             f"- Pick-round deviation: tau = {math.sqrt(max(sh['tau2_round'], 0)) * 100:.2f} pp, "
             f"K_round = {sh['k_round']:.0f} games ({sh['cells_round']} cells)."]
    if rep:
        lines += ["", f"## Replication: {results.get('old_patch', '?')} -> {results.get('new_patch', '?')} "
                      f"(cells with >= {rep['min_games']} games in both)",
                  f"- Overall lift: r = {f(rep['lift']['observed_r'])} observed vs {f(rep['lift']['predicted_r'])} "
                  f"predicted ({rep['lift']['cells']} cells)",
                  f"- Round deviation: r = {f(rep['round_deviation']['observed_r'])} observed vs "
                  f"{f(rep['round_deviation']['predicted_r'])} predicted ({rep['round_deviation']['cells']} cells)"]
        rd = rep["round_deviation"]
        if rd.get("tau2_stable"):
            lines.append(f"- Calibrated on this replication: stable round tau = {math.sqrt(rd['tau2_stable']) * 100:.2f} pp, "
                         f"K_round = {rd['k_round_calibrated']:.0f} games (used by `recommend`)")
    lines += ["", f"## Decision impact ({imp['offers']} random 3-augment offers, same rarity, >= {imp['min_games']} games, "
                  f"K_round = {imp.get('k_round', 0):.0f})",
              "- Best pick changes when the round is known: "
              + ", ".join(f"round {k} {v * 100:.1f}%" for k, v in imp["changed_share_by_round"].items()),
              f"- When it changes, the new pick scores {imp['mean_gain_when_changed_pp']:.2f} pp higher on average "
              "(by the round model itself, so this is not an independent test)"]
    cs = results.get("cross_server")
    if cs:
        lines += ["", f"## Cross-server: TW (arammeta) vs CN (aramhex-data), cells with >= {cs['min_games']} games each",
                  f"- Champion x augment lift: r = {f(cs['r'])} ({cs['cells']} cells)",
                  f"- Same sign when both lifts exceed 2 pp: {f(cs['same_sign_share_when_both_over_2pp'])} "
                  f"({cs['cells_over_2pp']} cells)"]
    lines += render_category(results.get("category"), results.get("old_patch", "?"))
    lines += render_curated(results.get("curated"))
    lines += ["", "Data: AramMeta (https://arammeta.com/?ref=hexplan); aramhex-data (CC BY-NC 4.0); "
                  "curated combos: Data: arammayhem.com (https://arammayhem.com/data/, CC BY 4.0)."]
    return "\n".join(lines) + "\n"


PRED_LABEL = {"kit": "champion kit (passive + abilities text)", "class": "champion class and range (Riot tags)", "items": "champion's usual items",
              "pool_weight": "Riot's offer weight for the augment's groups", "pool_data":
              "champion's results with the other augments in the same Riot groups (leave-one-out)"}
EST_LABEL = {"zero": "toward 0 (before)", "augment": "toward the augment's mean on other champions",
             "category": "toward augment mean + category fit", "category_text_only": "toward augment mean + champion/item fit only"}


def render_category(cat: dict | None, old_patch: str) -> list[str]:
    if not cat:
        return []
    f = lambda x: "n/a" if x is None else f"{x:.2f}"
    out = ["", "## Category fit: what explains an augment being better on one champion than on others",
           "Correlation with the champion-specific part of the lift (lift minus the augment's mean on other "
           "champions), cells with >= 1000 games:"]
    out += [f"- {PRED_LABEL[k]}: r = {f(v)}" for k, v in cat["predictor_r"].items()]
    sim = cat.get("simulated") or {}
    if sim.get("cells"):
        out += ["", f"Small samples, tested against {old_patch} (independent games): {sim['cells']} cells with >= 3000 "
                    "games are cut down to n games, then each estimator predicts the old patch's lift. Cells: share of "
                    "the estimation error removed versus shrinking toward 0 / how often the best of 3 same-rarity "
                    "offers matches the old patch's best.", "",
                "| games | " + " | ".join(EST_LABEL.values()) + " |",
                "|---|" + "---|" * len(EST_LABEL)]
        for n in (100, 300, 1000):
            r = sim.get(n)
            if r:
                out.append(f"| {n} | " + " | ".join(
                    f"{r['error_removed_vs_zero'].get(k, 0) * 100:.0f}% / {r['pick_agreement'].get(k, 0) * 100:.0f}%"
                    for k in EST_LABEL) + " |")
    if cat.get("test_cells"):
        ex = cat["excess_mse"]
        out += ["", f"Naturally thin cells (< 1500 games in the new patch, >= 2000 in {old_patch}): {cat['test_cells']} "
                    "cells. Error removed versus toward 0: "
                + ", ".join(f"{k} {(1 - ex[k] / ex['zero']) * 100:.0f}%" for k in EST_LABEL if k != "zero")
                + "; same pick: " + ", ".join(f"{k} {v * 100:.0f}%" for k, v in cat["pick_agreement"].items())]
    used = cat.get("used")
    if used:
        out.append(f"- `recommend` shrinks toward: {EST_LABEL[used['name']]} (K = {used['k']:.0f} games); "
                   "coefficients: " + ", ".join(f"{k} {v:+.3f}" for k, v in used["beta"].items()))
    return out


def curated_check(model: Model, combos: list[dict]) -> dict:
    """How do editorial labels line up with the measured lift? For single-augment combos, the percentile of the
    augment's lift among that champion's augments of the same rarity (>= 300 games)."""
    by_cr: dict[tuple[str, str], list[float]] = {}
    for (c, a), s in model.stats.items():
        if s.overall.games >= 300:
            by_cr.setdefault((c, s.rarity), []).append(model.overall_lift(s))
    out: dict[str, dict] = {}
    for combo in combos:
        if len(combo["augment_ids"]) != 1:
            continue
        s = model.stats.get((combo["champion_id"], combo["augment_ids"][0]))
        if not s or s.overall.games < 300:
            continue
        pool = by_cr.get((s.champion_id, s.rarity), [])
        if len(pool) < 5:
            continue
        lift = model.overall_lift(s)
        pct = sum(x < lift for x in pool) / len(pool)
        for t in combo["types"] or ["(none)"]:
            d = out.setdefault(t, {"n": 0, "pct": 0.0, "lift": 0.0})
            d["n"] += 1
            d["pct"] += pct
            d["lift"] += lift
    for d in out.values():
        d["pct"] /= d["n"]
        d["lift"] /= d["n"]
    multi = sum(1 for c in combos if len(c["augment_ids"]) > 1)
    return {"single": out, "multi_combos": multi, "combos": len(combos)}


def _ordinal(n: int) -> str:
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def render_curated(cur: dict | None) -> list[str]:
    if not cur or not cur.get("single"):
        return []
    out = ["", "## Curated combos (arammayhem.com, editorial, not measured) against the measured lift",
           "Single-augment combos: mean percentile of the augment's lift among the champion's augments of the same "
           "rarity (50th = typical), and mean lift:"]
    for t, d in sorted(cur["single"].items(), key=lambda kv: -kv[1]["pct"]):
        out.append(f"- {t}: {_ordinal(round(d['pct'] * 100))} percentile, {d['lift']:+.1f} pp ({d['n']} combos)")
    out.append(f"- {cur['multi_combos']} of {cur['combos']} combos have 2+ augments. Their synergy cannot be measured "
               "with public data (no pair counts), so `recommend --held` shows them as unverified hints.")
    return out
