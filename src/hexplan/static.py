"""Static game data: queues (Riot), items and champions (Data Dragon), augments (CommunityDragon).

None of these need an API key.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import requests

QUEUES_URL = "https://static.developer.riotgames.com/docs/lol/queues.json"
DDRAGON = "https://ddragon.leagueoflegends.com"
# Mayhem augments share this file with Arena; ids match the Tencent ids aramhex uses.
AUGMENTS_URL = ("https://raw.communitydragon.org/latest/plugins/rcp-be-lol-game-data/"
                "global/default/v1/cherry-augments.json")
# Augment names as the game client shows them in other languages, for reading the cards off the screen. On Riot's
# servers outside China (NA included) the Simplified Chinese client is zh_MY, whose names differ from zh_CN
# (checked in a real game: 钝击, 化虚为实, 质变：金色 are zh_MY).
NAME_LOCALES = ("zh_my", "zh_cn", "zh_tw")


def augment_names_url(locale: str) -> str:
    return AUGMENTS_URL.replace("/global/default/", f"/global/{locale}/")


# cherry-augments.json has no descriptions; the game's English string table (~33 MB) does.
STRINGTABLE_URL = "https://raw.communitydragon.org/latest/game/en_us/data/menu/en_us/lol.stringtable.json"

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


def plain(html: str) -> str:
    """Game tooltip markup -> plain text. @Placeholders@ (numbers filled in by the game) become '#'."""
    text = re.sub(r"<br\s*/?>", " ", html or "")
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"@[^@]*@", "#", text)
    return re.sub(r"\s+", " ", text).strip()


def augment_descriptions(raw: list[dict], strings: dict[str, str]) -> dict[str, str]:
    """Augment id -> plain description, found in the string table by internal name, then by display name."""
    by_name: dict[str, list[str]] = {}
    for k, v in strings.items():
        if k.endswith("_name") and not k.startswith("{"):
            by_name.setdefault(v.strip().lower(), []).append(k[:-5])
    out = {}
    for a in raw:
        x = (a.get("augmentNameId") or "").lower()
        base = re.sub(r"^(aram_|cherry_)", "", x)
        keys = [f"kiwi_{x}_summary", f"kiwi_aram_{base}_summary", f"kiwi_{x}_tooltip", f"kiwi_aram_{base}_tooltip",
                f"cherry_{base}_summary", f"cherry_{base}_tooltip"]
        for prefix in sorted(by_name.get((a.get("nameTRA") or "").strip().lower(), []),
                             key=lambda p: (not p.startswith("kiwi"), len(p))):
            keys += [prefix + "_summary", prefix + "_tooltip"]
        text = next((strings[k] for k in keys if strings.get(k)), "")
        if text:
            out[str(a["id"])] = plain(text)
    return out


def parse_augments(raw: list[dict], descriptions: dict[str, str] | None = None) -> dict[str, dict]:
    out = {}
    for a in raw:
        out[str(a["id"])] = {
            "name": a.get("nameTRA") or a.get("augmentNameId") or str(a["id"]),
            "api_name": a.get("augmentNameId", ""),
            "rarity": RARITY.get(a.get("rarity", ""), a.get("rarity", "")),
            "display_tags": [t.lstrip("k") for t in a.get("augmentDisplayTags") or []],
            "desc": (descriptions or {}).get(str(a["id"]), ""),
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
            "stats": {k: v for k, v in (x.get("stats") or {}).items() if v},
            "desc": plain(x.get("description", "")),
        }
    return out


def parse_champions(raw: dict) -> dict[str, str]:
    """Data Dragon champion.json -> {numeric key: display name}."""
    return {c["key"]: c["name"] for c in raw.get("data", {}).values()}


def parse_champion_info(raw: dict) -> dict[str, dict]:
    """Data Dragon championFull.json -> {numeric key: class tags, resource, range, ratings, ability text}."""
    out = {}
    for c in raw.get("data", {}).values():
        spells = c.get("spells") or []
        out[c["key"]] = {
            "ddragon_id": c["id"], "tags": list(c.get("tags") or []), "partype": c.get("partype", ""),
            "range": (c.get("stats") or {}).get("attackrange"), "info": c.get("info") or {},
            "passive": plain((c.get("passive") or {}).get("description", "")),
            "spells": {key: plain(s.get("description", "")) for key, s in zip("QWER", spells)},
        }
    return out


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
    champion_info: dict[str, dict] = field(default_factory=dict)
    augment_names: dict[str, dict[str, str]] = field(default_factory=dict)    # locale -> id -> name
    item_names: dict[str, dict[str, str]] = field(default_factory=dict)       # locale -> id -> name
    champion_names: dict[str, dict[str, str]] = field(default_factory=dict)   # locale -> numeric key -> name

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
    raw_augments = _get_json(session, AUGMENTS_URL)
    strings = _get_json(session, STRINGTABLE_URL)
    strings = strings.get("entries", strings)
    full = _get_json(session, f"{DDRAGON}/cdn/{version}/data/en_US/championFull.json")
    data = StaticData(
        version=version,
        mayhem_queue=find_queue(queues),
        augments=parse_augments(raw_augments, augment_descriptions(raw_augments, strings)),
        items=parse_items(_get_json(session, f"{DDRAGON}/cdn/{version}/data/en_US/item.json")),
        champions=parse_champions(full),
        champion_info=parse_champion_info(full),
        augment_names=fetch_augment_names(session),
    )
    data.item_names, data.champion_names = fetch_ddragon_names(session, version)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "static.json").write_text(json.dumps(data.__dict__, ensure_ascii=False, indent=1), encoding="utf-8")
    return data


def fetch_augment_names(session, locales=NAME_LOCALES) -> dict[str, dict[str, str]]:
    out = {}
    for loc in locales:
        raw = _get_json(session, augment_names_url(loc))
        out[loc] = {str(a["id"]): a.get("nameTRA", "") for a in raw if a.get("nameTRA")}
    return out


def _ddragon_locale(locale: str) -> str:
    lang, _, region = locale.partition("_")
    return f"{lang}_{region.upper()}"


def fetch_ddragon_names(session, version: str, locales=NAME_LOCALES) -> tuple[dict, dict]:
    """Item and champion names in other client languages (Data Dragon), for showing the plan the way the shop
    and the client name things."""
    items, champions = {}, {}
    for loc in locales:
        base = f"{DDRAGON}/cdn/{version}/data/{_ddragon_locale(loc)}"
        items[loc] = {iid: it.get("name", "") for iid, it in _get_json(session, f"{base}/item.json")["data"].items()}
        champions[loc] = parse_champions(_get_json(session, f"{base}/champion.json"))
    return items, champions


def ensure_augment_names(out_dir: Path, data: StaticData, session=None) -> StaticData:
    """Add other-language augment, item and champion names to an existing static.json (a few small requests)
    if it lacks them."""
    session = session or requests.Session()
    changed = False
    missing = [loc for loc in NAME_LOCALES if loc not in (data.augment_names or {})]
    if missing:
        data.augment_names = {**(data.augment_names or {}), **fetch_augment_names(session, missing)}
        changed = True
    missing = [loc for loc in NAME_LOCALES if loc not in (data.item_names or {})]
    if missing and data.version:
        items, champions = fetch_ddragon_names(session, data.version, missing)
        data.item_names = {**(data.item_names or {}), **items}
        data.champion_names = {**(data.champion_names or {}), **champions}
        changed = True
    if changed:
        (out_dir / "static.json").write_text(json.dumps(data.__dict__, ensure_ascii=False, indent=1),
                                             encoding="utf-8")
    return data


def load_static(out_dir: Path) -> StaticData | None:
    path = out_dir / "static.json"
    if not path.is_file():
        return None
    return StaticData(**json.loads(path.read_text(encoding="utf-8")))
