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
from .. import stat_bonus as SB
from . import i18n, icons
from .match import normalize, split_ids
from ..item_groups import held_names, is_held, slots_full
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
    show_numbers = False       # the setting; the live loop keeps it up to date

    def __init__(self, data_root: Path):
        self.data_root = data_root
        self.static = load_static(data_root / "static")
        if self.static is None:
            raise RuntimeError("No static data: run `python -m hexplan static` first.")
        try:
            self.static = ensure_augment_names(data_root / "static", self.static)
        except Exception:       # offline: English names still work
            pass
        self.client_locale = "en_us"   # the client's language, from the feed's champion name or the card titles
        self.forced_locale: str | None = None    # the app's language setting, when not "follow the client"
        self.locale = "en_us"          # what the panels use: forced_locale, else client_locale
        self.am = latest_dir(data_root / "processed" / "arammeta")
        if self.am is None:
            raise RuntimeError("No arammeta data: run `python -m hexplan refresh` (or `fetch arammeta`) first.")
        self.model = Model.load(self.am)
        self.manifest = read_json(self.am / "manifest.json") or {}
        self.patch = self.manifest.get("patch", "?")
        self._ctx: dict[str, tuple] = {}
        self.combos = self._load_combos()
        self.item_ids = icons.items_by_name(self.static)      # English item name -> id, for the item pictures
        self.icon_dir = icons.icon_dir(data_root, self.static.version)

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

    def rarities(self) -> dict[str, str]:
        return {a: x["rarity"] for a, x in self.static.augments.items() if x.get("rarity")}

    def detect_locale(self, reads: list[dict]) -> str:
        """Which language the card titles were in: the locale whose names equal the most reads."""
        votes = {}
        for r in reads:
            aid, text = r.get("augment_id"), normalize(r.get("text", ""))
            if not aid or not text:
                continue
            reads_as = lambda names: any(normalize(names.get(a) or "") == text for a in split_ids(aid))
            if reads_as({a: x.get("name") for a, x in self.static.augments.items()}):
                votes["en_us"] = votes.get("en_us", 0) + 1
            for loc, names in (self.static.augment_names or {}).items():
                if reads_as(names):
                    votes[loc] = votes.get(loc, 0) + 1
        if votes:
            self.client_locale = max(votes, key=votes.get)
        return self._use_locale()

    def locale_from_champions(self, shown: list[tuple[str | None, str]]) -> str:
        """The feed names the champions in the client's language (zh_MY on NA's Simplified Chinese client). shown:
        (champion id, name) of everyone in the game: 74 of 173 champions have one name in Malaysian and Taiwanese
        Chinese (艾希), so the player's own champion is not enough."""
        tables = {"en_us": self.static.champions, **(self.static.champion_names or {})}
        votes = {loc: sum(bool(cid and name) and names.get(cid) == name for cid, name in shown)
                 for loc, names in tables.items()}
        if any(votes.values()):
            self.client_locale = max(votes, key=votes.get)
        return self._use_locale()

    def set_forced_locale(self, loc: str | None) -> str:
        """The app's language setting: a locale, or None to follow the client again."""
        self.forced_locale = loc or None
        return self._use_locale()

    def _use_locale(self) -> str:
        self.locale = self.forced_locale or self.client_locale
        return self.locale

    def display_name(self, aid: str | None) -> str:
        if not aid:
            return "?"
        if len(split_ids(aid)) > 1:       # augments sharing a title: both names, or one if they read the same here
            return " / ".join({normalize(n): n for n in map(self.display_name, split_ids(aid))}.values())
        en = (self.static.augments.get(aid) or {}).get("name", aid)
        local = (self.static.augment_names or {}).get(self.locale, {}).get(aid)
        return local if local and self.locale != "en_us" else en

    def champion_display(self, cid: str | None) -> str:
        if not cid:
            return "?"
        local = (self.static.champion_names or {}).get(self.locale, {}).get(cid)
        return local if local and self.locale != "en_us" else self.static.champion_name(cid)

    @property
    def lang(self) -> str:
        return i18n.lang(self.locale)

    def augment_by_english(self, en: str) -> str:
        aid = next((a for a, x in self.static.augments.items() if x.get("name") == en), None)
        return self.display_name(aid) if aid else en

    def champion_by_english(self, en: str) -> str:
        cid = next((c for c, n in self.static.champions.items() if n == en), None)
        return self.champion_display(cid) if cid else en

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
            feats = next((f for f, _ in self._ctx.values()), None)       # the same for every champion
            self._ctx[cid] = R._context(cid, self.model, self.static, self.am, feats)

    def _held_combos(self, cid: str, aid: str, held: list[str]) -> list[dict]:
        """Curated combos (arammayhem.com, editorial) that this augment completes with ones already held."""
        out = []
        for c in self.combos:
            if c.get("champion_id") == cid and aid in c["augment_ids"] and set(held) & set(c["augment_ids"]):
                out.append({"with": [self.display_name(a) for a in c["augment_ids"] if a != aid],
                            "types": list(c.get("types") or [])})
        return out

    def _combo_text(self, combo: dict) -> str:
        return i18n.t("combo", self.lang, others=" + ".join(combo["with"]), tag=i18n.combo_tag(combo["types"], self.lang))

    def _plan_lines(self, cid: str, aid: str | None, items: list[str] | None, feats, enemies=None) -> list[str]:
        """recommend.plan for this augment, fitted to its mechanics, without the '- ' bullets and the caveat."""
        aug = feats.aug.get(aid) if feats and aid else None
        return [ln[2:] if ln.startswith("- ") else ln
                for ln in R.plan(cid, aid or "", self.static, self.data_root, self.model, owned=items, aug=aug,
                                 enemies=enemies)
                if not ln.startswith("- Not in public data")]

    def _panel_plan(self, lines: list[str], owned: list[str] | None = None, **kw) -> dict:
        """The panel's plan lines in its language, and for each line the items it names (for their pictures: what to
        look for in the shop, so not the ones held). The items are found while the names are still English, so the
        match does not depend on the translation."""
        have = held_names(self.static, owned or [])
        text, pics = [], []
        for plain in i18n.short_plan(lines, numbers=self.show_numbers, **kw):
            ln = i18n.plan_line(plain, self.lang, self.augment_by_english, self.champion_by_english)
            pics.append([i for i in icons.find_items(ln, getattr(self, "item_ids", {}))
                         if not is_held(self.static, i, have) and "slots are full" not in plain])
            text.append(self.localize(ln))
        return {"panel_plan": text, "panel_icons": pics, "icon_dir": str(getattr(self, "icon_dir", ""))}

    def _credit(self, cid: str) -> tuple[str, str]:
        m = re.search(r"https?://\S+?(?=\)|$)", credit(self.static, cid))
        return "Data: AramMeta", (m.group(0) if m else "https://arammeta.com/")

    def after_pick(self, cid: str | None, aid: str, items: list[str] | None = None, enemies=None) -> dict | None:
        """The short panel shown for a few seconds after a pick: the plan for the augment actually taken, which
        may not be the one recommended."""
        if not cid or not aid:
            return None
        self.prepare(cid)
        feats, _ = self._ctx[cid]
        lines = self._plan_lines(cid, aid, items, feats, enemies)
        return {"after_pick": True, "lang": self.lang, "champion": self.champion_display(cid),
                "picked": self.display_name(aid), **self._panel_plan(lines, items, matchup=True, limit=6)}

    def shop(self, cid: str | None, items: list[str] | None = None, held: list[str] | None = None,
             enemies=None, stat_bonus: bool = False) -> dict | None:
        """The panel shown while you can buy (dead, or at the start): the next items for what you hold, the item
        links of the augments you hold (upgrade / quest items not built yet), and the enemy-team lines. stat_bonus:
        Stat Bonus can be bought now; it is suggested when no item is left to buy."""
        if not cid:
            return None
        self.prepare(cid)
        feats, _ = self._ctx[cid]
        held = [h for h in held or [] if h]
        tags: dict[str, float] = {}
        for h in held:
            for t, w in ((feats.aug.get(h) or {}) if feats else {}).items():
                tags[t] = max(tags.get(t, 0.0), w)
        links: list[str] = []
        for h in held:
            for ln in self._plan_lines(cid, h, items, feats):
                plain = not ln.startswith(i18n.OTHER_HEADS)
                # built already or no room for it, or advice for choosing: it is taken now
                plain = plain and not any(x in ln for x in (": you have ", "slots are full", "only take it if"))
                if plain and ln not in links:
                    links.append(ln)
        base = [ln[2:] if ln.startswith("- ") else ln
                for ln in R.plan(cid, "", self.static, self.data_root, self.model, owned=items, aug=tags or None,
                                 enemies=enemies)
                if not ln.startswith("- Not in public data")]
        full = slots_full(self.static, items or [])
        known = bool(R.champion_rows(self.am / "item_groups.csv", cid))          # else it is the data that is missing
        to_buy = links or any(ln.startswith(i18n.ITEM_HEADS + i18n.MATCHUP_HEADS) for ln in base)
        if stat_bonus and (full or known and not to_buy):
            base.insert(0, SB.line(self.static, full))
        lines = links[:2] + base
        text, url = self._credit(cid)
        return {"shop": True, "lang": self.lang, "champion": self.champion_display(cid),
                "plan": [self.localize(ln) for ln in lines],
                **self._panel_plan(lines, items, matchup=True, skills=False, limit=6),
                "credit_text": text, "credit_url": url}

    def recommend(self, cid: str | None, offered: list[str | None], rnd: int | None,
                  items: list[str] | None = None, held: list[str] | None = None,
                  round_estimated: bool = False, enemies=None) -> dict:
        st = self.static
        held = [h for h in held or [] if h]
        cards = []
        for aid in offered:
            a = st.augments.get(aid or "") or {}
            cards.append({"augment_id": aid, "name": self.display_name(aid), "name_en": a.get("name", "?"),
                          "rarity": a.get("rarity", ""), "score": None,
                          "tier": "not read" if aid is None else "unsure" if len(split_ids(aid)) > 1 else "no data",
                          "verdict": "unread" if aid is None else "nodata", "hints": []})
        out = {"champion_id": cid, "champion": self.champion_display(cid), "round": rnd,
               "round_estimated": round_estimated, "patch": self.patch, "cards": cards, "best": None,
               "tie_break": None, "pick": None, "plan": [], "advice": "", "reason": "",
               "items": [st.item_name(i) for i in items or []], "held": [self.display_name(h) for h in held],
               "lang": self.lang, "panel_plan": []}
        if not cid:
            out["reason"] = out["advice"] = i18n.t("no_champion", self.lang)
            return out
        self.prepare(cid)
        feats, _cfg = self._ctx[cid]
        known = [a for a in offered if a]
        res = score_offers(self.model, cid, known, rnd)
        by_id = {r["augment_id"]: r for r in res["results"]}
        for c in cards:
            r = by_id.get(c["augment_id"])
            if r:
                c.update(score=r["score"], verdict=r["verdict"], games=r.get("games"),
                         tier=c["tier"] if r["score"] is None else tier(r["score"]))
            if c["augment_id"] and held:
                c["combos"] = self._held_combos(cid, c["augment_id"], held)
                c["hints"] = [self._combo_text(x) for x in c["combos"]]
            if c["augment_id"]:
                note = i18n.item_note(self._plan_lines(cid, c["augment_id"], items, feats), self.show_numbers)
                if note:
                    c["item_note"] = self.localize(i18n.plan_line(note, self.lang, self.augment_by_english))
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
        out["reason"] = _reason(out, res, self.lang, self._combo_text)
        if out["pick"]:
            lines = self._plan_lines(cid, out["pick"], items, feats, enemies)
            out["plan"] = [self.localize(ln) for ln in lines]
            out.update(self._panel_plan(lines, items))
        out["credit_text"], out["credit_url"] = self._credit(cid)
        return out


