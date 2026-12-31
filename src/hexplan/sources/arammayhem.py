"""arammayhem.com open data (https://arammayhem.com/data/, CC BY 4.0, credit "Data: arammayhem.com").

We use one file: combos.json, an *editorial* list of champion + augment combos with tags (god, strong, blackTech,
entertainment, trap, bug). It is not measured: the site publishes pick rates only, no win rates and no co-pick
counts. hexplan shows these combos as labelled hints and tests the single-augment ones against arammeta's lifts.
Two requests per refresh (index + combos), cached per data release.
"""

from __future__ import annotations

import re
from pathlib import Path

import requests

from . import read_json, write_csv, write_json

ATTRIBUTION = "Data: arammayhem.com (https://arammayhem.com/data/)"
BASE = "https://arammayhem.com/data/v1"
COMBO_FIELDS = ["combo_id", "champion_id", "augment_ids", "augment_names", "types", "unresolved", "url"]


def fetch(cache_root: Path, session=None) -> Path:
    session = session or requests.Session()
    session.headers.setdefault("User-Agent", "hexplan-research")
    index = session.get(f"{BASE}/index.json", timeout=30)
    index.raise_for_status()
    release = re.sub(r"[^0-9A-Za-z_-]", "_", index.json().get("releaseId", "unknown"))
    out = cache_root / release
    if not _has_rows(out / "combos.json"):
        resp = session.get(f"{BASE}/latest/combos.json", timeout=60)
        resp.raise_for_status()
        if not resp.json().get("rows"):  # don't keep an error answer for the whole release
            raise ValueError("combos.json has no combos")
        out.mkdir(parents=True, exist_ok=True)
        (out / "combos.json").write_bytes(resp.content)
        (out / "index.json").write_bytes(index.content)
    return out


def _has_rows(path: Path) -> bool:
    try:
        return bool(read_json(path).get("rows"))
    except (OSError, ValueError, AttributeError):
        return False


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def build_tables(raw_dir: Path, out_root: Path, static, prefer: dict[str, set[str]]) -> dict:
    """prefer: champion id -> augment ids with data for it (Arena and Mayhem share some names)."""
    data = read_json(raw_dir / "combos.json")
    by_ddragon = {info["ddragon_id"].lower(): cid for cid, info in static.champion_info.items()}
    by_name: dict[str, list[str]] = {}
    for aid, a in static.augments.items():
        by_name.setdefault(_norm(a["name"]), []).append(aid)
    rows, unresolved_total = [], 0
    for r in data.get("rows") or []:
        cid = by_ddragon.get((r.get("championId") or "").lower())
        if not cid:
            unresolved_total += 1
            continue
        ids, missing = [], []
        for names in r.get("augmentNames") or []:
            en = names.get("en", "") if isinstance(names, dict) else str(names)
            hits = by_name.get(_norm(en), [])
            pick = [h for h in hits if h in prefer.get(cid, set())] or hits
            (ids.append(sorted(pick, key=int)[0]) if pick else missing.append(en))
        rows.append({"combo_id": r.get("comboId"), "champion_id": cid, "augment_ids": "|".join(ids),
                     "augment_names": "|".join((n.get("en", "") if isinstance(n, dict) else str(n))
                                               for n in r.get("augmentNames") or []),
                     "types": "|".join(r.get("types") or []), "unresolved": "|".join(missing),
                     "url": r.get("url", "")})
        unresolved_total += bool(missing)
    out = out_root / raw_dir.name
    manifest = {"source": "arammayhem", "release": raw_dir.name, "license": "CC BY 4.0",
                "attribution": ATTRIBUTION, "kind": "editorial combos (not measured)",
                "rows": {"combos": write_csv(out / "combos.csv", rows, COMBO_FIELDS)},
                "rows_with_unresolved": unresolved_total}
    write_json(out / "manifest.json", manifest)
    return manifest


def load_combos(processed_dir: Path | None) -> list[dict]:
    from . import read_csv
    if not processed_dir or not (processed_dir / "combos.csv").is_file():
        return []
    out = []
    for r in read_csv(processed_dir / "combos.csv"):
        out.append({**r, "augment_ids": [a for a in r["augment_ids"].split("|") if a],
                    "types": [t for t in r["types"].split("|") if t]})
    return out
