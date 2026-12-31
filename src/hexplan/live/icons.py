"""Item pictures for the panels, so an item can be found in the shop by its look as well as its name (the names in
the Chinese client on NA are Malaysian Chinese, zh_MY, which may differ from what a player knows).

Data Dragon's 64 px item icons, downloaded once per game version into data/static/item-icons/<version>/ (about
370 small files, 1-2 MB). The panel shows a picture only when its file is there, so a missing download just means
text only.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path

from ..static import DDRAGON

ICON_URL = DDRAGON + "/cdn/{version}/img/item/{iid}.png"
FOLDER = "item-icons"


def icon_dir(data_root: Path, version: str) -> Path:
    return data_root / "static" / FOLDER / (version or "unknown")


def items_by_name(static) -> dict[str, str]:
    """English item name -> one item id. Data Dragon repeats many items under other ids (Arena and other modes);
    they share the picture, so the plain shop id is kept: purchasable first, then the shortest id."""
    out: dict[str, str] = {}
    for iid, it in sorted(static.items.items(),
                          key=lambda kv: (not kv[1].get("purchasable"), len(kv[0]), kv[0])):
        name = it.get("name") or ""
        if name and it.get("total", 0) > 0 and name not in out:
            out[name] = iid
    return out


def find_items(text: str, by_name: dict[str, str]) -> list[str]:
    """Ids of the items named in an (English-named) plan line, in the order they appear. Longer names win over
    names inside them (Long Sword in a longer name), and a name must stand as a whole word (Chinese text
    may touch it directly: 出Infinity Edge)."""
    taken: list[tuple[int, int]] = []
    found: list[tuple[int, str]] = []
    for name in sorted(by_name, key=len, reverse=True):
        for m in re.finditer(r"(?<![A-Za-z0-9'])" + re.escape(name) + r"(?![A-Za-z0-9'])", text):
            a, b = m.span()
            if any(a < y and x < b for x, y in taken):
                continue
            taken.append((a, b))
            found.append((a, by_name[name]))
    out: list[str] = []
    for _, iid in sorted(found):
        if iid not in out:
            out.append(iid)
    return out


def prefetch(data_root: Path, static, session=None, stop=None) -> int:
    """Download the icons that are missing for this version (and remove other versions' folders). Returns how
    many were downloaded. Errors only mean fewer pictures."""
    import requests

    folder = icon_dir(data_root, static.version)
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.parent.iterdir():
        if old.is_dir() and old != folder:
            shutil.rmtree(old, ignore_errors=True)
    session = session or requests.Session()
    session.headers.setdefault("User-Agent", "hexplan-research")
    got = 0
    for iid in sorted(set(items_by_name(static).values())):
        if stop is not None and stop.is_set():
            break
        path = folder / f"{iid}.png"
        if path.is_file():
            continue
        try:
            r = session.get(ICON_URL.format(version=static.version, iid=iid), timeout=15)
            if r.status_code != 200 or not r.content.startswith(b"\x89PNG"):
                continue
            tmp = path.with_suffix(".part")
            tmp.write_bytes(r.content)
            tmp.replace(path)
            got += 1
        except Exception:
            continue
    return got
