"""One game as hexplan sees it: offers, the pick round, which card was picked, the augments held.

Pick round. Mayhem offers augments at levels 3, 7, 11 and 15; after the first, an offer opens when you're back
at base after dying (LoL wiki, ARAM: Mayhem). arammeta's rounds 1-4 are these four picks.
- Offers are counted: a new set of cards is the next round; a set sharing all but one card with the open offer
  is a reroll (same round).
- If hexplan started after the game was running (first game time seen > LATE_S), earlier offers may have been
  missed, so the first offer's round is estimated from the level (how many of 3/7/11/15 it has reached, since
  ARAM players die often and take an offer soon after reaching the level), and counted from there. The round
  is marked as estimated. The same goes when the first offer seen comes after LATE_S and at level 7 or later:
  hexplan started just after the first pick, or could not read that offer.

Pick. The game's local data feed doesn't list augments, so the pick comes from the screen: a left click on a
card (MouseWatcher) followed by the offer closing means that card was picked. A click followed by that card
changing is a reroll. An offer that closes without a click on a card leaves the pick unknown.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .match import same_card, split_ids

CLOSE_S = 2.0
LATE_S = 90.0
NEW_GAME_S = 120.0        # the game clock this far behind the real one since the last look: another game
ROUND_LEVELS = (3, 7, 11, 15)
ROUNDS = len(ROUND_LEVELS)


def round_from_level(level: int | None) -> int | None:
    if not level:
        return None
    return max(1, min(ROUNDS, sum(level >= lv for lv in ROUND_LEVELS)))


@dataclass
class Offer:
    ids: tuple[str | None, ...]
    round: int | None
    first_seen: float
    last_seen: float
    rerolls: int = 0
    estimated: bool = False          # round estimated from the level (hexplan joined mid-game)
    clicked: int | None = None       # index of the card last clicked while this offer was up
    picked: str | None = None
    reopened: int = 0                # times the same cards came back after the offer closed
    reopened_logged: int = 0         # of these, in the log already


@dataclass
class Session:
    offers: list[Offer] = field(default_factory=list)
    current: Offer | None = None
    joined_late: bool | None = None
    last_game_time: float | None = None
    last_feed: float | None = None
    held: list[str] = field(default_factory=list)
    unknown_picks: int = 0
    gap: bool = False                # offers were restored from the log, and one may have passed since then
    left: Offer | None = None        # the last restored offer: it may still be there, whatever the log says
    left_logged: bool = False        # the log has it as closed (picked, or not seen), not as open

    def restore(self, offers: list[Offer], left_open: bool, level: int | None) -> None:
        """hexplan was started again in this game: what it had seen before (resume.earlier_offers). Nothing is open
        then; whether the last offer still is shows when cards do (_goes_on)."""
        self.offers, self.left, self.left_logged = offers, offers[-1], not left_open
        self.held = [o.picked for o in offers if o.picked]
        self.unknown_picks = sum(o.picked is None for o in offers)
        self.gap = (round_from_level(level) or 1) > (offers[-1].round or 0)

    def on_feed(self, game_time: float, now: float | None = None) -> bool:
        """Returns True when a new game started: game time went backwards, or (after hexplan was stopped for a
        while) it moved on much less than the real time `now`. A paused game doesn't count while hexplan looks on,
        since only the time between two looks is compared; one paused for minutes while hexplan is stopped does, and so
        may a game in which the computer slept."""
        started = self.last_game_time is not None and game_time + 5 < self.last_game_time
        if now is not None:
            if self.last_feed is not None:
                started |= (now - self.last_feed) - (game_time - self.last_game_time) > NEW_GAME_S
            self.last_feed = now
        if started:
            self.offers, self.current, self.joined_late = [], None, None
            self.held, self.unknown_picks, self.gap, self.left = [], 0, False, None
        if self.joined_late is None:
            self.joined_late = game_time > LATE_S and not self.offers
        self.last_game_time = game_time
        return started

    def _next_round(self, level: int | None) -> tuple[int | None, bool]:
        if self.offers:
            prev = self.offers[-1]
            if prev.round is None:
                return round_from_level(level) if self.joined_late else None, bool(self.joined_late)
            rnd = min(ROUNDS, prev.round + 1)
            if self.gap:                 # by the level, as after a late start
                self.gap = False
                return max(rnd, round_from_level(level) or 1), True
            return rnd, prev.estimated
        rnd = round_from_level(level)
        if self.joined_late or ((self.last_game_time or 0) > LATE_S and (rnd or 1) > 1):
            return rnd, True
        return 1, False

    def on_offer(self, ids: tuple[str | None, ...], now: float, level: int | None = None) -> tuple[Offer, bool]:
        """Returns the offer and whether its cards changed (new round or reroll)."""
        cur = self.current
        if cur and len(ids) == len(cur.ids):
            # a shared title settled before stays settled when the other cards no longer tell
            ids = tuple(b if a and len(split_ids(a)) > 1 and same_card(a, b) else a for a, b in zip(ids, cur.ids))
            same = sum(same_card(a, b) for a, b in zip(ids, cur.ids))
            known = sum(a is not None and b is not None for a, b in zip(ids, cur.ids))      # read both times
            if same >= (known - 1 if known > 1 else known):
                changed = [i for i, (a, b) in enumerate(zip(ids, cur.ids)) if a != b and a is not None]
                if changed:
                    # cards read (or settled) now that weren't before
                    filled = all(cur.ids[i] is None or same_card(ids[i], cur.ids[i]) for i in changed)
                    if not filled:
                        cur.rerolls += 1
                        if cur.clicked in changed:                       # that click was the reroll button
                            cur.clicked = None
                    cur.ids = tuple(a if a is not None else b for a, b in zip(ids, cur.ids))
                cur.last_seen = now
                return cur, bool(changed)
        prev = self.offers[-1] if self.offers else None
        left, self.left = self.left, None
        if left is not None and self._goes_on(left, ids, level):
            # Only the titles read now count: the other cards may have been rerolled while hexplan was closed.
            self._undo_pick(left)
            left.ids, left.last_seen = ids, now
            left.reopened += self.left_logged
            self.current, self.gap = left, False
            return left, True
        if prev is not None and cur is None and self._same_cards(prev, ids):
            # The same cards again after the offer closed: it was hidden (death, leaving base), not picked.
            self._undo_pick(prev)
            prev.clicked, prev.last_seen = None, now
            prev.reopened += 1
            self.current, self.gap = prev, False
            return prev, True
        rnd, est = self._next_round(level)
        self.current = Offer(ids, rnd, now, now, estimated=est)
        self.offers.append(self.current)
        return self.current, True

    def _undo_pick(self, offer: Offer) -> None:
        if offer.picked is not None:
            if offer.picked in self.held:
                self.held.reverse()
                self.held.remove(offer.picked)
                self.held.reverse()
            offer.picked = None
        elif self.unknown_picks:
            self.unknown_picks -= 1

    @staticmethod
    def _goes_on(left: Offer, ids: tuple, level: int | None) -> bool:
        """Is this the last offer from before the restart? Two of its cards in their places, or no pick seen and too
        early for the next offer."""
        same = len(ids) == len(left.ids) and sum(same_card(a, b) for a, b in zip(ids, left.ids)) >= 2
        return same or left.picked is None and (round_from_level(level) or ROUNDS) <= (left.round or 0)

    @staticmethod
    def _same_cards(prev: Offer, ids: tuple) -> bool:
        """All known cards of the new offer were in the previous one, and at least two are known (a new round's
        cards are random, so this doesn't happen by chance)."""
        known = [a for a in ids if a]
        return len(ids) == len(prev.ids) and len(known) >= 2 and all(any(same_card(a, b) for b in prev.ids)
                                                                              for a in known)

    def on_click(self, index: int | None) -> None:
        if self.current is not None and index is not None and index < len(self.current.ids):
            self.current.clicked = index

    def on_nothing(self, now: float) -> Offer | None:
        """No cards on screen. Returns the offer that just closed (with .picked set if known), else None."""
        cur = self.current
        if cur and now - cur.last_seen > CLOSE_S:
            self.current = None
            if cur.clicked is not None and cur.ids[cur.clicked]:
                cur.picked = cur.ids[cur.clicked]
                self.held.append(cur.picked)
            else:
                self.unknown_picks += 1
            return cur
        return None
