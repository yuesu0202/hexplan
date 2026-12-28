"""Minimal Riot API client: account-v1 and match-v5, with client-side rate limiting.

The key goes only in the X-Riot-Token header, never in URLs, logs or error messages.
"""

from __future__ import annotations

import time
from collections import deque
from typing import Any, Callable
from urllib.parse import quote

import requests

from .config import MAYHEM_QUEUE_ID, account_region, platform_of_match, region_for_platform

# Development and personal keys: 20 requests / 1 s and 100 requests / 2 min (per routing value).
DEV_KEY_LIMITS: tuple[tuple[int, float], ...] = ((20, 1.0), (100, 120.0))


class RiotAPIError(RuntimeError):
    def __init__(self, status: int, path: str, hint: str = ""):
        self.status = status
        super().__init__(f"Riot API {status} for {path}" + (f": {hint}" if hint else ""))


class RateLimiter:
    """Sliding windows: block until every (count, seconds) window has room."""

    def __init__(self, limits=DEV_KEY_LIMITS, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep):
        self.limits = tuple(limits)
        self.clock = clock
        self.sleep = sleep
        self._calls = [deque() for _ in self.limits]

    def acquire(self) -> None:
        while True:
            now = self.clock()
            wait = 0.0
            for (count, seconds), calls in zip(self.limits, self._calls):
                while calls and now - calls[0] >= seconds:
                    calls.popleft()
                if len(calls) >= count:
                    wait = max(wait, seconds - (now - calls[0]))
            if wait <= 0:
                for calls in self._calls:
                    calls.append(now)
                return
            self.sleep(wait)


_HINTS = {
    401: "no API key sent",
    403: ("key missing, expired (development keys last 24 h) or not allowed for this endpoint; for a single "
          "match id it can also mean the id is not a League match (e.g. TFT shares the id range)"),
}


class RiotClient:
    def __init__(self, api_key: str, session: Any = None, limiters: dict[str, RateLimiter] | None = None,
                 sleep: Callable[[float], None] = time.sleep, max_retries: int = 5, timeout: float = 10.0):
        if not api_key:
            raise ValueError("RIOT_API_KEY is not set (see .env.example)")
        self._key = api_key
        self.session = session or requests.Session()
        # Riot counts limits per routing value, so each host gets its own limiter.
        self._limiters = limiters if limiters is not None else {}
        self.sleep = sleep
        self.max_retries = max_retries
        self.timeout = timeout

    def _limiter(self, host: str) -> RateLimiter:
        if host not in self._limiters:
            self._limiters[host] = RateLimiter(sleep=self.sleep)
        return self._limiters[host]

    def get(self, host: str, path: str, params: dict | None = None) -> Any | None:
        """JSON body, or None on 404. Retries 429 (honouring Retry-After) and 5xx."""
        url = f"https://{host}.api.riotgames.com{path}"
        for attempt in range(self.max_retries + 1):
            self._limiter(host).acquire()
            resp = self.session.get(url, params=params, headers={"X-Riot-Token": self._key}, timeout=self.timeout)
            status = resp.status_code
            if status == 200:
                return resp.json()
            if status == 404:
                return None
            if status != 429 and status < 500:
                raise RiotAPIError(status, path, _HINTS.get(status, ""))
            if attempt == self.max_retries:
                break
            if status == 429:
                try:
                    wait = float(resp.headers.get("Retry-After", 1))
                except (TypeError, ValueError):
                    wait = 1.0
                self.sleep(max(wait, 0.0))
            else:
                self.sleep(min(2.0 ** attempt, 30.0))
        raise RiotAPIError(status, path, f"gave up after {self.max_retries + 1} attempts")

    # account-v1
    def account_by_riot_id(self, game_name: str, tag_line: str, region: str) -> dict | None:
        path = f"/riot/account/v1/accounts/by-riot-id/{quote(game_name, safe='')}/{quote(tag_line, safe='')}"
        return self.get(account_region(region), path)

    # match-v5
    def match_ids(self, puuid: str, platform: str, queue: int = MAYHEM_QUEUE_ID, start: int = 0,
                  count: int = 20) -> list[str]:
        path = f"/lol/match/v5/matches/by-puuid/{quote(puuid, safe='')}/ids"
        params = {"queue": queue, "start": start, "count": count}
        return self.get(region_for_platform(platform), path, params) or []

    def match(self, match_id: str) -> dict | None:
        region = region_for_platform(platform_of_match(match_id))
        return self.get(region, f"/lol/match/v5/matches/{quote(match_id, safe='')}")

    def timeline(self, match_id: str) -> dict | None:
        region = region_for_platform(platform_of_match(match_id))
        return self.get(region, f"/lol/match/v5/matches/{quote(match_id, safe='')}/timeline")
