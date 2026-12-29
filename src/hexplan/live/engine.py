"""The recommendation for one offer, from hexplan's model loaded once (`hexplan recommend` reloads everything on
each call, about 2 s; here the model loads at start and each champion's category prior on first use, about 1.5 s,
then an offer takes milliseconds plus the item plan)."""

from __future__ import annotations

import re
from pathlib import Path

from .. import recommend as R
from ..model import Model, score_offers
from ..show import latest_dir
from ..sources import read_json
from ..sources.arammeta import credit
from ..static import ensure_augment_names, is_core_item, load_static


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
        self.locale = "en_us"   # the client's language, set from the card titles it reads
        self.am = latest_dir(data_root / "processed" / "arammeta")
        if self.am is None:
            raise RuntimeError("No arammeta data: run `python -m hexplan refresh` (or `fetch arammeta`) first.")
        self.model = Model.load(self.am)
        self.patch = (read_json(self.am / "manifest.json") or {}).get("patch", "?")
        self._ctx: dict[str, tuple] = {}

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

    def display_name(self, aid: str | None) -> str:
        if not aid:
            return "?"
        en = (self.static.augments.get(aid) or {}).get("name", aid)
        local = (self.static.augment_names or {}).get(self.locale, {}).get(aid)
        return local if local and self.locale != "en_us" else en

    def prepare(self, cid: str) -> None:
        if cid and cid not in self._ctx:
            self._ctx[cid] = R._context(cid, self.model, self.static, self.am)

    def recommend(self, cid: str | None, offered: list[str | None], rnd: int | None,
                  items: list[str] | None = None) -> dict:
        st = self.static
        cards = []
        for aid in offered:
            a = st.augments.get(aid or "") or {}
            cards.append({"augment_id": aid, "name": self.display_name(aid), "name_en": a.get("name", "?"),
                          "rarity": a.get("rarity", ""),
                          "score": None, "verdict": "unread" if aid is None else "nodata"})
        out = {"champion_id": cid, "champion": st.champion_name(cid) if cid else "?", "round": rnd,
               "patch": self.patch, "cards": cards, "best": None, "tie_break": None, "plan": [],
               "advice": "", "items": [st.item_name(i) for i in items or []]}
        if not cid:
            out["advice"] = "Champion unknown: the game's local data feed isn't answering."
            return out
        self.prepare(cid)
        feats, _cfg = self._ctx[cid]
        known = [a for a in offered if a]
        res = score_offers(self.model, cid, known, rnd)
        by_id = {r["augment_id"]: r for r in res["results"]}
        for c in cards:
            r = by_id.get(c["augment_id"])
            if r:
                c.update(score=r["score"], verdict=r["verdict"], games=r.get("games"))
        out["best"] = res["best"]
        name = self.display_name
        advice = res["advice"]
        for a in known:
            advice = advice.replace(a, name(a))
        out["advice"] = advice[0].upper() + advice[1:] if advice else ""
        if res.get("ties") and feats:
            held = {i: 1.0 for i in items or [] if is_core_item(st.items.get(i))}
            from .. import features as F

            planned = F.planned_build(held, feats.cat.usual_items.get(cid, {})) if held else None
            tied = [res["best"], *res["ties"]]
            pick = max(tied, key=lambda a: R.fit_score(feats, st, cid, a, planned))
            out["tie_break"] = pick
        pick = out["tie_break"] or out["best"]
        out["pick"] = pick
        out["reason"] = _reason(out, res)
        if pick:
            lines = R.plan(cid, pick, st, self.data_root, self.model)
            out["plan"] = [ln[2:] if ln.startswith("- ") else ln for ln in lines
                           if not ln.startswith("- Not in public data")]
        text = credit(st, cid)
        m = re.search(r"https?://\S+?(?=\)|$)", text)
        out["credit_text"], out["credit_url"] = "Data: AramMeta", (m.group(0) if m else "https://arammeta.com/")
        return out


def _reason(out: dict, res: dict) -> str:
    """One line on why the pick, for the overlay."""
    cards = {c["augment_id"]: c for c in out["cards"] if c["augment_id"]}
    best, tie = out["best"], out["tie_break"]
    if not best:
        return "No data for these augments on this champion."
    if "consider a reroll" in res["advice"]:
        return "All three are below this champion's average: consider a reroll."
    if tie and tie != best:
        gap = cards[best]["score"] - cards[tie]["score"]
        return (f"{cards[best]['name']} scores {gap:.1f} pp higher, within noise; {cards[tie]['name']} fits this "
                "champion and its items better.")
    if res.get("ties"):
        return "Near tie with " + ", ".join(cards[a]["name"] for a in res["ties"]) + ", and it also fits better."
    return "Highest win-rate gain for this champion" + (" in this round." if out.get("round") else ".")


def format_text(card: dict) -> str:
    """The same content as the overlay, as plain text (console and log)."""
    head = f"{card['champion']}" + (f", round {card['round']}" if card.get("round") else ", round unknown")
    lines = [head + f"  (TW data, patch {card.get('patch', '?')})"]
    for pos, c in zip(("card 1", "card 2", "card 3", "card 4"), card["cards"]):
        score = f"{c['score']:+.1f} pp" if c.get("score") is not None else ("not read" if c["verdict"] == "unread"
                                                                          else "no data")
        lines.append(f"  {pos:<6} {c['verdict'].upper():<7} {c['name']}: {score}")
    if card.get("advice"):
        lines.append(card["advice"])
    if card.get("tie_break"):
        name = next((c["name"] for c in card["cards"] if c["augment_id"] == card["tie_break"]), card["tie_break"])
        lines.append(f"Tie-break by fit with the champion and items: {name}")
    lines += [f"  - {p}" for p in card.get("plan", [])]
    if card.get("credit_url"):
        lines.append(f"{card['credit_text']} ({card['credit_url']})")
    return "\n".join(lines)
