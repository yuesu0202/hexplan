"""`hexplan recommend`: rank offered augments, then the plan that goes with the pick."""

from __future__ import annotations

import re
from pathlib import Path

from .model import Model, score_offers
from .show import latest_dir
from .sources import read_csv, read_json
from .sources.arammeta import credit
from .static import StaticData

WEAPON_OF_DESTINY = "3081"


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def resolve_augment(static: StaticData, query: str, prefer: set[str]) -> str | None:
    """Id or English name. Arena and Mayhem share some names, so ids with data for this champion win."""
    q = query.strip()
    if q.isdigit():
        return q
    hits = [aid for aid, a in static.augments.items() if _norm(a["name"]) == _norm(q)]
    if not hits:
        hits = [aid for aid, a in static.augments.items() if _norm(a["name"]).startswith(_norm(q))]
    preferred = [h for h in hits if h in prefer]
    pool = preferred or hits
    return sorted(pool, key=int)[0] if pool else None


def upgrade_item(static: StaticData, augment_id: str) -> str | None:
    """'Upgrade Zhonya's' -> Zhonya's Hourglass item id. The only explicit augment -> item link in the names."""
    name = (static.augments.get(augment_id) or {}).get("name", "")
    if not name.lower().startswith("upgrade "):
        return None
    target = _norm(name[len("upgrade "):])
    hits = [(it["total"], iid) for iid, it in static.items.items()
            if _norm(it["name"]).startswith(target) and len(iid) <= 4 and it["total"] >= 2000]
    return max(hits)[1] if hits else None


def quest_items(static: StaticData, augment_id: str) -> list[str]:
    """Quest augments name the items they need: 'Requirement: Possess Rabadon's Deathcap and Zhonya's Hourglass.'"""
    desc = (static.augments.get(augment_id) or {}).get("desc", "")
    m = re.search(r"Requirement:\s*(.*?)(?:Reward:|$)", desc)
    if not m:
        return []
    text = _norm(m.group(1))
    hits = []
    for iid, it in static.items.items():
        n = _norm(it["name"])
        if len(n) >= 5 and n in text and it.get("purchasable") and len(iid) <= 4 and it["total"] >= 2000:
            hits.append((text.index(n), iid))
    return [iid for _, iid in sorted(hits)]


def _next_options(rows: list[dict], owned: set[str], k: int = 2) -> list[dict]:
    """The group's next-item options not yet owned, best lower confidence bound first (well-sampled ones only,
    unless none are)."""
    rows = [o for o in rows if o["option_item"] not in owned]
    solid = [o for o in rows if float(o["option_games"] or 0) >= 1000]
    lcb = lambda o: float(o["option_lcb"]) if o["option_lcb"] not in ("", None) else -1.0   # 0.0 is a value
    return sorted(solid or rows, key=lambda o: -lcb(o))[:k]


def item_lines(groups: dict[str, list[dict]], static: StaticData, owned: list[str] | None = None) -> list[str]:
    """Item advice from arammeta's item groups (a core pair and the best next items after it). With the items
    owned: the group whose core you hold -> the next item you don't have yet; a core you half hold -> finish it."""
    name = static.item_name
    pp = lambda o: f"{name(o['option_item'])} ({float(o['option_lift']) * 100:+.1f})"
    ranked = sorted(groups.values(), key=lambda rs: -float(rs[0]["group_games"] or 0))
    have = set(owned or [])
    if have:
        for rows in ranked:
            core = [i for i in rows[0]["core"].split("+") if i]
            if core and set(core) <= have:
                nxt = _next_options(rows, have)
                if nxt:
                    return [f"Next item ({rows[0]['group_name']}, you have {' + '.join(name(i) for i in core)}): "
                            + " or ".join(pp(o) for o in nxt)]
        for rows in ranked:
            core = [i for i in rows[0]["core"].split("+") if i]
            missing = [i for i in core if i not in have]
            if core and len(missing) < len(core):
                nxt = _next_options(rows, have | set(core))
                return [f"Finish the core ({rows[0]['group_name']}): {' + '.join(name(i) for i in missing)}"
                        + (", then " + " or ".join(pp(o) for o in nxt) if nxt else "")]
    lines = []
    for rows in ranked[:2]:
        g = rows[0]
        core = " + ".join(name(i) for i in g["core"].split("+") if i)
        lines.append(f"Items ({g['group_name']}): {core}, then "
                     + " or ".join(pp(o) for o in _next_options(rows, set())))
    return lines


