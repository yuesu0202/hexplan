"""Tencent's public per-champion Mayhem statistics (Chinese server), the same endpoint aramhex uses.

The only public source of skill order: max order and full level-up sequences, with games and win rates. The field
format was learned from aramhex (github.com/czgreat/aramhex, MIT, lolhex/data/tencent.py). Tencent publishes no
license for this data, so it is used here for research only and not republished.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import requests

from . import read_json, write_csv, write_json

URL = "https://mlol.qt.qq.com/go/battle_info/odp_proxy/fuwen_hero_rank"
REFERER = "https://101.qq.com/"
SKILL_KEYS = {"1": "Q", "2": "W", "3": "E", "4": "R"}
RARITY = {"kSilver": "silver", "kGold": "gold", "kPrismatic": "prismatic"}

SKILL_FIELDS = ["champion_id", "max_order", "games", "win"]
SEQUENCE_FIELDS = ["champion_id", "max_order", "rank", "sequence", "games", "win"]
CORE_FIELDS = ["champion_id", "rank", "items", "win", "pick"]
ITEM_FIELDS = ["champion_id", "kind", "items", "win", "pick"]
AUGMENT_FIELDS = ["champion_id", "augment_id", "rarity", "rank", "tier", "overall_rank", "overall_tier", "pick"]


def _f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def _i(x):
    try:
        return int(float(x))
    except (TypeError, ValueError):
        return None


def field_values(raw: dict) -> dict:
    """{"code":0,"data":{"_fieldValues":{"R12345":"<json string>"}}} -> the inner dict."""
    if not isinstance(raw, dict) or raw.get("code") not in (0, "0"):
        raise ValueError("unexpected Tencent response")
    out: dict = {}
    for v in ((raw.get("data") or {}).get("_fieldValues") or {}).values():
        try:
            inner = json.loads(v) if isinstance(v, str) else v
        except ValueError:
            continue
        if isinstance(inner, dict):
            out.update(inner)
    return out


def _json_field(fv: dict, key: str) -> dict:
    v = fv.get(key)
    if isinstance(v, dict):
        return v
    try:
        return json.loads(v or "{}")
    except (TypeError, ValueError):
        return {}


def _by_rank(d: dict) -> list:
    return [v for _, v in sorted(d.items(), key=lambda kv: _i(kv[0]) or 0)]


def _keys(seq: str) -> list[str]:
    return [SKILL_KEYS.get(x, x) for x in str(seq).split("&") if x]


def parse_champion(cid: str, raw: dict) -> dict[str, list[dict]]:
    fv = field_values(raw)
    out: dict[str, list[dict]] = {"skill_orders": [], "skill_sequences": [], "core_builds": [], "items": [],
                                  "augments": []}
    for v in _by_rank(_json_field(fv, "skill_json")):
        order = ">".join(_keys(v.get("qwe", "")))
        out["skill_orders"].append({"champion_id": cid, "max_order": order, "games": _i(v.get("qwe_s")),
                                    "win": (_i(v.get("qwe_w")) or 0) / 10000})
        for rank, s in enumerate(_by_rank(v.get("sks") or {}), 1):
            out["skill_sequences"].append({"champion_id": cid, "max_order": order, "rank": rank,
                                           "sequence": "".join(_keys(s.get("sk", ""))), "games": _i(s.get("sk_s")),
                                           "win": (_i(s.get("sk_w")) or 0) / 10000})
    for rank, v in enumerate(_by_rank(_json_field(fv, "itemcore_json")), 1):
        out["core_builds"].append({"champion_id": cid, "rank": rank,
                                   "items": "+".join(x for x in str(v.get("itemcore", "")).split("&") if x),
                                   "win": (_i(v.get("winrate")) or 0) / 10000, "pick": (_i(v.get("showrate")) or 0) / 10000})
    # "pick" for single items = share of games that had the item; they sum to well over 100%.
    for v in _by_rank(_json_field(fv, "itemone_json")):
        out["items"].append({"champion_id": cid, "kind": "item", "items": str(v.get("itemone")),
                             "win": (_i(v.get("winrate")) or 0) / 10000, "pick": (_i(v.get("showrate")) or 0) / 10000})
    for rec in str(fv.get("itemshoes", "")).split("#"):
        f = rec.split("$")
        if len(f) >= 3 and f[0].strip():
            out["items"].append({"champion_id": cid, "kind": "boots", "items": f[0].strip(), "pick": _f(f[1]),
                                 "win": _f(f[2])})
    # Sections "255:..." (all rarities) and "kGold:..." etc.; records rank|champion|augment|rarity|pick|tier.
    by_id: dict[str, dict] = {}
    for section in str(fv.get("augment_json_irank", "")).split("&"):
        key, _, body = section.partition(":")
        for rec in body.split("#"):
            f = rec.split("|")
            if len(f) < 6:
                continue
            a = by_id.setdefault(f[2], {"champion_id": cid, "augment_id": f[2], "pick": _f(f[4])})
            if key == "255":
                a.update(overall_rank=_i(f[0]), overall_tier=f[5].strip() or None)
            else:
                a.update(rarity=RARITY.get(key, key), rank=_i(f[0]), tier=f[5].strip() or None)
    out["augments"] = list(by_id.values())
    return out


def fetch_all(champion_ids: list[str], raw_dir: Path, session=None, delay_s: float = 0.4,
              sleep=time.sleep) -> tuple[dict[str, dict], list[str]]:
    """Download one file per champion (polite: one request at a time, with a pause). Returns raw data and failures."""
    session = session or requests.Session()
    raw_dir.mkdir(parents=True, exist_ok=True)
    got, failed = {}, []
    for cid in champion_ids:
        path = raw_dir / f"{cid}.json"
        if path.is_file():
            got[cid] = read_json(path)
            continue
        for attempt in range(2):
            try:
                resp = session.get(URL, params={"championid": cid}, headers={"Referer": REFERER}, timeout=20)
                resp.raise_for_status()
                data = resp.json()
                field_values(data)  # validates
                path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
                got[cid] = data
                break
            except (requests.RequestException, ValueError):
                if attempt:
                    failed.append(cid)
                sleep(2.0)
        sleep(delay_s)
    return got, failed


def build_tables(raw: dict[str, dict], out_root: Path, failed: list[str] | None = None) -> dict:
    tables: dict[str, list[dict]] = {"skill_orders": [], "skill_sequences": [], "core_builds": [], "items": [],
                                     "augments": []}
    dates, bad = set(), []
    for cid, data in raw.items():
        try:
            parsed = parse_champion(cid, data)
            dates.add(str(field_values(data).get("dtstatdate", "")))
        except ValueError:
            bad.append(cid)
            continue
        for k, rows in parsed.items():
            tables[k] += rows
    date = max(dates) if dates else "unknown"
    out = out_root / date
    manifest = {
        "source": "tencent", "server": "CN", "stat_date": date, "stat_dates_seen": sorted(dates),
        "champions": len(raw) - len(bad), "failed": sorted(set((failed or []) + bad)),
        "rows": {"skill_orders": write_csv(out / "skill_orders.csv", tables["skill_orders"], SKILL_FIELDS),
                 "skill_sequences": write_csv(out / "skill_sequences.csv", tables["skill_sequences"], SEQUENCE_FIELDS),
                 "core_builds": write_csv(out / "core_builds.csv", tables["core_builds"], CORE_FIELDS),
                 "items": write_csv(out / "items.csv", tables["items"], ITEM_FIELDS),
                 "augments": write_csv(out / "augments.csv", tables["augments"], AUGMENT_FIELDS)},
        "terms": "No license published by Tencent; research use only, do not republish.",
    }
    write_json(out / "manifest.json", manifest)
    return manifest
