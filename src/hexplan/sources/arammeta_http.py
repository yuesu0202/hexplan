"""arammeta's published JSON over HTTPS, for computers without Git (the packaged app).

The same files as the sparse git clone in arammeta.py, from GitHub, not from arammeta.com:
- the current commit: one request to the repo's public Git endpoint (`info/refs`), which needs neither Git nor
  GitHub's API;
- the files, from raw.githubusercontent.com at that commit: the ones build_tables() reads (tier list, augment
  pools, augment stats, and champions/<id>.json for each champion in the tier list). Files whose content hasn't
  changed since the last download are skipped (ETag);
- the previous patch's last snapshot, for calibration: from the commit history of tier-list.json through GitHub's
  API (one or two requests; it allows 60 an hour without an account). If the API refuses, calibration is skipped
  for this refresh and the model uses its within-patch estimates.
"""

from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

OWNER_REPO = "Lanternko/ARAM-Mayhem-Database"
API = f"https://api.github.com/repos/{OWNER_REPO}"
RAW = f"https://raw.githubusercontent.com/{OWNER_REPO}"
REFS = f"https://github.com/{OWNER_REPO}.git/info/refs?service=git-upload-pack"
HEADERS = {"User-Agent": "hexplan-research"}
FIXED = ("tier-list.json", "augment-pools.json", "champions/augment-stats.json")
ETAGS = ".etags.json"


def _session(session=None):
    import requests

    s = session or requests.Session()
    s.headers.update(HEADERS)
    return s


def head_commit(s) -> str:
    r = s.get(REFS, timeout=30)
    r.raise_for_status()
    m = re.search(rb"([0-9a-f]{40}) HEAD", r.content)
    if not m:
        raise RuntimeError("arammeta repo: HEAD not found in info/refs")
    return m.group(1).decode()


def _download(s, commit: str, rel: str, dest: Path, etag: str | None = None) -> str | None:
    """Download one docs/api file at this commit; returns its ETag. Skipped (304) when it matches `etag`."""
    headers = {"If-None-Match": etag} if etag and dest.is_file() else {}
    r = s.get(f"{RAW}/{commit}/docs/api/{rel}", timeout=60, headers=headers)
    if r.status_code == 304:
        return etag
    r.raise_for_status()
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    tmp.write_bytes(r.content)
    tmp.replace(dest)
    return r.headers.get("ETag")


def champion_ids(api_dir: Path) -> list[str]:
    from .arammeta import parse_champions

    tier = json.loads((api_dir / "tier-list.json").read_text(encoding="utf-8"))
    return [c["champion_id"] for c in parse_champions(tier)]


def fetch(api_dir: Path, session=None, workers: int = 6) -> str:
    """Bring api_dir up to date with the repo's HEAD. Returns the commit id."""
    s = _session(session)
    commit = head_commit(s)
    try:
        etags = json.loads((api_dir / ETAGS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        etags = {}

    def get(rel: str) -> None:
        etags[rel] = _download(s, commit, rel, api_dir / rel, etags.get(rel))

    for rel in FIXED:
        get(rel)
    rels = [f"champions/{cid}.json" for cid in champion_ids(api_dir)]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(get, rels))
    (api_dir / ETAGS).write_text(json.dumps(etags, indent=0), encoding="utf-8")
    return commit


def patch_at(s, commit: str) -> str:
    r = s.get(f"{RAW}/{commit}/docs/api/tier-list.json", timeout=60)
    r.raise_for_status()
    return str(json.loads(r.content.decode("utf-8", errors="replace")).get("patch_prefix") or "")


def previous_patch_commit(current_patch: str, session=None, days: int = 75) -> tuple[str, str] | None:
    """Last commit whose tier list is for an earlier patch than current_patch: (commit, patch); None if not
    found or GitHub's API is unavailable."""
    s = _session(session)
    since = (date.today() - timedelta(days=days)).isoformat()
    commits: list[str] = []
    try:
        for page in (1, 2, 3):
            r = s.get(f"{API}/commits", timeout=30, headers={"Accept": "application/vnd.github+json"},
                      params={"path": "docs/api/tier-list.json", "since": f"{since}T00:00:00Z", "per_page": 100,
                              "page": page})
            r.raise_for_status()
            batch = r.json()
            commits += [c["sha"] for c in batch]
            if len(batch) < 100:
                break
    except Exception:
        return None
    if not commits or patch_at(s, commits[-1]) == current_patch:
        return None
    lo, hi = 0, len(commits) - 1          # newest first; find the first index whose patch differs
    while lo < hi:
        mid = (lo + hi) // 2
        if patch_at(s, commits[mid]) == current_patch:
            lo = mid + 1
        else:
            hi = mid
    return commits[lo], patch_at(s, commits[lo])


def snapshot(commit: str, out_api_dir: Path, session=None) -> Path:
    """tier-list.json and champions/augment-stats.json at an older commit (as arammeta.snapshot does with git)."""
    s = _session(session)
    for rel in ("tier-list.json", "champions/augment-stats.json"):
        _download(s, commit, rel, out_api_dir / rel)
    return out_api_dir
