"""Routing tables, constants and API-key loading."""

from __future__ import annotations

import os
from pathlib import Path

# Riot static queues.json lists queueId 2400 as "ARAM: Mayhem" (checked 2026-12-27).
MAYHEM_QUEUE_ID = 2400

# Platform routing value -> regional routing value (match-v5 lives on the regional hosts).
PLATFORM_TO_REGION = {
    "na1": "americas", "br1": "americas", "la1": "americas", "la2": "americas",
    "euw1": "europe", "eun1": "europe", "tr1": "europe", "ru": "europe", "me1": "europe",
    "kr": "asia", "jp1": "asia",
    "oc1": "sea", "sg2": "sea", "tw2": "sea", "vn2": "sea",
}
# account-v1 is served only from these three; any of them can look up any account.
ACCOUNT_REGIONS = ("americas", "europe", "asia")

DATA_DIR = Path(os.environ.get("HEXPLAN_DATA", "data"))


def region_for_platform(platform: str) -> str:
    try:
        return PLATFORM_TO_REGION[platform.lower()]
    except KeyError:
        raise ValueError(f"unknown platform {platform!r}; expected one of {sorted(PLATFORM_TO_REGION)}") from None


def account_region(region: str) -> str:
    return region if region in ACCOUNT_REGIONS else "asia"


def platform_of_match(match_id: str) -> str:
    """'NA1_5123456789' -> 'na1'."""
    platform, sep, rest = match_id.partition("_")
    if not sep or not rest:
        raise ValueError(f"not a match id: {match_id!r}")
    return platform.lower()


def split_riot_id(riot_id: str) -> tuple[str, str]:
    """'Some Name#NA1' -> ('Some Name', 'NA1')."""
    name, sep, tag = riot_id.rpartition("#")
    if not sep or not name.strip() or not tag.strip():
        raise ValueError(f"Riot ID must look like Name#TAG, got {riot_id!r}")
    return name.strip(), tag.strip()


def load_api_key(env_file: Path = Path(".env")) -> str | None:
    """RIOT_API_KEY from the environment, else from a KEY=VALUE .env file. Never logged."""
    key = os.environ.get("RIOT_API_KEY", "").strip()
    if key:
        return key
    if env_file.is_file():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            name, _, value = line.partition("=")
            if name.strip() == "RIOT_API_KEY":
                value = value.strip().strip('"').strip("'")
                return value or None
    return None
