"""Turn match-v5 match + timeline JSON into one record per player.

A record holds what the recommender needs: champion, augments, items in purchase order, skill
level-up order and the result. Riot IDs are dropped; only the puuid is kept (needed for crawling).
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Callable, Iterable

SLOT_KEY = {1: "Q", 2: "W", 3: "E", 4: "R"}
BASIC_MAX_RANK = 5
_AUGMENT_FIELD = re.compile(r"^playerAugment(\d+)$")

KNOWN_EVENT_TYPES = {
    "BUILDING_KILL", "CHAMPION_KILL", "CHAMPION_SPECIAL_KILL", "CHAMPION_TRANSFORM", "DRAGON_SOUL_GIVEN",
    "ELITE_MONSTER_KILL", "FEAT_UPDATE", "GAME_END", "ITEM_DESTROYED", "ITEM_PURCHASED", "ITEM_SOLD",
    "ITEM_UNDO", "LEVEL_UP", "OBJECTIVE_BOUNTY_FINISH", "OBJECTIVE_BOUNTY_PRESTART", "PAUSE_END",
    "SKILL_LEVEL_UP", "TURRET_PLATE_DESTROYED", "WARD_KILL", "WARD_PLACED",
}


def patch_of(game_version: str) -> str:
    """'16.24.845.8005' -> '16.24'."""
    return ".".join((game_version or "").split(".")[:2])


def augment_slots(participant: dict) -> list[tuple[int, int]]:
    """[(slot number, augment id)] from playerAugmentN fields, slot order, empty slots dropped."""
    slots = []
    for key, value in participant.items():
        m = _AUGMENT_FIELD.match(key)
        if m and isinstance(value, int) and value > 0:
            slots.append((int(m.group(1)), value))
    return sorted(slots)


def match_summary(match: dict) -> dict:
    info = match.get("info", {})
    participants = info.get("participants", [])
    return {
        "match_id": match.get("metadata", {}).get("matchId"),
        "queue_id": info.get("queueId"),
        "game_version": info.get("gameVersion", ""),
        "patch": patch_of(info.get("gameVersion", "")),
        "duration_s": info.get("gameDuration"),
        "game_start_ms": info.get("gameStartTimestamp"),
        "early_surrender": any(p.get("gameEndedInEarlySurrender") for p in participants),
    }


def purchase_sequence(events: Iterable[dict]) -> list[tuple[int, int]]:
    """[(timestamp ms, item id)] of purchases, with undone purchases removed. Sold items stay:
    the order they were bought in is what we want."""
    bought: list[tuple[int, int]] = []
    for e in events:
        kind = e.get("type")
        if kind == "ITEM_PURCHASED":
            bought.append((e.get("timestamp", 0), e["itemId"]))
        elif kind == "ITEM_UNDO":
            before, after = e.get("beforeId", 0), e.get("afterId", 0)
            if before and not after:  # undo of a purchase of `before`
                for i in range(len(bought) - 1, -1, -1):
                    if bought[i][1] == before:
                        del bought[i]
                        break
    return bought


def skill_sequence(events: Iterable[dict]) -> list[int]:
    """Skill slots (1=Q ... 4=R) in the order points were put in. EVOLVE events are skipped."""
    return [e["skillSlot"] for e in events
            if e.get("type") == "SKILL_LEVEL_UP" and e.get("levelUpType", "NORMAL") == "NORMAL"]


def max_order(skills: list[int], max_rank: int = BASIC_MAX_RANK) -> str:
    """Order Q/W/E were maxed, e.g. 'Q>E>W'. Abilities that reached max_rank come first, by when;
    the rest follow by points put in, then by when they got their last point."""
    count = Counter()
    reached: dict[int, int] = {}
    last: dict[int, int] = {}
    for i, slot in enumerate(skills):
        if slot not in (1, 2, 3):
            continue
        count[slot] += 1
        last[slot] = i
        if count[slot] == max_rank:
            reached[slot] = i
    if not count:
        return ""
    big = len(skills) + 1
    order = sorted(count, key=lambda s: (reached.get(s, big), -count[s], last[s]))
    return ">".join(SLOT_KEY[s] for s in order)


def core_build(purchases: list[tuple[int, int]], is_core: Callable[[int], bool], n: int = 3) -> list[int]:
    """First n distinct core items, in the order they were bought."""
    out: list[int] = []
    for _, item_id in purchases:
        if item_id not in out and is_core(item_id):
            out.append(item_id)
            if len(out) == n:
                break
    return out


def timeline_events(timeline: dict) -> tuple[dict[int, list[dict]], Counter]:
    """Events grouped by participantId (in time order), and a count of every event type."""
    per_player: dict[int, list[dict]] = {}
    types: Counter = Counter()
    for frame in timeline.get("info", {}).get("frames", []):
        for e in frame.get("events", []):
            types[e.get("type", "?")] += 1
            pid = e.get("participantId")
            if pid:
                per_player.setdefault(pid, []).append(e)
    for events in per_player.values():
        events.sort(key=lambda e: e.get("timestamp", 0))
    return per_player, types


def player_records(match: dict, timeline: dict | None, is_core: Callable[[int], bool]) -> list[dict]:
    summary = match_summary(match)
    events = timeline_events(timeline)[0] if timeline else {}
    records = []
    for p in match.get("info", {}).get("participants", []):
        mine = events.get(p.get("participantId"), [])
        purchases = purchase_sequence(mine)
        skills = skill_sequence(mine)
        records.append({
            "match_id": summary["match_id"],
            "patch": summary["patch"],
            "duration_s": summary["duration_s"],
            "early_surrender": summary["early_surrender"],
            "puuid": p.get("puuid"),
            "participant_id": p.get("participantId"),
            "team_id": p.get("teamId"),
            "champion_id": p.get("championId"),
            "win": bool(p.get("win")),
            "champ_level": p.get("champLevel"),
            "augments": [aid for _, aid in augment_slots(p)],
            "final_items": [p.get(f"item{i}") for i in range(7) if p.get(f"item{i}")],
            "purchases": [item for _, item in purchases],
            "core_build": core_build(purchases, is_core),
            "skills": skills,
            "max_order": max_order(skills),
        })
    return records
