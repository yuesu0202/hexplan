"""The recommendation for one offer, from hexplan's model loaded once (`hexplan recommend` reloads everything on
each call, about 2 s; here the model loads at start and each champion's category prior on first use, about 1.5 s,
then an offer takes milliseconds plus the item plan).

What the overlay shows by default is a ranked choice with tier words, not win-rate numbers: Riot asks developers
not to publish Mayhem win rates, and its policies prefer tools that "highlight decisions ... and give multiple
choices". `--show-numbers` adds the numbers (win-rate points against the champion's average).
"""

from __future__ import annotations

import re
from pathlib import Path

from .. import recommend as R
from ..model import Model, score_offers
from ..show import latest_dir
from ..sources import read_json
from ..sources.arammeta import credit
from ..static import ensure_augment_names, is_core_item, load_static

# Tier words from the shrunk lift (win-rate points against the champion's average).
TIERS = ((2.0, "strong"), (0.5, "good"), (-0.5, "average"), (float("-inf"), "weak"))


def tier(score: float | None) -> str:
    if score is None:
        return "no data"
    return next(word for cut, word in TIERS if score >= cut)


class Recommender:
    def __init__(self, data_root: Path):
        self.data_root = data_root
        self.static = load_static(data_root / "static")
        if self.static is None:
            raise RuntimeError("No static data: run `python -m hexplan static` first.")
        try:
            self.static = ensure_augment_names(data_root / "static", self.static)
        except Exception:       # offline: English names still work
            pass
        self.locale = "en_us"   # the client's language, set from the feed's champion name or the card titles
        self.am = latest_dir(data_root / "processed" / "arammeta")
        if self.am is None:
            raise RuntimeError("No arammeta data: run `python -m hexplan refresh` (or `fetch arammeta`) first.")
        self.model = Model.load(self.am)
        self.manifest = read_json(self.am / "manifest.json") or {}
        self.patch = self.manifest.get("patch", "?")
        self._ctx: dict[str, tuple] = {}
        self.combos = self._load_combos()

    def _load_combos(self) -> list[dict]:
        from ..sources.arammayhem import load_combos

        try:
            return load_combos(latest_dir(self.data_root / "processed" / "arammayhem"))
        except Exception:
            return []

    # --- names ---
    def mayhem_ids(self) -> set[str]:
        return {a for (_, a) in self.model.stats if a in self.static.augments}

    def mayhem_names(self) -> dict[str, list[str]]:
        """Augments seen in Mayhem data, in English and the other client languages: the only names the screen
        reader should match."""
        other = self.static.augment_names or {}
        return {a: [self.static.augments[a]["name"]] + [n[a] for n in other.values() if n.get(a)]
                for a in self.mayhem_ids()}

    def detect_locale(self, reads: list[dict]) -> str:
        """Which language the card titles were in: the locale whose names equal the most reads."""
        from .match import normalize

        votes = {}
        for r in reads:
            aid, text = r.get("augment_id"), normalize(r.get("text", ""))
            if not aid or not text:
                continue
            if normalize(self.static.augments.get(aid, {}).get("name", "")) == text:
                votes["en_us"] = votes.get("en_us", 0) + 1
            for loc, names in (self.static.augment_names or {}).items():
                if normalize(names.get(aid, "")) == text:
                    votes[loc] = votes.get(loc, 0) + 1
        if votes:
            self.locale = max(votes, key=votes.get)
        return self.locale

    def locale_from_champion(self, cid: str | None, shown_name: str) -> str:
        """The feed names the champion in the client's language (zh_MY on NA's Simplified Chinese client)."""
        if not cid or not shown_name:
            return self.locale
        if self.static.champions.get(cid) == shown_name:
            self.locale = "en_us"
        for loc, names in (self.static.champion_names or {}).items():
            if names.get(cid) == shown_name:
                self.locale = loc
                break
        return self.locale

    def display_name(self, aid: str | None) -> str:
        if not aid:
            return "?"
        en = (self.static.augments.get(aid) or {}).get("name", aid)
        local = (self.static.augment_names or {}).get(self.locale, {}).get(aid)
        return local if local and self.locale != "en_us" else en

    def champion_display(self, cid: str | None) -> str:
        if not cid:
            return "?"
        local = (self.static.champion_names or {}).get(self.locale, {}).get(cid)
        return local if local and self.locale != "en_us" else self.static.champion_name(cid)

    def localize(self, text: str) -> str:
        """Item names in the client's language, so the plan matches the shop."""
        names = (self.static.item_names or {}).get(self.locale) if self.locale != "en_us" else None
        if not names:
            return text
        pairs = sorted(((it["name"], names.get(iid)) for iid, it in self.static.items.items()
                        if names.get(iid) and it.get("name") and it["name"] in text), key=lambda p: -len(p[0]))
        for en, local in pairs:
            text = text.replace(en, local)
        return text

    # --- recommendation ---
    def prepare(self, cid: str) -> None:
        if cid and cid not in self._ctx:
            self._ctx[cid] = R._context(cid, self.model, self.static, self.am)

    def _held_hints(self, cid: str, aid: str, held: list[str], feats) -> list[str]:
        """Curated combos (arammayhem.com, editorial) that this augment completes with ones already held."""
        out = []
        for c in self.combos:
            if c.get("champion_id") == cid and aid in c["augment_ids"] and set(held) & set(c["augment_ids"]):
                others = [self.display_name(a) for a in c["augment_ids"] if a != aid]
                tag = "/".join(c.get("types") or []) or "listed"
                out.append(f"combo with {' + '.join(others)} ({tag}, curated)")
        return out

    def recommend(self, cid: str | None, offered: list[str | None], rnd: int | None,
                  items: list[str] | None = None, held: list[str] | None = None,
                  round_estimated: bool = False) -> dict:
        st = self.static
        held = [h for h in held or [] if h]
        cards = []
        for aid in offered:
            a = st.augments.get(aid or "") or {}
            cards.append({"augment_id": aid, "name": self.display_name(aid), "name_en": a.get("name", "?"),
                          "rarity": a.get("rarity", ""), "score": None, "tier": "not read" if aid is None
                          else "no data", "verdict": "unread" if aid is None else "nodata", "hints": []})
        out = {"champion_id": cid, "champion": self.champion_display(cid), "round": rnd,
               "round_estimated": round_estimated, "patch": self.patch, "cards": cards, "best": None,
               "tie_break": None, "pick": None, "plan": [], "advice": "", "reason": "",
               "items": [st.item_name(i) for i in items or []], "held": [self.display_name(h) for h in held]}
        if not cid:
            out["reason"] = out["advice"] = "Champion unknown: the game's local data feed isn't answering."
            return out
        self.prepare(cid)
        feats, _cfg = self._ctx[cid]
        known = [a for a in offered if a]
        res = score_offers(self.model, cid, known, rnd)
        by_id = {r["augment_id"]: r for r in res["results"]}
        for c in cards:
            r = by_id.get(c["augment_id"])
            if r:
                c.update(score=r["score"], verdict=r["verdict"], games=r.get("games"), tier=tier(r["score"]))
            if c["augment_id"] and held:
                c["hints"] = self._held_hints(cid, c["augment_id"], held, feats)
        out["best"] = res["best"]
        advice = res["advice"]
        for a in known:
            advice = advice.replace(a, self.display_name(a))
        out["advice"] = advice[0].upper() + advice[1:] if advice else ""
        if res.get("ties") and feats:
            from .. import features as F

            built = {i: 1.0 for i in items or [] if is_core_item(st.items.get(i))}
            planned = F.planned_build(built, feats.cat.usual_items.get(cid, {})) if built else None
            tied = [res["best"], *res["ties"]]
            out["tie_break"] = max(tied, key=lambda a: R.fit_score(feats, st, cid, a, planned))
        out["pick"] = out["tie_break"] or out["best"]
        out["reason"] = _reason(out, res)
        if out["pick"]:
            lines = R.plan(cid, out["pick"], st, self.data_root, self.model, owned=items)
            out["plan"] = [self.localize(ln[2:] if ln.startswith("- ") else ln) for ln in lines
                           if not ln.startswith("- Not in public data")]
        text = credit(st, cid)
        m = re.search(r"https?://\S+?(?=\)|$)", text)
        out["credit_text"], out["credit_url"] = "Data: AramMeta", (m.group(0) if m else "https://arammeta.com/")
        return out


