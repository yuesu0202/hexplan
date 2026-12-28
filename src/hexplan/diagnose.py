"""Does the Riot API serve ARAM: Mayhem games?

Takes your recent games from the local client (ground truth: what you actually played) and asks match-v5 for each
one. If your Mayhem games are missing from the by-puuid list and refused by the match endpoint while your other
games come back, the API does not serve Mayhem.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from .riot import RiotAPIError

AUGMENT_HINT = "ugment"


def _when(ms) -> str:
    try:
        return datetime.fromtimestamp(int(ms) / 1000, timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    except (TypeError, ValueError, OSError):
        return "?"


def _augment_keys(game: dict) -> list[str]:
    """Augment-looking stat names on your own row in the client's game record."""
    for p in game.get("participants") or []:
        stats = p.get("stats") or {}
        keys = sorted(k for k, v in stats.items() if AUGMENT_HINT in k.lower() and v)
        if keys:
            return keys
    return []


def run_diagnose(lcu, riot, count: int, save_dir: Path) -> dict:
    me = lcu.current_summoner()
    name, tag = me.get("gameName"), me.get("tagLine")
    games = lcu.recent_games(count)
    if not games:
        raise SystemExit("The client returned no games")
    platform = (games[0].get("platformId") or "NA1").lower()

    account = riot.account_by_riot_id(name, tag, "americas") if name and tag else None
    listed = set()
    if account:
        listed = set(riot.get("americas", f"/lol/match/v5/matches/by-puuid/{account['puuid']}/ids",
                              {"start": 0, "count": 100}) or [])

    save_dir.mkdir(parents=True, exist_ok=True)
    rows = []
    for g in games:
        match_id = f"{(g.get('platformId') or platform).upper()}_{g.get('gameId')}"
        try:
            status = "ok" if riot.match(match_id) else "404 not found"
        except RiotAPIError as e:
            status = f"{e.status} refused"
        rows.append({"match_id": match_id, "when": _when(g.get("gameCreation")), "queue": g.get("queueId"),
                     "mode": g.get("gameMode"), "in_api_list": match_id in listed, "api_match": status,
                     "client_augment_stats": _augment_keys(g)})
        if g.get("queueId") == 2400:
            (save_dir / f"{match_id}.json").write_text(json.dumps(g), encoding="utf-8")

    mayhem = [r for r in rows if r["queue"] == 2400]
    other = [r for r in rows if r["queue"] != 2400]
    verdict = "no Mayhem games in your recent client history"
    if mayhem:
        served = [r for r in mayhem if r["api_match"] == "ok" or r["in_api_list"]]
        others_ok = any(r["api_match"] == "ok" for r in other)
        if not served and (others_ok or not other):
            verdict = (f"the Riot API does NOT serve Mayhem: 0 of {len(mayhem)} Mayhem games listed or fetchable"
                       + (", while your other games are" if others_ok else ""))
        elif len(served) == len(mayhem):
            verdict = "the Riot API serves your Mayhem games (look elsewhere for the cause)"
        else:
            verdict = f"mixed: {len(served)} of {len(mayhem)} Mayhem games served"
    return {"riot_id": f"{name}#{tag}", "platform": platform, "api_list_size": len(listed),
            "games": rows, "verdict": verdict}


def render(report: dict) -> str:
    lines = [f"# Mayhem availability check: {report['riot_id']} ({report['platform']})", "",
             "| Match | When | Queue | Mode | In API list | API match | Augment stats in client |",
             "|---|---|---|---|---|---|---|"]
    for r in report["games"]:
        lines.append(f"| {r['match_id']} | {r['when']} | {r['queue']} | {r['mode']} | "
                     f"{'yes' if r['in_api_list'] else 'no'} | {r['api_match']} | "
                     f"{', '.join(r['client_augment_stats']) or '-'} |")
    lines += ["", f"**Verdict:** {report['verdict']}"]
    return "\n".join(lines) + "\n"
