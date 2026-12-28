"""Static game data: queues (Riot), items and champions (Data Dragon), augments (CommunityDragon).

None of these need an API key.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import requests

QUEUES_URL = "https://static.developer.riotgames.com/docs/lol/queues.json"
DDRAGON = "https://ddragon.leagueoflegends.com"
# Mayhem augments share this file with Arena; ids match the Tencent ids aramhex uses.
AUGMENTS_URL = ("https://raw.communitydragon.org/latest/plugins/rcp-be-lol-game-data/"
                "global/default/v1/cherry-augments.json")

RARITY = {"kSilver": "silver", "kGold": "gold", "kPrismatic": "prismatic"}
# A "core" item is a finished, non-boots item. This is a first approximation; the probe lists the
# purchased ids so the rule can be checked against real Mayhem matches.
CORE_MIN_GOLD = 2200
_NOT_CORE_TAGS = {"Boots", "Consumable", "Trinket"}


def find_queue(queues: list[dict], description: str = "ARAM: Mayhem") -> int | None:
    for q in queues:
        if (q.get("description") or "").strip().lower() == description.lower():
            return int(q["queueId"])
    return None


def parse_augments(raw: list[dict]) -> dict[str, dict]:
    out = {}
    for a in raw:
        out[str(a["id"])] = {
            "name": a.get("nameTRA") or a.get("augmentNameId") or str(a["id"]),
            "api_name": a.get("augmentNameId", ""),
            "rarity": RARITY.get(a.get("rarity", ""), a.get("rarity", "")),
        }
    return out


def parse_items(raw: dict) -> dict[str, dict]:
    out = {}
    for item_id, x in raw.get("data", {}).items():
        gold = x.get("gold") or {}
        out[str(item_id)] = {
            "name": x.get("name", item_id),
            "total": int(gold.get("total") or 0),
            "purchasable": bool(gold.get("purchasable")),
            "tags": list(x.get("tags") or []),
            "into": list(x.get("into") or []),
            "from": list(x.get("from") or []),
        }
    return out


def parse_champions(raw: dict) -> dict[str, str]:
    """Data Dragon champion.json -> {numeric key: display name}."""
    return {c["key"]: c["name"] for c in raw.get("data", {}).values()}


def is_core_item(item: dict | None, min_gold: int = CORE_MIN_GOLD) -> bool:
    if not item:
        return False
    return (not item["into"] and item["total"] >= min_gold
            and not (_NOT_CORE_TAGS & set(item["tags"])))


@dataclass
class StaticData:
    version: str = ""
    mayhem_queue: int | None = None
    augments: dict[str, dict] = field(default_factory=dict)
    items: dict[str, dict] = field(default_factory=dict)
    champions: dict[str, str] = field(default_factory=dict)

    def augment_name(self, aid: Any) -> str:
        a = self.augments.get(str(aid))
        return f"{a['name']} ({a['rarity']})" if a else f"unknown augment {aid}"

    def item_name(self, iid: Any) -> str:
        it = self.items.get(str(iid))
        return it["name"] if it else f"unknown item {iid}"

    def champion_name(self, cid: Any) -> str:
        return self.champions.get(str(cid), f"champion {cid}")


def _get_json(session, url: str) -> Any:
    resp = session.get(url, timeout=30)
    resp.raise_for_status()
    return resp.json()


def download_static(out_dir: Path, session=None, version: str | None = None) -> StaticData:
    session = session or requests.Session()
    version = version or _get_json(session, f"{DDRAGON}/api/versions.json")[0]
    queues = _get_json(session, QUEUES_URL)
    data = StaticData(
        version=version,
        mayhem_queue=find_queue(queues),
        augments=parse_augments(_get_json(session, AUGMENTS_URL)),
        items=parse_items(_get_json(session, f"{DDRAGON}/cdn/{version}/data/en_US/item.json")),
        champions=parse_champions(_get_json(session, f"{DDRAGON}/cdn/{version}/data/en_US/champion.json")),
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "static.json").write_text(json.dumps(data.__dict__, ensure_ascii=False, indent=1), encoding="utf-8")
    return data


def load_static(out_dir: Path) -> StaticData | None:
    path = out_dir / "static.json"
    if not path.is_file():
        return None
    return StaticData(**json.loads(path.read_text(encoding="utf-8")))
