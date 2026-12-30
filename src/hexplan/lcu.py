"""Read-only access to the local League client (LCU) on this PC: your own match history.

The client must be running. It writes a lockfile `name:pid:port:password:protocol` in its install folder;
the password is a per-session local secret and is never printed. Only GET requests to 127.0.0.1 are made.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

import requests
import urllib3

from .proc import run

DEFAULT_LOCKFILES = (Path(r"C:\Riot Games\League of Legends\lockfile"), Path(r"D:\Riot Games\League of Legends\lockfile"))


@dataclass
class Lockfile:
    port: int
    password: str
    protocol: str

    def __repr__(self) -> str:  # keep the password out of logs and tracebacks
        return f"Lockfile(port={self.port}, protocol={self.protocol!r}, password=<hidden>)"


def parse_lockfile(text: str) -> Lockfile:
    parts = text.strip().split(":")
    if len(parts) != 5 or not parts[2].isdigit():
        raise ValueError("unexpected lockfile format")
    return Lockfile(port=int(parts[2]), password=parts[3], protocol=parts[4])


def _install_dir_from_process() -> Path | None:
    """The running client's --install-directory, if Windows will tell us."""
    try:
        out = run(
            ["powershell", "-NoProfile", "-Command",
             "(Get-CimInstance Win32_Process -Filter \"Name='LeagueClientUx.exe'\").CommandLine"],
            capture_output=True, text=True, timeout=15).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    marker = "--install-directory="
    if marker not in out:
        return None
    rest = out.split(marker, 1)[1]
    return Path(rest.split('"', 1)[0].strip())


def find_lockfile(explicit: Path | None = None) -> Path | None:
    candidates = [explicit] if explicit else []
    found = _install_dir_from_process() if not explicit else None
    if found:
        candidates.append(found / "lockfile")
    candidates += list(DEFAULT_LOCKFILES)
    return next((p for p in candidates if p and p.is_file()), None)


class LCU:
    def __init__(self, lock: Lockfile, session=None):
        self.base = f"{lock.protocol}://127.0.0.1:{lock.port}"
        self.session = session or requests.Session()
        self.session.auth = ("riot", lock.password)
        # The client uses a self-signed certificate on localhost only.
        self.session.verify = False
        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

    def get(self, path: str, params: dict | None = None):
        resp = self.session.get(self.base + path, params=params, timeout=10)
        resp.raise_for_status()
        return resp.json()

    def current_summoner(self) -> dict:
        return self.get("/lol-summoner/v1/current-summoner")

    def recent_games(self, count: int = 20) -> list[dict]:
        data = self.get("/lol-match-history/v1/products/lol/current-summoner/matches",
                        {"begIndex": 0, "endIndex": count})
        return ((data or {}).get("games") or {}).get("games") or []
