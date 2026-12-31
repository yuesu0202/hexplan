"""Loaders for public ARAM: Mayhem statistics (the Riot API does not serve Mayhem; see docs/DESIGN.md section 3)."""

from __future__ import annotations

import csv
import io
import json
import time
from pathlib import Path


def write_text(path: Path, text: str) -> None:
    """Write a file in one step: closing the app or a full disk half way leaves the old file, not a cut-off one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        f.write(text)
    for attempt in range(10):
        try:
            tmp.replace(path)
            return
        except PermissionError:          # Windows: another thread or a virus scanner is reading the old file
            if attempt == 9:
                raise
            time.sleep(0.1)


def write_csv(path: Path, rows: list[dict], fields: list[str]) -> int:
    out = io.StringIO(newline="")
    w = csv.DictWriter(out, fieldnames=fields, extrasaction="ignore")
    w.writeheader()
    w.writerows(rows)
    write_text(path, out.getvalue())
    return len(rows)


def read_csv(path: Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def write_json(path: Path, data) -> None:
    write_text(path, json.dumps(data, ensure_ascii=False, indent=1))


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


RETRY = "retry"      # empty file next to a source's tables while it is fetched: still there = failed or cut short


def mark(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch()
