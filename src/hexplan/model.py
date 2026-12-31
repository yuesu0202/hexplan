"""Augment scoring from aggregate statistics (arammeta champion x augment x pick-round counts).

Notation, for champion c, augment a, pick round r:
  b_c      champion win rate (raw)
  p_ca     win rate of players on c who took a (any round), n_ca games
  b_cr     win rate of players on c who reached round r: the game-weighted mean of p_car over every augment taken in
           round r (each such player took exactly one augment in round r)
  p_car    win rate of players on c who took a in round r, n_car games

Overall lift   L_ca  = p_ca - b_c, shrunk: L_ca * n_ca / (n_ca + K_aug)
Round lift     L_car = shrunk L_ca + (D_car * n_car / (n_car + K_round)),  D_car = (p_car - b_cr) - L_ca

K = sigma^2 / tau^2, with tau^2 the between-cell variance left after removing sampling noise (method of moments),
so both shrink strengths come from the data. If rounds show no variation beyond noise, K_round is infinite and the
round score equals the overall score. Comparing offers within one round compares players in the same game state,
which removes most of the "late augments only exist in long games" bias.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path

from .sources import read_csv, read_json

ROUNDS = (1, 2, 3, 4)
ARAMMETA_PAIR_K = 20      # arammeta's own shrink of p_ca toward b_c (scripts/tierlist_engine.py, pair_k)
MIN_CELL_GAMES = 100      # cells used to estimate tau^2
REROLL_BELOW_PP = -0.5
REROLL_GAP_PP = 2.0
TIE_PP = 0.5              # about one standard error of a lift on ~10k games
LOW_SAMPLE = 250
SIGMA2 = 0.25             # Bernoulli variance near a 50% win rate


def _f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


@dataclass
class Cell:
    games: float
    win: float            # raw win rate


@dataclass
class AugmentStats:
    champion_id: str
    augment_id: str
    rarity: str
    overall: Cell
    rounds: dict[int, Cell] = field(default_factory=dict)


@dataclass
class Shrinkage:
    tau2_aug: float
    tau2_round: float
    k_aug: float
    k_round: float        # math.inf when rounds add nothing beyond noise
    cells_aug: int
    cells_round: int
    k_round_source: str = "within-patch method of moments"


class Model:
    def __init__(self, champions: dict[str, dict], stats: dict[tuple[str, str], AugmentStats]):
        self.champions = champions                      # champion_id -> {"win": b_c, "games": n_c, ...}
        self.stats = stats
        self.round_base = self._round_bases()
        self.round_offset = self._round_offsets()
        self.shrink = estimate_shrinkage(self)
        self.prior: dict[tuple[str, str], float] = {}   # set_prior: shrink toward these instead of 0
        self.k_prior: float | None = None
        self.prior_source = ""

    CALIBRATION = "calibration.json"

    @classmethod
    def load(cls, arammeta_dir: Path, calibrated: bool = True) -> "Model":
        """With calibrated=True, K_round comes from calibration.json (written by `hexplan analyze` from the
        cross-patch replication) when present; the within-patch estimate overstates stable round effects."""
        model = cls._load(arammeta_dir)
        if calibrated:
            data = cls.calibration(arammeta_dir)
            if data.get("k_round"):
                model.shrink.k_round = float(data["k_round"])
                model.shrink.k_round_source = f"calibrated on replication vs patch {data.get('old_patch', '?')}"
        return model

    @classmethod
    def calibration(cls, arammeta_dir: Path) -> dict:
        """What `hexplan analyze` wrote; empty if there is none or the file is broken."""
        try:
            return dict(read_json(arammeta_dir / cls.CALIBRATION))
        except (OSError, ValueError, TypeError):
            return {}

    @classmethod
    def _load(cls, arammeta_dir: Path) -> "Model":
        champs = {}
        for r in read_csv(arammeta_dir / "champions.csv"):
            b = _f(r["raw_wr"]) or _f(r["wr"])
            if b is not None:
                champs[r["champion_id"]] = {"win": b, "games": _f(r["games"]) or 0, "name": r["name"],
                                            "destiny_item": r.get("destiny_item") or None,
                                            "destiny_lift": _f(r.get("destiny_lift"))}
        stats = {}
        for r in read_csv(arammeta_dir / "champion_augments.csv"):
            cid, n, wr = r["champion_id"], _f(r["games"]), _f(r["wr"])
            if cid not in champs or not n or wr is None:
                continue
            b = champs[cid]["win"]
            raw = (wr * (n + ARAMMETA_PAIR_K) - b * ARAMMETA_PAIR_K) / n   # undo arammeta's light shrink
            s = AugmentStats(cid, r["augment_id"], r["rarity"], Cell(n, min(1.0, max(0.0, raw))))
            for k in ROUNDS:
                g, w = _f(r.get(f"r{k}_games")), _f(r.get(f"r{k}_raw_wr"))
                if g and w is not None:
                    s.rounds[k] = Cell(g, w)
            stats[(cid, r["augment_id"])] = s
        return cls(champs, stats)

    def _round_bases(self) -> dict[tuple[str, int], float]:
        num: dict[tuple[str, int], float] = {}
        den: dict[tuple[str, int], float] = {}
        for s in self.stats.values():
            for k, c in s.rounds.items():
                num[(s.champion_id, k)] = num.get((s.champion_id, k), 0.0) + c.games * c.win
                den[(s.champion_id, k)] = den.get((s.champion_id, k), 0.0) + c.games
        return {key: num[key] / den[key] for key in num if den[key]}

    def _raw_dev(self, s: AugmentStats, rnd: int) -> float | None:
        c, b_cr = s.rounds.get(rnd), self.round_base.get((s.champion_id, rnd))
        if not c or b_cr is None:
            return None
        return (c.win - b_cr) - (s.overall.win - self.champions[s.champion_id]["win"])

    def _round_offsets(self) -> dict[tuple[str, int], float]:
        """Game-weighted mean raw deviation per (champion, round). Not zero, because b_c is the champion's rate
        while the average augment holder (weighted toward long games, which hold more augments) differs from it.
        That offset is shared by every augment, so it is removed rather than counted as a round effect."""
        num: dict[tuple[str, int], float] = {}
        den: dict[tuple[str, int], float] = {}
        for s in self.stats.values():
            for k, c in s.rounds.items():
                d = self._raw_dev(s, k)
                if d is not None:
                    key = (s.champion_id, k)
                    num[key] = num.get(key, 0.0) + c.games * d
                    den[key] = den.get(key, 0.0) + c.games
        return {key: num[key] / den[key] for key in num if den[key]}

    def round_dev(self, s: AugmentStats, rnd: int) -> float | None:
        """D_car: how much better (in win rate) this augment does in round r than its overall lift suggests,
        relative to the other augments taken in that round."""
        d = self._raw_dev(s, rnd)
        return None if d is None else d - self.round_offset.get((s.champion_id, rnd), 0.0)

    def set_prior(self, prior: dict[tuple[str, str], float], k: float, source: str) -> None:
        """Shrink these cells toward prior (win-rate units, e.g. the augment's mean lift on other champions plus
        category fit, see category.py) with strength k, instead of toward 0 with K_aug."""
        self.prior.update(prior)
        self.k_prior = k
        self.prior_source = source

    # --- scores, in percentage points ---
    def overall_lift(self, s: AugmentStats) -> float:
        raw = s.overall.win - self.champions[s.champion_id]["win"]
        n = s.overall.games
        p = self.prior.get((s.champion_id, s.augment_id))
        if p is not None and self.k_prior and not math.isinf(self.k_prior):
            return 100 * (p + (raw - p) * n / (n + self.k_prior))
        return 100 * raw * n / (n + self.shrink.k_aug)

    def round_lift(self, s: AugmentStats, rnd: int) -> tuple[float, float]:
        """(score, weight given to the round-specific deviation)."""
        base = self.overall_lift(s)
        c, dev = s.rounds.get(rnd), self.round_dev(s, rnd)
        if not c or dev is None or math.isinf(self.shrink.k_round):
            return base, 0.0
        w = c.games / (c.games + self.shrink.k_round)
        return base + 100 * w * dev, w


def estimate_shrinkage(model: Model) -> Shrinkage:
    """Method of moments: tau^2 = mean(observed^2 - sampling variance) over well-sampled cells."""
    aug_terms, round_terms = [], []
    for s in model.stats.values():
        b = model.champions[s.champion_id]["win"]
        n = s.overall.games
        if n >= MIN_CELL_GAMES:
            lift = s.overall.win - b
            aug_terms.append(lift * lift - b * (1 - b) / n)
        for k, c in s.rounds.items():
            dev = model.round_dev(s, k)
            if c.games < MIN_CELL_GAMES or dev is None or c.games >= n:
                continue
            round_terms.append(dev * dev - b * (1 - b) * (1 / c.games - 1 / n))
    tau2_aug = sum(aug_terms) / len(aug_terms) if aug_terms else 0.0
    tau2_round = sum(round_terms) / len(round_terms) if round_terms else 0.0
    return Shrinkage(
        tau2_aug=tau2_aug, tau2_round=tau2_round,
        k_aug=SIGMA2 / tau2_aug if tau2_aug > 0 else math.inf,
        k_round=SIGMA2 / tau2_round if tau2_round > 0 else math.inf,
        cells_aug=len(aug_terms), cells_round=len(round_terms))


def score_offers(model: Model, champion_id: str, offered: list[str], rnd: int | None = None) -> dict:
    """Rank the offered augments for this champion (and round, if given). Each result has score (pp), verdict
    ('best' / 'ok' / 'reroll' / 'nodata'), games and reasons."""
    results = []
    for aid in offered:
        s = model.stats.get((champion_id, aid))
        r = {"augment_id": aid, "score": None, "verdict": "nodata", "reasons": []}
        if not s:
            r["reasons"].append("never taken on this champion in the sample (it may not be offered to this champion)")
            results.append(r)
            continue
        overall = model.overall_lift(s)
        r.update(rarity=s.rarity, games=int(s.overall.games), overall=round(overall, 2))
        if rnd is not None:
            score, w = model.round_lift(s, rnd)
            c = s.rounds.get(rnd)
            r.update(score=round(score, 2), round_games=int(c.games) if c else 0, round_weight=round(w, 3))
            if c:
                r["reasons"].append(f"round {rnd}: {c.win * 100:.1f}% over {int(c.games)} games "
                                    f"(champion in round {rnd}: {model.round_base[(champion_id, rnd)] * 100:.1f}%); "
                                    f"round evidence weight {w:.0%}")
                if c.games < LOW_SAMPLE:
                    r["reasons"].append(f"round {rnd} has only {int(c.games)} games, so the score is mostly the "
                                        "overall lift")
            else:
                r["reasons"].append(f"never taken in round {rnd}; using the overall lift")
        else:
            r["score"] = round(overall, 2)
        p = model.prior.get((champion_id, aid))
        toward = f" toward {p * 100:+.1f} (prior)" if p is not None and model.k_prior else ""
        r["reasons"].append(f"overall: {s.overall.win * 100:.1f}% over {int(s.overall.games)} games, "
                            f"lift {overall:+.1f} pp after shrinkage{toward}")
        if s.overall.games < LOW_SAMPLE:
            r["low_sample"] = True
            r["reasons"].append(f"only {int(s.overall.games)} games in total: treat as a guess")
        results.append(r)

    scored = [r for r in results if r["score"] is not None]
    best = max(scored, key=lambda r: r["score"]) if scored else None
    for r in scored:
        if r is best:
            r["verdict"] = "best"
        elif r["score"] < REROLL_BELOW_PP or r["score"] <= best["score"] - REROLL_GAP_PP:
            r["verdict"] = "reroll"
        else:
            r["verdict"] = "ok"
    if best is None:
        advice = "no data for these augments on this champion"
    elif all(r["score"] < REROLL_BELOW_PP for r in scored) and len(scored) == len(offered):
        advice = "all below the champion's average: consider a reroll"
    else:
        advice = f"take {best['augment_id']}"
        close = [r for r in scored if r is not best and best["score"] - r["score"] < TIE_PP]
        if close:
            advice += " (near tie with " + ", ".join(r["augment_id"] for r in close) + \
                      f": within {TIE_PP} pp, pick by playstyle)"
    return {"champion_id": champion_id, "round": rnd, "results": results, "advice": advice,
            "best": best["augment_id"] if best else None, "ties": [r["augment_id"] for r in scored
                                                                   if best and r is not best
                                                                   and best["score"] - r["score"] < TIE_PP]}
