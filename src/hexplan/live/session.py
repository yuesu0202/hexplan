"""Which pick round an offer belongs to.

Mayhem has four augment rounds (arammeta's round 1-4). We count offer screens:
- a new set of cards is a new round;
- a set that shares at least two cards with the open one is a reroll of one card, same round;
- an offer counts as closed once no cards were read for CLOSE_S seconds;
- if hexplan started after the game was already running (first game time seen > LATE_S), earlier rounds may have
  been missed, so the round is unknown (None) and the score uses all rounds.
A new game is detected when the game time goes backwards.
"""

from __future__ import annotations

from dataclasses import dataclass, field

CLOSE_S = 2.0
LATE_S = 90.0
ROUNDS = 4


@dataclass
class Offer:
    ids: tuple[str, ...]
    round: int | None
    first_seen: float
    last_seen: float
    rerolls: int = 0


@dataclass
class Session:
    offers: list[Offer] = field(default_factory=list)
    current: Offer | None = None
    joined_late: bool | None = None
    last_game_time: float | None = None
    new_game: bool = False

    def on_feed(self, game_time: float) -> bool:
        """Returns True when a new game started."""
        started = self.last_game_time is not None and game_time + 5 < self.last_game_time
        if started:
            self.offers, self.current, self.joined_late = [], None, None
        if self.joined_late is None:
            self.joined_late = game_time > LATE_S and not self.offers
        self.last_game_time = game_time
        return started

    def on_offer(self, ids: tuple[str, ...], now: float) -> tuple[Offer, bool]:
        """Returns the offer and whether its cards changed (new round or reroll)."""
        cur = self.current
        if cur and len(set(ids) & set(cur.ids)) >= 2:
            changed = set(ids) != set(cur.ids)
            if changed:
                cur.ids, cur.rerolls = ids, cur.rerolls + 1
            cur.last_seen = now
            return cur, changed
        rnd = None if self.joined_late else min(ROUNDS, len(self.offers) + 1)
        self.current = Offer(ids, rnd, now, now)
        self.offers.append(self.current)
        return self.current, True

    def on_nothing(self, now: float) -> bool:
        """No cards on screen. Returns True when the open offer just closed."""
        if self.current and now - self.current.last_seen > CLOSE_S:
            self.current = None
            return True
        return False
