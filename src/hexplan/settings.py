"""The app's settings, saved as JSON as soon as they change (like aramhex: no Save button)."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from .sources import write_json

LANGUAGES = ("auto", "en_us", "zh_my", "zh_tw")     # auto = follow the game client


@dataclass
class Settings:
    language: str = "auto"
    show_numbers: bool = False
    opacity: float = 0.95
    save_frames: bool = False          # diagnostic screenshots of the card area, kept on this computer
    item_panel: bool = True            # the item panel while you can buy
    card_labels: bool = True           # the tier word on each augment card
    check_updates: bool = True

    @classmethod
    def load(cls, path: Path) -> "Settings":
        try:
            raw = dict(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError):
            return cls()
        if type(raw.get("opacity")) is int:
            raw["opacity"] = float(raw["opacity"])
        # a value of the wrong type (a damaged file, or edited by hand) falls back to the default
        s = cls(**{f.name: raw[f.name] for f in fields(cls) if type(raw.get(f.name)) is type(f.default)})
        if s.language not in LANGUAGES:
            s.language = "auto"
        s.opacity = min(1.0, max(0.5, s.opacity))
        return s

    def save(self, path: Path) -> None:
        write_json(path, asdict(self))
