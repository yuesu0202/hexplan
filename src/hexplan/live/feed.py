"""Riot's Live Client Data API: https://127.0.0.1:2999/liveclientdata/allgamedata while a game runs.

Riot provides it for third-party tools; it is local (nothing leaves the computer), read-only, and needs no key.
It gives the champion, items, level, ability levels, gold, game time and the end-of-game result, and for every
player the champion, items held and whether they are dead. It has no augment fields (checked in real Mayhem
games); the parser still looks for any field named like "augment", and with --save-frames the runner saves one raw
sample per game (data/live/, gitignored: it contains the other players' names).

The certificate is Riot's self-signed one for 127.0.0.1, so verification is off for this one local URL only.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

import requests

URL = "https://127.0.0.1:2999/liveclientdata/allgamedata"


@dataclass
class GameState:
    champion_id: str | None
    champion_name: str
    items: list[str]
    level: int
    abilities: dict[str, int]
    gold: float
    game_time: float
    game_mode: str
    result: str | None = None                   # "Win" / "Lose" once the game ends
    augments: list[str] = field(default_factory=list)   # names, if the feed lists them
    allies: list[str] = field(default_factory=list)     # champion ids
    enemies: list[str] = field(default_factory=list)
    enemy_items: list[tuple[str, list[str]]] = field(default_factory=list)   # (champion id, items held)
    dead: bool = False                          # you can buy only while dead or at the start (ARAM)
    champion_raw: str = ""                      # rawChampionName, to log when the champion is not recognized
    champion_names: list[tuple[str | None, str]] = field(default_factory=list)   # (id, name) of everyone in the game


class Feed:
    def __init__(self, url: str = URL, timeout: float = 1.0):
        import urllib3

        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
        self.url, self.timeout = url, timeout
        self._session = requests.Session()
        self._session.verify = False
        self._session.trust_env = False      # never send this local request through a proxy

    def fetch(self) -> dict | None:
        try:
            r = self._session.get(self.url, timeout=self.timeout)
        except requests.RequestException:
            return None
        if r.status_code != 200:
            return None
        try:
            return r.json()
        except ValueError:
            return None


def _norm(text: str) -> str:
    """Lower case, letters and digits only (Kai'Sa, Dr. Mundo, Nunu & Willump; CJK characters are kept)."""
    return re.sub(r"[\W_]+", "", (text or "").casefold())


def _champion_id(player: dict, static) -> str | None:
    """The champion's numeric key: from the internal name (rawChampionName, e.g. game_character_displayname_Ahri,
    or the skin's), else from the shown name in English or any client language. The shown name is in the
    client's language (瑟菈纷 for Seraphine on NA's Chinese client), so English alone is not enough."""
    keys = []
    for field_ in ("rawChampionName", "rawSkinName"):
        m = re.search(r"displayname_([A-Za-z0-9]+)", player.get(field_) or "")
        if m:
            keys.append(_norm(m.group(1)))
    info = static.champion_info or {}
    for key in keys:
        for cid, x in info.items():
            if key in (_norm(x.get("ddragon_id", "")), _norm(static.champions.get(cid, ""))):
                return cid
    name = _norm(player.get("championName") or "")
    if not name:
        return None
    tables = [static.champions, *(static.champion_names or {}).values()]
    for table in tables:
        for cid, n in table.items():
            if _norm(n) == name:
                return cid
    return None


def _item_id(item: dict, static) -> str | None:
    iid = str(item.get("itemID", ""))
    if iid in static.items:
        return iid
    from ..recommend import resolve_item    # Mayhem may use variant ids; fall back to the item's name

    return resolve_item(static, item.get("displayName", "")) if item.get("displayName") else None


def _find_augments(obj: Any, depth: int = 0) -> list[str]:
    """Any list under a key containing 'augment', as names (or ids)."""
    found: list[str] = []
    if depth > 4:
        return found
    if isinstance(obj, dict):
        for k, v in obj.items():
            if "augment" in str(k).lower() and isinstance(v, list):
                for a in v:
                    if isinstance(a, dict):
                        name = a.get("displayName") or a.get("name") or a.get("id")
                        if name:
                            found.append(str(name))
                    elif a not in (None, "", 0):
                        found.append(str(a))
            elif isinstance(v, (dict, list)):
                found += _find_augments(v, depth + 1)
    elif isinstance(obj, list):
        for v in obj:
            found += _find_augments(v, depth + 1)
    return found


def _same(a: dict, b: dict) -> bool:
    for k in ("riotId", "summonerName"):
        if a.get(k) and a.get(k) == b.get(k):
            return True
    return False


def parse(data: dict | None, static) -> GameState | None:
    if not data or "activePlayer" not in data:
        return None
    me = data.get("activePlayer") or {}
    players = data.get("allPlayers") or []
    mine = next((p for p in players if _same(p, me)), None)
    if mine is None:
        return None
    team = mine.get("team")
    abilities = {k: int((me.get("abilities") or {}).get(k, {}).get("abilityLevel") or 0) for k in "QWER"}
    result = None
    for e in (data.get("events") or {}).get("Events", []):
        if e.get("EventName") == "GameEnd":
            result = e.get("Result")
    game = data.get("gameData") or {}
    return GameState(
        champion_id=_champion_id(mine, static),
        champion_name=mine.get("championName", ""),
        items=[i for i in (_item_id(it, static) for it in mine.get("items") or []) if i],
        level=int(me.get("level") or mine.get("level") or 0),
        abilities=abilities,
        gold=float(me.get("currentGold") or 0.0),
        game_time=float(game.get("gameTime") or 0.0),
        game_mode=str(game.get("gameMode") or ""),
        result=result,
        augments=_find_augments(me) or _find_augments(mine),
        allies=[c for c in (_champion_id(p, static) for p in players if p.get("team") == team) if c],
        enemies=[c for c in (_champion_id(p, static) for p in players if p.get("team") != team) if c],
        enemy_items=[(c, [i for i in (_item_id(it, static) for it in p.get("items") or []) if i])
                     for p, c in ((p, _champion_id(p, static)) for p in players if p.get("team") != team) if c],
        dead=bool(mine.get("isDead")),
        champion_raw=str(mine.get("rawChampionName") or ""),
        champion_names=[(_champion_id(p, static), str(p.get("championName") or "")) for p in players],
    )