def plan(cid: str, augment_id: str, static: StaticData, data_root: Path, model: Model,
         owned: list[str] | None = None) -> list[str]:
    lines = []
    am = latest_dir(data_root / "processed" / "arammeta")
    items = [r for r in read_csv(am / "champion_items.csv") if r["champion_id"] == cid] if am else []
    up = upgrade_item(static, augment_id)
    if up:
        row = next((r for r in items if r["kind"] == "item" and r["items"] == up), None)
        if row:
            lines.append(f"- This augment upgrades {static.item_name(up)}: in {float(row['pick']) * 100:.0f}% of "
                         f"this champion's games, lift {float(row['lift']) * 100:+.1f} pp. Build it.")
        else:
            lines.append(f"- This augment upgrades {static.item_name(up)}, which is not among this champion's "
                         f"usual items: only take it if you plan to build it.")
    for iid in quest_items(static, augment_id):
        row = next((r for r in items if r["kind"] == "item" and r["items"] == iid), None)
        seen = f" (in {float(row['pick']) * 100:.0f}% of this champion's games)" if row else \
            " (not among this champion's usual items)"
        lines.append(f"- Quest requirement: build {static.item_name(iid)}{seen}.")
    if augment_id == WEAPON_OF_DESTINY:
        d = model.champions.get(cid, {})
        if d.get("destiny_item"):
            lines.append(f"- Weapon of Destiny: best first pick {static.item_name(d['destiny_item'])} "
                         f"(lift {(d.get('destiny_lift') or 0) * 100:+.1f} pp).")
    groups: dict[str, list[dict]] = {}
    if am:
        for r in read_csv(am / "item_groups.csv"):
            if r["champion_id"] == cid:
                groups.setdefault(r["group"], []).append(r)
    lines += ["- " + ln for ln in item_lines(groups, static, owned)]
    tc = latest_dir(data_root / "processed" / "tencent")
    if tc:
        orders = [r for r in read_csv(tc / "skill_orders.csv") if r["champion_id"] == cid]
        seqs = {r["max_order"]: r["sequence"] for r in read_csv(tc / "skill_sequences.csv")
                if r["champion_id"] == cid and r["rank"] == "1"}
        if orders:
            o = max(orders, key=lambda r: float(r["games"] or 0))
            lines.append(f"- Skills: max {o['max_order']} (most played, {float(o['win']) * 100:.1f}% over "
                         f"{o['games']} games, CN server); usual order {seqs.get(o['max_order'], '?')}")
    lines.append("- Not in public data: how items or skill order change with this specific augment (except the "
                 "explicit item links above).")
    return lines


def resolve_item(static: StaticData, query: str) -> str | None:
    q = query.strip()
    if q.isdigit():
        return q if q in static.items else None
    hits = [iid for iid, it in static.items.items() if _norm(it["name"]) == _norm(q) and it.get("purchasable")]
    hits = hits or [iid for iid, it in static.items.items() if _norm(it["name"]).startswith(_norm(q))
                    and it.get("purchasable")]
    return sorted(hits, key=lambda i: (len(i), int(i)))[0] if hits else None


def _context(cid: str, model: Model, static: StaticData, am: Path):
    """Category features and, if `hexplan analyze` saved one, the tested prior for this champion's cells."""
    from .category import CategoryData, Features, prior
    from .pipeline import CATEGORY_FILE

    cat = CategoryData.load(am)
    if not cat.pools:
        return None, None
    feats = Features(model, static, cat)
    cfg = read_json(am / CATEGORY_FILE) if (am / CATEGORY_FILE).is_file() else None
    if cfg:
        pri = {(c, a): prior(feats, c, a, cfg["beta"]) for (c, a) in model.stats if c == cid}
        model.set_prior(pri, cfg["k"], f"{cfg['name']} prior, tested against patch {cfg['tested_against']}")
    return feats, cfg


def fit_score(feats, static: StaticData, cid: str, aid: str, planned: dict[str, float] | None) -> float:
    """Mechanics fit of the augment with the champion's kit and the build (planned, else the usual items). Used only
    to break near ties."""
    from . import features as F

    aug = feats.aug.get(aid) or {}
    build = F.build_profile(static, planned) if planned else feats.build.get(cid, {})
    return F.fit(aug, feats.kit.get(cid, {}), feats.kit_mean) + F.fit(aug, build, feats.build_mean)


