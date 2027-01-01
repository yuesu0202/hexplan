"""Print what the loaded sources say about one champion: augments by round, item groups, skill order."""

from __future__ import annotations

import re
from pathlib import Path

from .sources import read_csv, read_json
from .sources.arammeta import credit
from .static import StaticData


def _version_key(name: str):
    if name == "unknown":              # a download without a date or patch: never better than a real one
        return (-1, ())
    parts = name.split(".")
    return (0, tuple(int(p) for p in parts)) if all(p.isdigit() for p in parts) else (1, (name,))


def latest_dir(root: Path) -> Path | None:
    """Newest patch ('16.24' > '16.3') or date folder that has a readable manifest."""
    def readable(p: Path) -> bool:
        try:
            return isinstance(read_json(p / "manifest.json"), dict)
        except (OSError, ValueError):
            return False

    dirs = sorted(root.glob("*"), key=lambda p: _version_key(p.name), reverse=True) if root.is_dir() else []
    return next((p for p in dirs if readable(p)), None)


def find_champion(static: StaticData, query: str) -> str | None:
    """Id or name: English (also Data Dragon's short one: Nunu, MonkeyKing), or as in a Chinese client."""
    key = lambda s: re.sub(r"[\W_]", "", (s or "").lower())
    q = key(query)
    if not q or q in static.champions:
        return q or None
    short = {cid: info.get("ddragon_id") for cid, info in (static.champion_info or {}).items()}
    for table in (static.champions, short, *(static.champion_names or {}).values()):
        for cid, name in table.items():
            if key(name) == q:
                return cid
    return None


def _f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def _or(x, default):
    """x unless it is missing (None); 0.0 is a value."""
    return default if x is None else x


def render(cid: str, static: StaticData, data_root: Path, top: int = 5, min_games: int = 1000) -> str:
    """No win rates or lifts: the augments have the same tier words as in `recommend` and the panels."""
    from .model import ROUNDS, Model, tier
    from .recommend import _context

    rated = lambda lift: tier(None if _f(lift) is None else _f(lift) * 100)
    name = static.champion_name(cid)
    lines = [f"# {name}"]
    am = latest_dir(data_root / "processed" / "arammeta")
    if am:
        man = read_json(am / "manifest.json")
        champ = next((r for r in read_csv(am / "champions.csv") if r["champion_id"] == cid), None)
        lines += ["", f"## Augments and items: TW server, patch {man['patch']}, {man.get('games') or '?'} games "
                      f"({credit(static, cid)})"]
        if champ:
            lines.append(f"Champion: {champ['games']} player-games")
        model = Model.load(am)
        _context(cid, model, static, am)
        augs = [r for r in read_csv(am / "champion_augments.csv") if (r["champion_id"], r["augment_id"]) in model.stats
                and r["champion_id"] == cid and (_f(r["games"]) or 0) >= min_games]
        for rarity in ("prismatic", "gold", "silver"):
            rows = sorted((r for r in augs if r["rarity"] == rarity), key=lambda r: -_or(_f(r["lcb"]), -1))[:top]
            if not rows:
                continue
            lines.append(f"\n{rarity.title()} (surest first: more games count too; >= {min_games} games; strong / "
                         "good / average / weak against the champion's average; R1-R4 = when taken in that round)")
            for r in rows:
                s = model.stats[(cid, r["augment_id"])]
                words = [tier(model.round_lift(s, k)[0]) if k in s.rounds else "-" for k in ROUNDS]
                rounds = "  ".join(f"R{k} {word:<7}" for k, word in zip(ROUNDS, words))
                lines.append(f"- {static.augment_name(r['augment_id']).split(' (')[0]:<28} "
                             f"{tier(model.overall_lift(s)):<7}  {r['games']:>6} games  | {rounds}".rstrip())
        groups: dict[str, list[dict]] = {}
        for r in read_csv(am / "item_groups.csv"):
            if r["champion_id"] == cid:
                groups.setdefault(r["group"], []).append(r)
        if groups:
            lines.append("\nItem groups (core pair, most played first; then what to add, best first)")
        for rows in groups.values():
            g = rows[0]
            core = " + ".join(static.item_name(i) for i in g["core"].split("+") if i)
            lines.append(f"- {g['group_name']}: {core}  ({rated(g['group_lift'])}, {g['group_games']} games)")
            for o in sorted(rows, key=lambda o: -_or(_f(o["option_lcb"]), -1))[:3]:
                lines.append(f"    + {static.item_name(o['option_item']):<26} {o['option_games']} games")
    else:
        lines.append("\n(no arammeta data: run `python -m hexplan fetch arammeta`)")

    tc = latest_dir(data_root / "processed" / "tencent")
    if tc:
        man = read_json(tc / "manifest.json")
        orders = [r for r in read_csv(tc / "skill_orders.csv") if r["champion_id"] == cid]
        seqs = [r for r in read_csv(tc / "skill_sequences.csv") if r["champion_id"] == cid and r["rank"] == "1"]
        lines += ["", f"## Skill order: CN server (Tencent), stats date {man['stat_date']}"]
        for o in orders[:3]:
            seq = next((s["sequence"] for s in seqs if s["max_order"] == o["max_order"]), "")
            lines.append(f"- max {o['max_order']}: {o['games']} games   most common: {seq}")
        core = [r for r in read_csv(tc / "core_builds.csv") if r["champion_id"] == cid][:2]
        for c in core:
            lines.append(f"- core build: {' > '.join(static.item_name(i) for i in c['items'].split('+'))}")
    else:
        lines.append("\n(no Tencent data: run `python -m hexplan fetch tencent`)")
    return "\n".join(lines) + "\n"
