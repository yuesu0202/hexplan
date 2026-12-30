"""Where hexplan keeps its files.

From source (`uv run python -m hexplan ...`): ./data, or HEXPLAN_DATA. The packaged app (hexplan.exe) has no
project folder, so it uses %LOCALAPPDATA%\\hexplan: data\\ for statistics and the game log, settings.json beside it.
Nothing is written next to the exe, so it can live in Program Files or a read-only folder.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def frozen() -> bool:
    """True inside the packaged app (PyInstaller)."""
    return bool(getattr(sys, "frozen", False))


def app_home() -> Path:
    if os.environ.get("HEXPLAN_HOME"):
        return Path(os.environ["HEXPLAN_HOME"])
    if frozen():
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "hexplan"
    return Path(".")


def data_dir() -> Path:
    if os.environ.get("HEXPLAN_DATA"):
        return Path(os.environ["HEXPLAN_DATA"])
    return app_home() / "data"


def settings_file() -> Path:
    return app_home() / ("settings.json" if frozen() or os.environ.get("HEXPLAN_HOME") else "data/settings.json")
