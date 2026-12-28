"""Category fit: does knowing what kind of augment it is, and what the champion and its items do, predict how good
the augment is on that champion beyond what the augment does on average?

Target, for champion c and augment a:  y_ca = L_ca - m_a,  L = raw lift, m_a = the augment's game-weighted mean
lift on the other champions. So y is the champion-specific part.

Predictors (each centred per augment across the champions that have it, so they explain y and not m_a):
  kit          fit of the augment's mechanics tags with the champion's passive + abilities text (features.py)
  class        fit with what the champion's Riot class (Mage, Marksman, ...) and range usually use
  items        fit with the champion's usual items (pick-weighted); at recommend time, with the items held
  pool_weight  Riot's own offer weight for the augment's groups on this champion (augment-pools.json)
  pool_data    how this champion does with the *other* augments in the same Riot groups (data, leave-one-out)

The prior for the shrinkage is then  prior_ca = m_a + sum_k beta_k * x_k,ca, fitted on one patch and tested on
the previous one (independent games), see evaluate().
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from pathlib import Path

from . import features as F
from .model import SIGMA2, Model
from .sources import read_csv
from .static import StaticData

PREDICTORS = ("kit", "class", "items", "pool_weight", "pool_data")
LOO_FAMILIES = {"stat", "function", "archetype", "inferred"}     # skip "unused" and "norandom" groups
FIT_MIN_GAMES = 1000
TEST_OLD_MIN_GAMES = 2000
THIN_NEW_MAX_GAMES = 1500


def _f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


@dataclass
class CategoryData:
    pools: dict[str, list[str]] = field(default_factory=dict)          # augment -> pool ids
    pool_label: dict[str, str] = field(default_factory=dict)
    pool_family: dict[str, str] = field(default_factory=dict)
    weights: dict[tuple[str, str], float] = field(default_factory=dict)   # (champion, pool) -> Riot offer weight
    descs: dict[str, str] = field(default_factory=dict)                 # fallback English descriptions
    usual_items: dict[str, dict[str, float]] = field(default_factory=dict)  # champion -> item -> pick rate

    @classmethod
    def load(cls, am_dir: Path) -> "CategoryData":
        d = cls()
        if (am_dir / "augment_pools.csv").is_file():
            for r in read_csv(am_dir / "augment_pools.csv"):
                d.pools.setdefault(r["augment_id"], []).append(r["pool_id"])
                d.pool_label[r["pool_id"]] = r["label"]
                d.pool_family[r["pool_id"]] = r["family"]
            for r in read_csv(am_dir / "pool_weights.csv"):
                d.weights[(r["champion_id"], r["pool_id"])] = _f(r["weight"]) or 0.0
            d.descs = {r["augment_id"]: r["desc"] for r in read_csv(am_dir / "augment_descriptions.csv")}
        if (am_dir / "champion_items.csv").is_file():
            for r in read_csv(am_dir / "champion_items.csv"):
                if r["kind"] == "item" and _f(r["pick"]):
                    d.usual_items.setdefault(r["champion_id"], {})[r["items"]] = _f(r["pick"])
        return d

    def pool_labels(self, aid: str) -> list[str]:
        return [self.pool_label[p] for p in self.pools.get(aid, [])]


class Features:
    """Raw (uncentred) predictor values per cell, and the per-augment centring."""

    def __init__(self, model: Model, static: StaticData, cat: CategoryData):
        self.model, self.static, self.cat = model, static, cat
        labels = {aid: cat.pool_labels(aid) for aid in {a for (_, a) in model.stats}}
        self.aug = {aid: F.augment_profile(static, aid, labels, cat.descs) for aid in labels}
        champs = sorted(model.champions)
        self.kit = {c: F.kit_profile(static, c) for c in champs}
        self.cls = {c: F.class_profile(static, c) for c in champs}
        self.cls_mean = F.centre(self.cls)
        self.build = {c: F.build_profile(static, cat.usual_items.get(c, {})) for c in champs}
        self.kit_mean, self.build_mean = F.centre(self.kit), F.centre(self.build)
        # Augment mean lift without each champion (leave-cell-out), from raw lifts.
        self._sum: dict[str, list[float]] = {}
        for (c, a), s in model.stats.items():
            lift = s.overall.win - model.champions[c]["win"]
            acc = self._sum.setdefault(a, [0.0, 0.0])
            acc[0] += s.overall.games * lift
            acc[1] += s.overall.games
        self._shrunk_dev: dict[tuple[str, str], float] = {}
        k = model.shrink.k_aug
        for (c, a), s in model.stats.items():
            d = (s.overall.win - model.champions[c]["win"]) - self.aug_mean(a, c)
            self._shrunk_dev[(c, a)] = d * s.overall.games / (s.overall.games + k)
        self._by_champ_pool: dict[tuple[str, str], list[tuple[str, float]]] = {}
        for (c, a), d in self._shrunk_dev.items():
            for p in cat.pools.get(a, []):
                if cat.pool_family.get(p) in LOO_FAMILIES:
                    self._by_champ_pool.setdefault((c, p), []).append((a, d))
        self._centres: dict[str, dict[str, float]] = {}

    def aug_mean(self, aid: str, exclude_champion: str | None = None) -> float:
        tot, n = self._sum.get(aid, (0.0, 0.0))
        if exclude_champion is not None:
            s = self.model.stats.get((exclude_champion, aid))
            if s:
                tot -= s.overall.games * (s.overall.win - self.model.champions[exclude_champion]["win"])
                n -= s.overall.games
        return tot / n if n > 0 else 0.0

    def raw(self, cid: str, aid: str, items: dict[str, float] | None = None) -> dict[str, float]:
        aug = self.aug.get(aid) or F.augment_profile(self.static, aid, {aid: self.cat.pool_labels(aid)},
                                                       self.cat.descs)
        build = F.build_profile(self.static, items) if items else self.build.get(cid, {})
        pools = self.cat.pools.get(aid, [])
        weights = [self.cat.weights.get((cid, p)) for p in pools]
        weights = [w for w in weights if w is not None]
        sib = [d for p in pools for (a2, d) in self._by_champ_pool.get((cid, p), []) if a2 != aid]
        return {"kit": F.fit(aug, self.kit.get(cid, {}), self.kit_mean),
                "class": F.fit(aug, self.cls.get(cid, {}), self.cls_mean),
                "items": F.fit(aug, build, self.build_mean),
                "pool_weight": (sum(weights) / len(weights) / 100.0) if weights else 1.0,
                "pool_data": sum(sib) / len(sib) if sib else 0.0}

    def centres(self, aid: str) -> dict[str, float]:
        """Mean of each predictor over the champions that have this augment."""
        if aid not in self._centres:
            rows = [self.raw(c, aid) for (c, a) in self.model.stats if a == aid]
            self._centres[aid] = {k: sum(r[k] for r in rows) / len(rows) if rows else 0.0 for k in PREDICTORS}
        return self._centres[aid]

    def x(self, cid: str, aid: str, items: dict[str, float] | None = None) -> dict[str, float]:
        raw, mu = self.raw(cid, aid, items), self.centres(aid)
        return {k: raw[k] - mu[k] for k in PREDICTORS}


def _solve(a: list[list[float]], b: list[float]) -> list[float]:
    """Gaussian elimination with partial pivoting (small systems only)."""
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(m[r][col]))
        m[col], m[piv] = m[piv], m[col]
        if abs(m[col][col]) < 1e-12:
            continue
        for r in range(n):
            if r != col:
                f = m[r][col] / m[col][col]
                m[r] = [x - f * y for x, y in zip(m[r], m[col])]
    return [m[i][n] / m[i][i] if abs(m[i][i]) > 1e-12 else 0.0 for i in range(n)]


def ols(xs: list[list[float]], ys: list[float], ridge: float = 1e-6) -> list[float]:
    k = len(xs[0])
    xtx = [[sum(r[i] * r[j] for r in xs) + (ridge if i == j else 0.0) for j in range(k)] for i in range(k)]
    xty = [sum(r[i] * y for r, y in zip(xs, ys)) for i in range(k)]
    return _solve(xtx, xty)


def pearson(xs, ys):
    n = len(xs)
    if n < 3:
        return None
    mx, my = sum(xs) / n, sum(ys) / n
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    sx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    sy = math.sqrt(sum((y - my) ** 2 for y in ys))
    return sxy / (sx * sy) if sx and sy else None


def _cells(model: Model, min_games: float):
    for key, s in model.stats.items():
        if s.overall.games >= min_games:
            yield key, s


def fit_prior(feats: Features, predictors=PREDICTORS) -> dict:
    """beta on cells with >= FIT_MIN_GAMES games; K for the residual around the prior (method of moments)."""
    m = feats.model
    xs, ys = [], []
    for (c, a), s in _cells(m, FIT_MIN_GAMES):
        x = feats.x(c, a)
        xs.append([x[k] for k in predictors])
        ys.append((s.overall.win - m.champions[c]["win"]) - feats.aug_mean(a, c))
    beta = dict(zip(predictors, ols(xs, ys))) if xs and predictors else {}
    return {"predictors": list(predictors), "beta": beta, "k": residual_k(feats, beta), "cells": len(xs)}


def prior(feats: Features, cid: str, aid: str, beta: dict, items=None) -> float:
    x = feats.x(cid, aid, items) if beta else {}
    return feats.aug_mean(aid, cid) + sum(beta[k] * x[k] for k in beta)


def residual_k(feats: Features, beta: dict) -> float:
    m = feats.model
    terms = []
    for (c, a), s in _cells(m, 100):
        b = m.champions[c]["win"]
        r = (s.overall.win - b) - prior(feats, c, a, beta)
        terms.append(r * r - b * (1 - b) / s.overall.games)
    tau2 = sum(terms) / len(terms) if terms else 0.0
    return SIGMA2 / tau2 if tau2 > 0 else math.inf


def evaluate(feats: Features, old: Model, seed: int = 7) -> dict:
    """Fit on the new patch, test on the old patch's independent games.

    1. Correlation of each predictor with y in the new patch (cells >= FIT_MIN_GAMES).
    2. For cells that are thin in the new patch (< THIN_NEW_MAX_GAMES) but well sampled in the old one
       (>= TEST_OLD_MIN_GAMES), predict the old lift with three estimators and compare the mean squared error
       (minus the old patch's own sampling noise, which is the same for all):
         zero      shrink toward 0, as hexplan and aramhex did so far
         augment   shrink toward the augment's mean lift on other champions
         category  shrink toward augment mean + category fit
    3. How often each estimator picks the same augment as the old patch's data, in random 3-augment offers made
       of thin cells of one champion and one rarity.
    """
    m = feats.model
    corr = {}
    ys, cols = [], {k: [] for k in PREDICTORS}
    for (c, a), s in _cells(m, FIT_MIN_GAMES):
        x = feats.x(c, a)
        ys.append((s.overall.win - m.champions[c]["win"]) - feats.aug_mean(a, c))
        for k in PREDICTORS:
            cols[k].append(x[k])
    for k in PREDICTORS:
        corr[k] = pearson(cols[k], ys)
    fits = {"augment": fit_prior(feats, predictors=()),
            "category": fit_prior(feats),
            "category_text_only": fit_prior(feats, predictors=("kit", "class", "items"))}
    k0 = m.shrink.k_aug

    def est(name, c, a, s):
        lift = s.overall.win - m.champions[c]["win"]
        n = s.overall.games
        if name == "zero":
            return lift * n / (n + k0)
        f = fits[name]
        p = prior(feats, c, a, f["beta"])
        return p + (lift - p) * n / (n + f["k"])

    names = ["zero", "augment", "category", "category_text_only"]
    sq = {k: 0.0 for k in names}
    noise, cells = 0.0, []
    for key, s in m.stats.items():
        o = old.stats.get(key)
        if not o or s.overall.games >= THIN_NEW_MAX_GAMES or o.overall.games < TEST_OLD_MIN_GAMES:
            continue
        c, a = key
        if c not in old.champions:
            continue
        target = o.overall.win - old.champions[c]["win"]
        preds = {k: est(k, c, a, s) for k in names}
        for k in names:
            sq[k] += (preds[k] - target) ** 2
        bo = old.champions[c]["win"]
        noise += bo * (1 - bo) / o.overall.games
        cells.append((c, s.rarity, target, preds))
    n = len(cells)
    excess = {k: (sq[k] - noise) / n if n else None for k in names}
    # pick agreement on random offers
    rng = random.Random(seed)
    groups: dict[tuple[str, str], list] = {}
    for c, rarity, target, preds in cells:
        groups.setdefault((c, rarity), []).append((target, preds))
    groups = {g: v for g, v in groups.items() if len(v) >= 3}
    agree = {k: 0 for k in names}
    trials = 0
    keys = list(groups)
    for _ in range(20000 if keys else 0):
        offer = rng.sample(groups[rng.choice(keys)], 3)
        truth = max(range(3), key=lambda i: offer[i][0])
        trials += 1
        for k in names:
            agree[k] += max(range(3), key=lambda i: offer[i][1][k]) == truth
    return {"predictor_r": corr, "fits": fits, "test_cells": n, "old_noise_mse": noise / n if n else None,
            "excess_mse": excess, "pick_agreement": {k: agree[k] / trials if trials else None for k in names},
            "offers": trials, "simulated": simulate_thin(feats, old, fits, names, seed=seed)}


def simulate_thin(feats: Features, old: Model, fits: dict, names: list[str], sizes=(100, 300, 1000),
                  seed: int = 7) -> dict:
    """Cells well sampled in both patches, cut down to n games in the new patch (sampling without replacement,
    normal approximation), then predicted against the old patch's independent lift. The cell's own data enter
    only through the cut-down sample: the augment mean leaves this champion out and pool_data leaves this augment
    out. Reports the share of excess error removed versus shrinking toward zero, and pick agreement."""
    m = feats.model
    rng = random.Random(seed)
    base = []
    for key, s in m.stats.items():
        o = old.stats.get(key)
        if s.overall.games >= 3000 and o and o.overall.games >= TEST_OLD_MIN_GAMES and key[0] in old.champions:
            c, a = key
            pri = {k: prior(feats, c, a, fits[k]["beta"]) for k in names if k != "zero"}
            base.append((c, a, s, o.overall.win - old.champions[c]["win"], pri,
                         old.champions[c]["win"] * (1 - old.champions[c]["win"]) / o.overall.games))
    out = {"cells": len(base)}
    for n in sizes:
        sq = {k: 0.0 for k in names}
        noise = 0.0
        groups: dict[tuple[str, str], list] = {}
        for c, a, s, target, pri, nv in base:
            p, N, b = s.overall.win, s.overall.games, m.champions[c]["win"]
            ps = p + rng.gauss(0, math.sqrt(max(p * (1 - p), 1e-6) / n * (1 - n / N)))
            lift = ps - b
            preds = {"zero": lift * n / (n + m.shrink.k_aug)}
            for k, pr in pri.items():
                preds[k] = pr + (lift - pr) * n / (n + fits[k]["k"])
            for k in names:
                sq[k] += (preds[k] - target) ** 2
            noise += nv
            groups.setdefault((c, s.rarity), []).append((target, preds))
        cnt = len(base)
        excess = {k: (sq[k] - noise) / cnt for k in names} if cnt else {}
        groups = {g: v for g, v in groups.items() if len(v) >= 3}
        keys, agree, trials = list(groups), {k: 0 for k in names}, 0
        for _ in range(20000 if keys else 0):
            offer = rng.sample(groups[rng.choice(keys)], 3)
            truth = max(range(3), key=lambda i: offer[i][0])
            trials += 1
            for k in names:
                agree[k] += max(range(3), key=lambda i: offer[i][1][k]) == truth
        out[n] = {"excess_mse": excess,
                  "error_removed_vs_zero": {k: 1 - excess[k] / excess["zero"] for k in names if excess.get("zero")},
                  "pick_agreement": {k: agree[k] / trials for k in names} if trials else {}}
    return out


def mechanics_note(feats: Features, cid: str, aid: str, items: dict[str, float] | None = None) -> str:
    aug = feats.aug.get(aid) or {}
    kit = F.matches(aug, {t: max(feats.kit.get(cid, {}).get(t, 0.0), feats.cls.get(cid, {}).get(t, 0.0)) for t in F.TAGS},
                    {t: max(feats.kit_mean.get(t, 0.0), feats.cls_mean.get(t, 0.0)) for t in F.TAGS})
    build = F.build_profile(feats.static, items) if items else feats.build.get(cid, {})
    its = F.matches(aug, build, feats.build_mean)
    parts = []
    if kit:
        parts.append("champion: " + ", ".join(kit))
    if its:
        parts.append(("your build: " if items else "usual items: ") + ", ".join(its))
    return "; ".join(parts)
