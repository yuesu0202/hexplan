"""Phase 0 probe: fetch a few of your own Mayhem matches and report which fields the API fills.

Questions it answers (see docs/DESIGN.md, "Open questions"):
1. Does match-v5 fill playerAugmentN for queue 2400, and how many per player?
2. Are there other augment-like fields?
3. Which timeline event types appear (any augment-selection event)?
4. Do purchased item ids exist in Data Dragon (77xxxx variants)?
5. Are skill level-up events present?
Your own row lets you check that the augment order matches the order you picked them.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from .config import split_riot_id, region_for_platform
from .extract import KNOWN_EVENT_TYPES, augment_slots, player_records, timeline_events
from .static import StaticData, is_core_item

_AUGMENTISH = re.compile("augment", re.IGNORECASE)


def summarize(matches: list[dict], timelines: dict[str, dict], static: StaticData, me: str | None = None) -> dict:
    queues: Counter = Counter()
    patches: Counter = Counter()
    augment_fields: Counter = Counter()      # field name -> players with a non-empty value
    augmentish_fields: Counter = Counter()   # any participant key mentioning "augment"
    per_player: Counter = Counter()          # number of augments -> players
    unknown_augments: Counter = Counter()
    event_types: Counter = Counter()
    unknown_items: Counter = Counter()
    prefixed_items: Counter = Counter()
    players = players_with_skills = 0
    my_rows = []

    def core(i: int) -> bool:
        return is_core_item(static.items.get(str(i)))

    for m in matches:
        info = m.get("info", {})
        queues[info.get("queueId")] += 1
        patches[".".join(str(info.get("gameVersion", "")).split(".")[:2])] += 1
        for p in info.get("participants", []):
            players += 1
            for key, value in p.items():
                if _AUGMENTISH.search(key):
                    augmentish_fields[key] += 0
                    if value not in (0, None, "", [], {}):
                        augmentish_fields[key] += 1
            slots = augment_slots(p)
            per_player[len(slots)] += 1
            for slot, aid in slots:
                augment_fields[f"playerAugment{slot}"] += 1
                if str(aid) not in static.augments:
                    unknown_augments[aid] += 1
        tl = timelines.get(m.get("metadata", {}).get("matchId"))
        if tl:
            grouped, types = timeline_events(tl)
            event_types.update(types)
            for events in grouped.values():
                if any(e.get("type") == "SKILL_LEVEL_UP" for e in events):
                    players_with_skills += 1
                for e in events:
                    if e.get("type") == "ITEM_PURCHASED":
                        iid = str(e.get("itemId"))
                        if iid not in static.items:
                            unknown_items[iid] += 1
                        if len(iid) == 6 and iid.startswith("77"):
                            prefixed_items[iid] += 1
        for rec in player_records(m, tl, core):
            if me and rec["puuid"] == me:
                my_rows.append({
                    "match_id": rec["match_id"],
                    "champion": static.champion_name(rec["champion_id"]),
                    "win": rec["win"],
                    "duration_min": round((rec["duration_s"] or 0) / 60, 1),
                    "augments_in_field_order": [static.augment_name(a) for a in rec["augments"]],
                    "core_build": [static.item_name(i) for i in rec["core_build"]],
                    "max_order": rec["max_order"],
                })

    return {
        "matches": len(matches),
        "timelines": sum(1 for m in matches if m.get("metadata", {}).get("matchId") in timelines),
        "players": players,
        "queues": dict(queues),
        "patches": dict(patches),
        "augment_fields_filled": dict(sorted(augment_fields.items())),
        "augmentish_fields": dict(sorted(augmentish_fields.items())),
        "augments_per_player": dict(sorted(per_player.items())),
        "unknown_augment_ids": dict(unknown_augments),
        "event_types": dict(event_types.most_common()),
        "unknown_event_types": sorted(t for t in event_types if t not in KNOWN_EVENT_TYPES),
        "players_with_skill_events": players_with_skills,
        "unknown_item_ids": dict(unknown_items.most_common()),
        "prefixed_77_item_ids": dict(prefixed_items.most_common()),
        "my_games": my_rows,
    }


def render_markdown(report: dict) -> str:
    lines = [
        "# Probe report", "",
        f"- Matches: {report['matches']} (timelines: {report['timelines']}), players: {report['players']}",
        f"- Queues: {report['queues']}  Patches: {report['patches']}", "",
        "## 1. Augment fields",
        f"- playerAugmentN filled (players): {report['augment_fields_filled'] or 'NONE'}",
        f"- Augments per player: {report['augments_per_player']}",
        f"- Every participant field mentioning 'augment' (players with a value): {report['augmentish_fields']}",
        f"- Augment ids not in CommunityDragon: {report['unknown_augment_ids'] or 'none'}", "",
        "## 2. Timeline",
        f"- Event types: {report['event_types']}",
        f"- Not in the known list (look for augment selection here): {report['unknown_event_types'] or 'none'}",
        f"- Players with SKILL_LEVEL_UP events: {report['players_with_skill_events']}", "",
        "## 3. Items",
        f"- Purchased ids not in Data Dragon: {report['unknown_item_ids'] or 'none'}",
        f"- 77xxxx ids purchased: {report['prefixed_77_item_ids'] or 'none'}", "",
        "## 4. Your games (check the augment order against what you picked)",
    ]
    if not report["my_games"]:
        lines.append("- none found")
    for g in report["my_games"]:
        lines += [
            f"### {g['match_id']}: {g['champion']}, {'win' if g['win'] else 'loss'}, {g['duration_min']} min",
            f"- Augments (field order): {', '.join(g['augments_in_field_order']) or 'NONE'}",
            f"- Core build: {', '.join(g['core_build']) or 'none'}",
            f"- Skill max order: {g['max_order'] or 'none'}",
        ]
    return "\n".join(lines) + "\n"


def run_probe(client, static: StaticData, riot_id: str, platform: str, n_matches: int,
              raw_dir: Path, out_dir: Path) -> tuple[dict, Path]:
    game_name, tag_line = split_riot_id(riot_id)
    region = region_for_platform(platform)
    account = client.account_by_riot_id(game_name, tag_line, region)
    if not account:
        raise SystemExit(f"Riot ID {riot_id!r} not found")
    puuid = account["puuid"]
    ids = client.match_ids(puuid, platform, count=n_matches)
    if not ids:
        raise SystemExit("No ARAM: Mayhem (queue 2400) matches found for this account on this platform")

    raw_dir.mkdir(parents=True, exist_ok=True)
    matches, timelines = [], {}
    for mid in ids:
        m = client.match(mid)
        if not m:
            continue
        matches.append(m)
        (raw_dir / f"{mid}.json").write_text(json.dumps(m), encoding="utf-8")
        tl = client.timeline(mid)
        if tl:
            timelines[mid] = tl
            (raw_dir / f"{mid}_timeline.json").write_text(json.dumps(tl), encoding="utf-8")

    report = summarize(matches, timelines, static, me=puuid)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = out_dir / stamp
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "report.json").write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    (run_dir / "report.md").write_text(render_markdown(report), encoding="utf-8")
    return report, run_dir