def render(cid: str, offered_q: list[str], rnd: int | None, static: StaticData, data_root: Path,
           items: list[str] | None = None, held: list[str] | None = None) -> str:
    from . import features as F
    from .category import mechanics_note
    from .sources.arammayhem import ATTRIBUTION as AM_ATTRIBUTION, load_combos

    am = latest_dir(data_root / "processed" / "arammeta")
    if not am:
        return "No arammeta data: run `python -m hexplan fetch arammeta` first.\n"
    model = Model.load(am)
    man = read_json(am / "manifest.json")
    have = {aid for (c, aid) in model.stats if c == cid}
    lines = []
    offered, held_ids, item_ids = [], [], {}
    for q in offered_q:
        aid = resolve_augment(static, q, have)
        (offered.append(aid) if aid else lines.append(f"(unknown augment {q!r})"))
    for q in held or []:
        aid = resolve_augment(static, q, have)
        (held_ids.append(aid) if aid else lines.append(f"(unknown held augment {q!r})"))
    for q in items or []:
        iid = resolve_item(static, q)
        if iid:
            item_ids[iid] = 1.0
        else:
            lines.append(f"(unknown item {q!r})")
    feats, cfg = _context(cid, model, static, am)
    planned = (F.planned_build(item_ids, feats.cat.usual_items.get(cid, {})) if feats and item_ids else None)
    combos = [c for c in load_combos(latest_dir(data_root / "processed" / "arammayhem")) if c["champion_id"] == cid]
    res = score_offers(model, cid, offered, rnd)
    name = lambda a: static.augment_name(a)
    short = lambda a: name(a).split(" (")[0]
    head = (f"# {static.champion_name(cid)}" + (f", round {rnd}" if rnd else "")
            + f"  (TW server, patch {man['patch']}; {credit(static, cid)})")
    out = [head, *lines]
    if item_ids:
        out.append("Items: " + ", ".join(static.item_name(i) for i in item_ids))
    if held_ids:
        out.append("Held augments: " + ", ".join(short(a) for a in held_ids))
    out.append("")
    order = sorted(res["results"], key=lambda r: -(r["score"] if r["score"] is not None else -1e9))
    fits = {}
    for r in order:
        aid = r["augment_id"]
        score = f"{r['score']:+.1f} pp" if r["score"] is not None else "no data"
        out.append(f"{r['verdict'].upper():<7} {name(aid)}: {score}")
        out += [f"        {why}" for why in r["reasons"]]
        if feats:
            if r["score"] is None and aid in feats._sum:
                out.append(f"        on other champions it averages {feats.aug_mean(aid, cid) * 100:+.1f} pp")
            note = mechanics_note(feats, cid, aid, planned)
            if note:
                out.append(f"        fits {note}")
            aug = feats.aug.get(aid) or {}
            fits[aid] = fit_score(feats, static, cid, aid, planned)
            if planned and cfg and "items" in cfg["beta"] and aid in feats.aug:
                dx = feats.x(cid, aid, planned)["items"] - feats.x(cid, aid)["items"]
                adj = 100 * cfg["beta"]["items"] * dx
                if abs(adj) >= 0.05:
                    out.append(f"        with your items: {adj:+.1f} pp (assumption: the across-champion link "
                               "between item style and augment value also holds within a game)")
            for h in held_ids:
                both = F.shared(aug, feats.aug.get(h) or {})
                if both:
                    out.append(f"        with {short(h)}: both use {', '.join(both)} (hypothesis from the "
                               "descriptions, not measured)")
        for c in combos:
            if aid in c["augment_ids"] and (len(c["augment_ids"]) == 1 or set(held_ids) & set(c["augment_ids"])):
                others = [short(a) for a in c["augment_ids"] if a != aid]
                tag = "/".join(c["types"]) or "listed"
                out.append(f"        curated combo ({tag}){' with ' + ' + '.join(others) if others else ''}: "
                           "editorial, not measured")
    if res["best"]:
        out.append("")
        advice = res["advice"]
        for aid in [res["best"], *res.get("ties", [])]:
            advice = advice.replace(aid, short(aid))
        out.append(advice[0].upper() + advice[1:])
        if res.get("ties") and fits:
            tied = [res["best"], *res["ties"]]
            pick = max(tied, key=lambda a: fits.get(a, 0.0))
            out.append(f"Tie-break by mechanics fit with the champion and {'your' if item_ids else 'its usual'} "
                       f"items: {short(pick)}")
        out.append("")
        out.append("Plan with " + short(res["best"]) + ":")
        out += plan(cid, res["best"], static, data_root, model, owned=list(item_ids))
    sh = model.shrink
    k_round = "inf (rounds add nothing)" if sh.k_round == float("inf") else f"{sh.k_round:.0f}"
    shrink = (f"K = {model.k_prior:.0f} games toward the {model.prior_source}" if model.k_prior
              else f"K_aug = {sh.k_aug:.0f} games toward 0")
    out += ["", f"Shrinkage: {shrink}; K_round = {k_round} games ({sh.k_round_source})"]
    if combos:
        out.append(AM_ATTRIBUTION)
    return "\n".join(out) + "\n"
