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


def _pct(x) -> str:
    v = _f(x)
    return f"{v * 100:.1f}%" if v is not None else "-"


def _pp(x) -> str:
    v = _f(x)
    return f"{v * 100:+.1f}" if v is not None else "-"


def render(cid: str, static: StaticData, data_root: Path, top: int = 5, min_games: int = 1000) -> str:
    name = static.champion_name(cid)
    lines = [f"# {name}"]
    am = latest_dir(data_root / "processed" / "arammeta")
    if am:
        man = read_json(am / "manifest.json")
        champ = next((r for r in read_csv(am / "champions.csv") if r["champion_id"] == cid), None)
        lines += ["", f"## Augments and items: TW server, patch {man['patch']}, {man.get('games') or '?'} games "
                      f"({credit(static, cid)})"]
        if champ:
            lines.append(f"Champion: {_pct(champ['wr'])} win rate over {champ['games']} player-games")
        augs = [r for r in read_csv(am / "champion_augments.csv")
                if r["champion_id"] == cid and (_f(r["games"]) or 0) >= min_games]
        for rarity in ("prismatic", "gold", "silver"):
            rows = sorted((r for r in augs if r["rarity"] == rarity), key=lambda r: -_or(_f(r["lcb"]), -1))[:top]
            if not rows:
                continue
            lines.append(f"\n{rarity.title()} (best by lower confidence bound, >= {min_games} games; "
                         f"lift = vs. champion average, pp; R1-R4 = win rate when taken in round 1-4)")
            for r in rows:
                rounds = "  ".join(f"R{k} {_pct(r[f'r{k}_wr'])}" if r.get(f"r{k}_games") else f"R{k} -"
                                   for k in range(1, 5))
                lines.append(f"- {static.augment_name(r['augment_id']).split(' (')[0]:<28} {_pct(r['wr'])} "
                             f"lift {_pp(r['lift'])}  {r['games']} games  | {rounds}")
        groups: dict[str, list[dict]] = {}
        for r in read_csv(am / "item_groups.csv"):
            if r["champion_id"] == cid:
                groups.setdefault(r["group"], []).append(r)
        if groups:
            lines.append("\nItem groups (core pair, then what to add; lift vs. champion average)")
        for rows in groups.values():
            g = rows[0]
            core = " + ".join(static.item_name(i) for i in g["core"].split("+") if i)
            lines.append(f"- {g['group_name']}: {core}  ({_pct(g['group_wr'])}, {g['group_games']} games)")
            for o in sorted(rows, key=lambda o: -_or(_f(o["option_lcb"]), -1))[:3]:
                lines.append(f"    + {static.item_name(o['option_item']):<26} {_pct(o['option_wr'])} "
                             f"lift {_pp(o['option_lift'])}  {o['option_games']} games")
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
            lines.append(f"- max {o['max_order']}: {_pct(o['win'])} over {o['games']} games   most common: {seq}")
        core = [r for r in read_csv(tc / "core_builds.csv") if r["champion_id"] == cid][:2]
        for c in core:
            lines.append(f"- core build: {' > '.join(static.item_name(i) for i in c['items'].split('+'))} "
                         f"({_pct(c['win'])}, {_pct(c['pick'])} of games)")
    else:
        lines.append("\n(no Tencent data: run `python -m hexplan fetch tencent`)")
    return "\n".join(lines) + "\n"
