"""`hexplan live --report`: what the live helper has logged (data/live/log.jsonl).

Per game: champion, result, the offers seen, which card was picked and whether it was the recommendation.
The comparison of results when following vs not following is on a handful of games, so it is shown as counts,
not as evidence.
"""

from __future__ import annotations

import json
from pathlib import Path


def games(log_path: Path) -> list[dict]:
    """Group log events into games. hexplan may be restarted mid-game, which logs game_start again: that is the
    same game if no game_end came between, the champion matches and game time moved forward."""
    out: list[dict] = []
    cur = None
    try:
        lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return out
    for line in lines:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if not isinstance(e, dict):
            continue
        kind = e.get("event")
        if kind == "game_start":
            same = (cur is not None and not cur["ended"] and cur["champion_id"] == e.get("champion_id")
                    and (e.get("game_time") or 0) >= cur["last_time"])
            if not same:
                cur = {"start": e.get("time"), "champion_id": e.get("champion_id"), "result": None, "offers": [],
                       "picks": [], "ended": False, "last_time": e.get("game_time") or 0}
                out.append(cur)
            else:
                cur["last_time"] = e.get("game_time") or cur["last_time"]
        elif cur is None:
            continue
        elif kind == "offer":
            cur["offers"].append(e)
            cur["last_time"] = e.get("game_time") or cur["last_time"]
        elif kind == "pick":
            cur["picks"].append(e)
        elif kind == "reopened":          # the offer came back: the last "pick" was only a hidden offer
            last = cur["picks"][-1] if cur["picks"] else {}
            if last and (last.get("round") == e.get("round") is not None
                         or set(last.get("offered") or []) >= set(a for a in e.get("offered") or [] if a)):
                cur["picks"].pop()
        elif kind == "game_end":
            cur["result"], cur["ended"] = e.get("result"), True
            cur["last_time"] = e.get("game_time") or cur["last_time"]
    return out


def report(log_path: Path, data_root: Path | None = None) -> str:
    from ..static import load_static
    from .match import split_ids

    gs = games(log_path)
    if not gs:
        return f"No games logged yet in {log_path}. Run `hexplan live` while you play."
    static = load_static(data_root / "static") if data_root else None
    champ = lambda c: static.champion_name(c) if static and c else (c or "?")
    aug = lambda a: " / ".join((static.augments.get(x) or {}).get("name", x) if static else x
                               for x in split_ids(a or "?"))
    picks = [p for g in gs for p in g["picks"]]
    seen = [p for p in picks if p.get("picked")]
    followed = [p for p in seen if p.get("followed")]
    wins = sum(g["result"] == "Win" for g in gs)
    ended = sum(g["result"] is not None for g in gs)
    lines = [f"{len(gs)} games logged ({ended} finished, {wins} won), {sum(len(g['offers']) for g in gs)} offer "
             f"screens, {len(picks)} picks ({len(seen)} seen)."]
    if seen:
        lines.append(f"Followed the recommendation in {len(followed)} of {len(seen)} seen picks.")
        all_f = [g for g in gs if g["result"] and g["picks"] and all(p.get("followed") for p in g["picks"]
                                                                       if p.get("picked"))]
        not_f = [g for g in gs if g["result"] and any(p.get("picked") and not p.get("followed") for p in g["picks"])]
        if all_f or not_f:
            w = lambda gl: sum(g["result"] == "Win" for g in gl)
            lines.append(f"Games where every seen pick followed it: {w(all_f)} won of {len(all_f)}; games with a "
                         f"different pick: {w(not_f)} won of {len(not_f)} (too few games to mean anything yet).")
    lines.append("")
    for g in gs[-15:]:
        ps = []
        for p in g["picks"]:
            if p.get("picked"):
                ps.append(aug(p["picked"]) + ("" if p.get("followed") else f" (recommended {aug(p.get('recommended'))})"))
            else:
                ps.append("pick not seen")
        lines.append(f"{(g['start'] or '')[:16].replace('T', ' ')}  {champ(g['champion_id']):<12} "
                     f"{g['result'] or 'unfinished':<10} " + ("; ".join(ps) or f"{len(g['offers'])} offers seen"))
    return "\n".join(lines)
