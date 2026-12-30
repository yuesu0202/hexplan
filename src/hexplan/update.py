"""Is a newer hexplan release out? One request to GitHub's public API, only to compare version numbers.

Nothing about the user is sent: a generic User-Agent and no identifiers. The app only tells you and opens the
release page if you ask; it doesn't download or install anything by itself.
"""

from __future__ import annotations

import re

from . import __version__

REPO = "yuesu0202/hexplan"
LATEST_URL = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{REPO}/releases"


def parse_version(v: str) -> tuple[int, ...]:
    m = re.match(r"v?(\d+(?:\.\d+)*)", (v or "").strip())
    return tuple(int(x) for x in m.group(1).split(".")) if m else ()


def newer(latest: str, current: str = __version__) -> bool:
    a, b = parse_version(latest), parse_version(current)
    return bool(a) and a > b


def latest_release(timeout: float = 5.0) -> dict | None:
    """{'version', 'url'} of the latest published release, or None (offline, no release yet)."""
    try:
        import requests

        r = requests.get(LATEST_URL, timeout=timeout,
                         headers={"User-Agent": "hexplan-research", "Accept": "application/vnd.github+json"})
        if r.status_code != 200:
            return None
        d = r.json()
        return {"version": str(d.get("tag_name", "")).lstrip("v"), "url": d.get("html_url") or RELEASES_PAGE}
    except Exception:
        return None


def check() -> dict | None:
    """The latest release if it is newer than this version, else None."""
    rel = latest_release()
    return rel if rel and newer(rel["version"]) else None
