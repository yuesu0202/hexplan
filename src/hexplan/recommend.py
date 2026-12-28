"""`hexplan recommend`: rank offered augments, then the plan that goes with the pick."""

from __future__ import annotations

import re
from pathlib import Path

from .model import Model, score_offers
from .show import latest_dir
from .sources import read_csv, read_json
from .sources.arammeta import ATTRIBUTION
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


def plan(cid: str, augment_id: str, static: StaticData, data_root: Path, model: Model) -> list[str]:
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
    for rows in sorted(groups.values(), key=lambda rs: -float(rs[0]["group_games"] or 0))[:2]:
        g = rows[0]
        core = " + ".join(static.item_name(i) for i in g["core"].split("+") if i)
        nxt = [o for o in rows if float(o["option_games"] or 0) >= 1000]
        nxt = sorted(nxt or rows, key=lambda o: -float(o["option_lcb"] or -1))[:2]
        lines.append(f"- Items ({g['group_name']}): {core}, then "
                     + " or ".join(f"{static.item_name(o['option_item'])} ({float(o['option_lift']) * 100:+.1f})"
                                   for o in nxt))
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
                 "two links above).")
    return lines


def render(cid: str, offered_q: list[str], rnd: int | None, static: StaticData, data_root: Path) -> str:
    am = latest_dir(data_root / "processed" / "arammeta")
    if not am:
        return "No arammeta data: run `python -m hexplan fetch arammeta` first.\n"
    model = Model.load(am)
    man = read_json(am / "manifest.json")
    have = {aid for (c, aid) in model.stats if c == cid}
    offered, lines = [], []
    for q in offered_q:
        aid = resolve_augment(static, q, have)
        if aid is None:
            lines.append(f"(unknown augment {q!r})")
        else:
            offered.append(aid)
    res = score_offers(model, cid, offered, rnd)
    name = lambda a: static.augment_name(a)
    head = f"# {static.champion_name(cid)}" + (f", round {rnd}" if rnd else "") + \
           f"  (TW server, patch {man['patch']}; {ATTRIBUTION})"
    out = [head, *lines, ""]
    order = sorted(res["results"], key=lambda r: -(r["score"] if r["score"] is not None else -1e9))
    for r in order:
        score = f"{r['score']:+.1f} pp" if r["score"] is not None else "no data"
        out.append(f"{r['verdict'].upper():<7} {name(r['augment_id'])}: {score}")
        out += [f"        {why}" for why in r["reasons"]]
    if res["best"]:
        out.append("")
        advice = res["advice"]
        for aid in [res["best"], *res.get("ties", [])]:
            advice = advice.replace(aid, name(aid).split(" (")[0])
        out.append(advice[0].upper() + advice[1:])
        out.append("")
        out.append("Plan with " + name(res["best"]).split(" (")[0] + ":")
        out += plan(cid, res["best"], static, data_root, model)
    sh = model.shrink
    k_round = "inf (rounds add nothing)" if sh.k_round == float("inf") else f"{sh.k_round:.0f}"
    out += ["", f"Shrinkage from data: K_aug = {sh.k_aug:.0f} games, K_round = {k_round} games "
                f"({sh.k_round_source})"]
    return "\n".join(out) + "\n"
