"""Tencent's public per-champion Mayhem statistics (Chinese server), the same endpoint aramhex uses.

The only public source of skill order: max order and full level-up sequences, with games and win rates. The field
format was learned from aramhex (github.com/czgreat/aramhex, MIT, lolhex/data/tencent.py). Tencent publishes no
license for this data, so it is used here for research only and not republished.
"""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

from . import RETRY, mark, read_csv, read_json, write_csv, write_json

URL = "https://mlol.qt.qq.com/go/battle_info/odp_proxy/fuwen_hero_rank"
REFERER = "https://101.qq.com/"
SKILL_KEYS = {"1": "Q", "2": "W", "3": "E", "4": "R"}
RARITY = {"kSilver": "silver", "kGold": "gold", "kPrismatic": "prismatic"}

SKILL_FIELDS = ["champion_id", "max_order", "games", "win"]
SEQUENCE_FIELDS = ["champion_id", "max_order", "rank", "sequence", "games", "win"]
CORE_FIELDS = ["champion_id", "rank", "items", "win", "pick"]
ITEM_FIELDS = ["champion_id", "kind", "items", "win", "pick"]
GIVE_UP = 3          # champions failing in a row (two tries each): Tencent is down, skip the rest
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
    """Download one file per champion (polite: one request at a time, with a pause). Returns raw data and failures.
    After GIVE_UP failures in a row only files already saved are read."""
    session = session or requests.Session()
    raw_dir.mkdir(parents=True, exist_ok=True)
    got, failed, in_a_row = {}, [], 0
    for cid in champion_ids:
        path = raw_dir / f"{cid}.json"
        if saved := _saved(path, cid):
            got[cid] = saved
            continue
        if in_a_row >= GIVE_UP:
            failed.append(cid)
            continue
        for attempt in range(2):
            try:
                resp = session.get(URL, params={"championid": cid}, headers={"Referer": REFERER}, timeout=20)
                resp.raise_for_status()
                data = resp.json()
                field_values(data)               # raises for an error code
                in_a_row = 0
                if not _usable(cid, data):       # it answered, but has nothing for this champion
                    failed.append(cid)
                    break
                path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
                got[cid] = data
                break
            except (requests.RequestException, ValueError, AttributeError):
                if attempt:
                    failed.append(cid)
                    in_a_row += 1
                sleep(2.0)
        sleep(delay_s)
    return got, failed


def _usable(cid: str, raw: dict) -> bool:
    try:
        return bool(field_values(raw).get("dtstatdate") and parse_champion(cid, raw)["skill_orders"])
    except (ValueError, AttributeError):
        return False


def _saved(path: Path, cid: str) -> dict | None:
    """A file saved earlier, unless it is missing, cut off or has no data."""
    try:
        data = read_json(path)
    except (OSError, ValueError):
        return None
    return data if _usable(cid, data) else None


def _last_saved(raw_root: Path, cid: str) -> dict | None:
    """The newest usable file saved for this champion on an earlier day."""
    paths = sorted(raw_root.glob(f"*/{cid}.json"), key=lambda p: p.parent.name, reverse=True)
    return next((data for p in paths if (data := _saved(p, cid))), None)


def current_tables(out_root: Path) -> tuple[Path | None, dict, int]:
    """The tables in use: folder, manifest and how many champions have skill orders (0 if they can't be read). The
    count in the manifest can include champions Tencent had nothing for."""
    from ..show import latest_dir

    folder = latest_dir(out_root)
    if folder is None:
        return None, {}, 0
    try:
        man = read_json(folder / "manifest.json")
        return folder, man, len({r["champion_id"] for r in read_csv(folder / "skill_orders.csv")})
    except (OSError, ValueError, KeyError):
        return folder, {}, 0


_UPDATING = threading.Lock()


def update(champion_ids: list[str], data: Path, only: list[str] | None = None, **kw) -> dict | None:
    """Fetch all champions (or `only` these) and rebuild the tables. Champions that can't be fetched keep their last
    saved data, and tables with fewer champions never replace the current ones. Returns the manifest in use, None if
    there is no data at all."""
    with _UPDATING:                      # the retry at the start and "Update statistics" can meet: one after the other
        unfinished = data / "processed" / "tencent" / RETRY
        if only is None:                 # for `only`, the manifest still lists them as failed
            mark(unfinished)
        man = _update(champion_ids, data, only, **kw)
        unfinished.unlink(missing_ok=True)
        return man


def _update(champion_ids: list[str], data: Path, only: list[str] | None, **kw) -> dict | None:
    raw_root, out_root = data / "sources" / "tencent", data / "processed" / "tencent"
    today_cn = datetime.now(timezone(timedelta(hours=8))).strftime("%Y%m%d")
    raw, failed = fetch_all(only or champion_ids, raw_root / today_cn, **kw)
    for cid in champion_ids:
        if cid not in raw and (old := _last_saved(raw_root, cid)):
            raw[cid] = old
    folder, man, champions = current_tables(out_root)
    if len(raw) < champions:
        man["failed"] = failed                   # retry_missing() reads it
        write_json(folder / "manifest.json", man)
        return man
    return build_tables(raw, out_root, failed) if raw else None


def build_tables(raw: dict[str, dict], out_root: Path, failed: list[str] | None = None) -> dict:
    tables: dict[str, list[dict]] = {"skill_orders": [], "skill_sequences": [], "core_builds": [], "items": [],
                                     "augments": []}
    dates, bad = set(), []
    for cid, data in raw.items():
        try:
            parsed = parse_champion(cid, data)
            dates.add(str(field_values(data).get("dtstatdate") or ""))
        except ValueError:
            bad.append(cid)
            continue
        for k, rows in parsed.items():
            tables[k] += rows
    dates.discard("")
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