def _reason(out: dict, res: dict) -> str:
    """One line on why the pick, without numbers (the overlay's default)."""
    cards = {c["augment_id"]: c for c in out["cards"] if c["augment_id"]}
    best, tie, pick = out["best"], out["tie_break"], out["pick"]
    if not best:
        return "No data for these augments on this champion."
    if "consider a reroll" in res["advice"]:
        return "All of them are below this champion's average: consider a reroll."
    combo = [h for h in cards[pick].get("hints", []) if h.startswith("combo")]
    if tie and tie != best:
        return (f"Near tie with {cards[best]['name']}; {cards[tie]['name']} fits this champion and its items "
                "better.")
    if res.get("ties"):
        return "Near tie with " + ", ".join(cards[a]["name"] for a in res["ties"]) + "; this one fits better."
    if combo:
        return "Best for this champion, and a " + combo[0] + "."
    return "Best for this champion" + (" in this round." if out.get("round") else ".")


def format_text(card: dict) -> str:
    """Everything, with numbers, as plain text (console and log)."""
    rnd = (f", round {card['round']}" + (" (estimated from level)" if card.get("round_estimated") else "")
           if card.get("round") else ", round unknown")
    lines = [f"{card['champion']}{rnd}  (TW data, patch {card.get('patch', '?')})"]
    if card.get("held"):
        lines.append("Held: " + ", ".join(card["held"]))
    for pos, c in zip(("card 1", "card 2", "card 3", "card 4"), card["cards"]):
        score = f"{c['score']:+.1f} pp" if c.get("score") is not None else c["tier"]
        mark = " <- pick" if c["augment_id"] and c["augment_id"] == card.get("pick") else ""
        lines.append(f"  {pos:<6} {c['tier']:<8} {c['name']}: {score}{mark}")
        lines += [f"           {h}" for h in c.get("hints", [])]
    if card.get("reason"):
        lines.append(card["reason"])
    lines += [f"  - {p}" for p in card.get("plan", [])]
    if card.get("credit_url"):
        lines.append(f"{card['credit_text']} ({card['credit_url']})")
    return "\n".join(lines)
