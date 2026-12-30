"""The app's settings, saved as JSON as soon as they change (like aramhex: no Save button)."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, fields
from pathlib import Path

LANGUAGES = ("auto", "en_us", "zh_my", "zh_tw")     # auto = follow the game client


@dataclass
class Settings:
    language: str = "auto"
    show_numbers: bool = False
    opacity: float = 0.95
    save_frames: bool = False          # diagnostic screenshots of the card area, kept on this computer
    item_panel: bool = True            # the item panel while you can buy
    check_updates: bool = True

    @classmethod
    def load(cls, path: Path) -> "Settings":
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls()
        known = {f.name for f in fields(cls)}
        s = cls(**{k: v for k, v in raw.items() if k in known})
        if s.language not in LANGUAGES:
            s.language = "auto"
        s.opacity = min(1.0, max(0.5, float(s.opacity)))
        return s

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self), indent=1), encoding="utf-8")
        tmp.replace(path)
