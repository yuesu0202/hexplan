"""hexplan started again in the middle of a game: the offers and picks it logged before (data/live/log.jsonl).

Only when it is certainly the same game: the same champion, mode and ten champions, a start at the same moment (time of
the log line minus game time), no end logged, and every logged line since then readable and in order. Anything else
gives None, and hexplan goes on as it does when it is first started in the middle of a game.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from .session import Offer

SAME_START_S = 20.0           # both starts are known to a second or two; another game can't start this soon
TAIL = 2_000_000              # bytes read from the end of the log; a game writes far less


def _rows(path: Path) -> list[dict | None]:
    """The last log lines; None for one that can't be read."""
    with path.open("rb") as f:
        size = f.seek(0, 2)
        f.seek(max(0, size - TAIL))
        lines = f.read().split(b"\n")
    out: list[dict | None] = []
    for line in lines[1:] if size > TAIL else lines:          # the first one may be cut
        if line.strip():
            try:
                row = json.loads(line.decode("utf-8"))
            except ValueError:
                row = None
            out.append(row if isinstance(row, dict) else None)
    return out


def _same_game(row: dict, champion_id: str, mode: str, champions: list[str], game_time: float, now: datetime) -> bool:
    if (row.get("champion_id"), row.get("game_mode"), row.get("champions")) != (champion_id, mode, champions):
        return False
    started = datetime.fromisoformat(row["time"]).timestamp() - float(row["game_time"])
    return abs(started - (now.timestamp() - game_time)) <= SAME_START_S


def _ids(value) -> tuple[str | None, ...]:
    if not isinstance(value, list) or len(value) not in (3, 4) or any(not isinstance(a, str | None) for a in value):
        raise ValueError("not an offer")
    return tuple(value)


def _replay(rows: list[dict | None]) -> tuple[list[Offer], Offer | None]:
    """The offers in these rows, and the one that was still open at the end."""
    offers: list[Offer] = []
    cur = None
    for row in rows:
        kind = row["event"]
        if kind == "offer":
            ids, rnd = _ids(row["offered"]), row["round"]
            if rnd is not None and rnd not in (1, 2, 3, 4):
                raise ValueError("not a round")
            if cur is None or cur.round != rnd:
                cur = Offer(ids, rnd, 0.0, 0.0, estimated=bool(row.get("round_estimated")))
                offers.append(cur)
            cur.ids, cur.rerolls = ids, int(row.get("rerolls") or 0)
        elif kind == "pick":
            ids, picked = _ids(row["offered"]), row["picked"]
            if cur is None or row["round"] != cur.round or (picked is not None and picked not in ids):
                raise ValueError("a pick without its offer")
            cur.ids, cur.picked, cur = ids, picked, None
        elif kind == "reopened":                 # the same cards came back: it had been hidden, not picked
            if cur is not None or not offers or row["round"] != offers[-1].round:
                raise ValueError("nothing to reopen")
            cur = offers[-1]
            cur.picked = None
    return offers, cur


def earlier_offers(path: Path, champion_id: str | None, mode: str, champions: list[str], game_time: float,
                   now: datetime) -> tuple[list[Offer], Offer | None] | None:
    """(offers so far, the one still open when hexplan was closed) of the game that is running, or None."""
    if not champion_id or len(champions) < 2:
        return None
    try:
        rows = _rows(path)
        last = max((i for i, r in enumerate(rows) if r and r.get("event") == "game_start"), default=None)
        if last is None:
            return None
        first = None
        for i in range(last, -1, -1):            # several starts in one game: back to its first one
            row = rows[i]
            if row is None or row.get("event") == "game_end":
                break
            if row.get("event") == "game_start":
                if not _same_game(row, champion_id, mode, champions, game_time, now):
                    break
                first = i
        if first is None or any(r is None or r.get("event") == "game_end" for r in rows[first:]):
            return None
        offers, current = _replay(rows[first:])
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        return None
    return (offers, current) if offers else None