def _reason(out: dict, res: dict, lg: str = i18n.EN, combo_text=None) -> str:
    """One line on why the pick, without numbers (the overlay's default), in the panel's language."""
    cards = {c["augment_id"]: c for c in out["cards"] if c["augment_id"]}
    best, tie, pick = out["best"], out["tie_break"], out["pick"]
    if not best:
        return i18n.t("no_data", lg)
    scored = [c for c in out["cards"] if c.get("score") is not None]
    if cards[best].get("tier") == "weak" and len(scored) < len(out["cards"]):       # neither "best" nor "all" is known
        return i18n.t("only_weak" if len(scored) == 1 else "tie_weak" if res.get("ties") else "best_weak", lg)
    if "consider a reroll" in res["advice"]:
        return i18n.t("reroll", lg)
    # only combos the curators did not mark as a trap or a bug count as a reason to pick
    combos = [c for c in cards[pick].get("combos", []) if not {"trap", "bug"} & set(c["types"])]
    if tie and tie != best:
        return i18n.t("tie_fit", lg, best=cards[best]["name"], pick=cards[tie]["name"])
    if res.get("ties"):
        return i18n.t("tie", lg, others=i18n.t("sep", lg).join(cards[a]["name"] for a in res["ties"]))
    if combos and combo_text:
        return i18n.t("best_combo", lg, combo=combo_text(combos[0]))
    return i18n.t("best_round" if out.get("round") else "best", lg)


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
