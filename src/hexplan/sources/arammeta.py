"""arammeta (https://arammeta.com/): TW-server Mayhem statistics collected through the League client.

Terms (README "Data use terms" of github.com/Lanternko/ARAM-Mayhem-Database): the numbers may be used as input to
our own tools; show "Data: AramMeta" with a link wherever they appear; don't republish the raw tables or offer an
export; keep access light. To keep load off arammeta.com we read the same published JSON from the GitHub repo with one
shallow, sparse git clone. Its JSON is not a stable API, so parsing skips rows it can't read and counts them.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from . import read_json, write_csv, write_json

ATTRIBUTION = "Data: AramMeta (https://arammeta.com/)"
REPO_URL = "https://github.com/Lanternko/ARAM-Mayhem-Database.git"
SPARSE_PATHS = ("/docs/api/*.json", "/docs/api/champions/*.json")
RARITY = {"kSilver": "silver", "kGold": "gold", "kPrismatic": "prismatic"}
ROUNDS = 4

CHAMPION_FIELDS = ["champion_id", "name", "games", "wr", "raw_wr", "destiny_item", "destiny_lift"]
AUGMENT_FIELDS = (["champion_id", "augment_id", "rarity", "games", "wr", "lift", "lcb", "pick"]
                  + [f"r{r}_{k}" for r in range(1, ROUNDS + 1) for k in ("games", "wr", "raw_wr", "lift")])
ITEM_FIELDS = ["champion_id", "kind", "list", "items", "games", "wr", "lift", "pick"]
GROUP_FIELDS = ["champion_id", "group", "group_name", "core", "group_games", "group_wr", "group_lift",
                "option_item", "option_games", "option_wr", "option_lift", "option_lcb", "option_pick"]


def sync_repo(repo_dir: Path) -> str:
    """Clone (first time) or update the sparse checkout. Returns the commit id."""
    def git(*args, cwd=None):
        return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()

    if not (repo_dir / ".git").is_dir():
        repo_dir.parent.mkdir(parents=True, exist_ok=True)
        git("clone", "-q", "--depth", "1", "--filter=blob:none", "--sparse", REPO_URL, str(repo_dir))
        git("sparse-checkout", "set", "--no-cone", *SPARSE_PATHS, cwd=repo_dir)
    else:
        git("fetch", "-q", "--depth", "1", "origin", "HEAD", cwd=repo_dir)
        git("reset", "-q", "--hard", "FETCH_HEAD", cwd=repo_dir)
    return git("rev-parse", "HEAD", cwd=repo_dir)


def snapshot(repo_dir: Path, commit: str, out_api_dir: Path) -> Path:
    """Write tier-list.json and augment-stats.json as they were at an older commit (e.g. the last one of a patch),
    for comparisons across patches. Champion detail files are skipped. The history must be fetched first
    (`git fetch --shallow-since=...`)."""
    for rel in ("docs/api/tier-list.json", "docs/api/champions/augment-stats.json"):
        data = subprocess.run(["git", "show", f"{commit}:{rel}"], cwd=repo_dir, check=True,
                              capture_output=True).stdout
        dest = out_api_dir / Path(rel).relative_to("docs/api")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
    return out_api_dir


def _num(x):
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def parse_champions(tier: dict) -> list[dict]:
    rows = []
    for cid, c in (tier.get("champs") or {}).items():
        destiny = c.get("destinyItem") or {}
        rows.append({"champion_id": str(cid), "name": c.get("name_en") or c.get("alias") or str(cid),
                     "games": _num(c.get("g")), "wr": _num(c.get("wr")), "raw_wr": _num(c.get("rawWr")),
                     "destiny_item": destiny.get("id"), "destiny_lift": _num(destiny.get("lift"))})
    return rows


def parse_augment_stats(stats: dict) -> tuple[list[dict], int]:
    """champion -> rarity -> [augment rows with per-round 'slots']. Returns rows and skipped count."""
    rows, skipped = [], 0
    for cid, by_rarity in stats.items():
        for rarity_key, entries in (by_rarity or {}).items():
            for e in entries or []:
                if not isinstance(e, dict) or "id" not in e or _num(e.get("g")) is None:
                    skipped += 1
                    continue
                row = {"champion_id": str(cid), "augment_id": str(e["id"]),
                       "rarity": RARITY.get(rarity_key, rarity_key), "games": e["g"], "wr": _num(e.get("wr")),
                       "lift": _num(e.get("lift")), "lcb": _num(e.get("lcb")), "pick": _num(e.get("pick"))}
                for r, slot in enumerate((e.get("slots") or [])[:ROUNDS], 1):
                    if isinstance(slot, dict):
                        row.update({f"r{r}_games": _num(slot.get("g")), f"r{r}_wr": _num(slot.get("wr")),
                                    f"r{r}_raw_wr": _num(slot.get("rawWr")), f"r{r}_lift": _num(slot.get("lift"))})
                rows.append(row)
    return rows, skipped


def _ids(entry: dict) -> str:
    ids = [str(i.get("id")) for i in entry.get("items") or [] if isinstance(i, dict) and i.get("id") is not None]
    return "+".join(ids) if ids else str(entry.get("slug", ""))


def parse_champion_detail(cid: str, d: dict) -> tuple[list[dict], list[dict]]:
    """Item, boots and spell rows, and item-group rows, for one champion file."""
    items = []
    for kind, key in (("item", "singleItems"), ("pair", "items"), ("boots", "boots"), ("spells", "spells")):
        for list_name, entries in (d.get(key) or {}).items():
            for e in entries or []:
                if isinstance(e, dict) and _num(e.get("g")) is not None:
                    items.append({"champion_id": cid, "kind": kind, "list": list_name, "items": _ids(e),
                                  "games": e["g"], "wr": _num(e.get("wr")), "lift": _num(e.get("lift")),
                                  "pick": _num(e.get("pick"))})
    groups = []
    for g in (d.get("itemClusters") or {}).get("groups") or []:
        base = {"champion_id": cid, "group": g.get("slug"), "group_name": g.get("name_en"),
                "core": "+".join(str(i.get("id")) for i in g.get("core") or []),
                "group_games": _num(g.get("g")), "group_wr": _num(g.get("wr")), "group_lift": _num(g.get("lift"))}
        for o in g.get("options") or []:
            groups.append({**base, "option_item": o.get("id"), "option_games": _num(o.get("g")),
                           "option_wr": _num(o.get("wr")), "option_lift": _num(o.get("lift")),
                           "option_lcb": _num(o.get("lcb")), "option_pick": _num(o.get("pick"))})
    return items, groups


def build_tables(api_dir: Path, out_root: Path, commit: str = "") -> dict:
    """Parse docs/api into CSV tables under out_root/<patch>/. Returns the manifest."""
    tier = read_json(api_dir / "tier-list.json")
    patch = str(tier.get("patch_prefix") or "unknown")
    out = out_root / patch
    champions = parse_champions(tier)
    augments, skipped = parse_augment_stats(read_json(api_dir / "champions" / "augment-stats.json"))
    items, groups, missing = [], [], []
    for c in champions:
        path = api_dir / "champions" / f"{c['champion_id']}.json"
        if not path.is_file():
            missing.append(c["champion_id"])
            continue
        i, g = parse_champion_detail(c["champion_id"], read_json(path))
        items += i
        groups += g
    manifest = {
        "source": "arammeta", "server": "TW", "queue": 2400, "patch": patch, "commit": commit,
        "detail_version": tier.get("detailVersion"),
        "games": (tier.get("patchChanges") or {}).get("currentGames"),
        "rows": {"champions": write_csv(out / "champions.csv", champions, CHAMPION_FIELDS),
                 "champion_augments": write_csv(out / "champion_augments.csv", augments, AUGMENT_FIELDS),
                 "champion_items": write_csv(out / "champion_items.csv", items, ITEM_FIELDS),
                 "item_groups": write_csv(out / "item_groups.csv", groups, GROUP_FIELDS)},
        "skipped_augment_rows": skipped, "champions_without_detail": missing,
        "attribution": ATTRIBUTION, "terms": "Input to own tools only; do not republish these tables.",
    }
    write_json(out / "manifest.json", manifest)
    return manifest
