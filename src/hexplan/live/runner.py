"""The live loop, and `--image` to run the same recognition on saved screenshots.

Each tick (about 3 per second):
1. every second, read Riot's local feed: champion, items, level, game time, result;
2. grab only the three title boxes from the game window and read them (recognition only, ~30 ms);
   skip the read when the pixels haven't changed;
3. two or more titles matched to Mayhem augments = an offer: score it, show the overlay, log it;
   a left click on a card followed by the offer closing = that card was picked (augments held);
   no offer and you can buy (ARAM: at the start, while dead, just after respawning) = the item panel: next items
   for what you hold and the augments held, armor vs magic resist and items against tanks / healing for the
   enemy team (from the feed: their champions and items);
4. while the layout hasn't been confirmed on this computer, run full text detection on the card area every few
   seconds to find the titles and save the measured layout.

Everything stays on this computer, in data/live/ (gitignored): log.jsonl (offers, picks, results), errors.log,
and with --save-frames, title-area images and one raw feed sample per game (it contains other players' names).
"""

from __future__ import annotations

import json
import threading
import time
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import numpy as np

from .. import stat_bonus as SB
from . import i18n, resume
from . import layout as L
from .engine import format_text
from .match import AugmentMatcher, is_stat_shard, normalize, same_card, split_ids

TICK_S = 0.35
FEED_S = 1.0
FIRST_ANSWER_S = 5.0    # after a restart: wait this long for the game's first answer before reading cards
DETECT_S = 4.0          # full detection at most this often, only while the layout is unconfirmed
SAME_ROW_H = 0.03       # title texts within this share of the window height are one row
MAX_FRAMES = 40         # --save-frames keeps at most this many images per run
MIN_KNOWN = 2           # titles that must match an augment to count as an offer
STALE_DAYS = 10
TITLE_BG_MAX = 45       # title_like(): card background median brightness at most this
TITLE_TEXT_MIN = 150    # ... and its brightest pixels (text) at least this
FORCE_READ_S = 3.0      # run OCR at least this often anyway, in case title_like() or the check below misses something
SAME_PIXELS = 24        # titles are read again when any small part of them changed by this much (0-255); an average over
                        # the whole row misses one new title among four
RESHOW_S = 2.5          # a click hid the panel but the offer is still up after this long: show it again
AFTER_PICK_S = 8.0      # how long the "Picked: X" panel with that augment's plan stays up
SHOP_START_S = 60.0     # the shop panel shows during the first minute (everyone buys at the start) ...
SHOP_AFTER_RESPAWN_S = 12.0   # ... while dead, and this long after respawning (still in the fountain)
STATE_OLD_S = 10.0      # no answer from the game for this long: being dead back then no longer shows the item panel


def read_cards(img: np.ndarray, boxes: list[L.Box], reader, matcher: AugmentMatcher) -> list[dict]:
    """boxes are in img's coordinates."""
    reads = []
    for (x0, y0, x1, y1) in boxes:
        text, conf = reader.read_line(img[y0:y1, x0:x1])
        aid, sim = matcher.match(text) if text else (None, 0.0)
        reads.append({"text": text, "conf": round(conf, 3), "augment_id": aid, "similarity": round(sim, 1),
                      "shard": is_stat_shard(text)})
    for r, aid in zip(reads, matcher.settle([r["augment_id"] for r in reads])):
        r["augment_id"] = aid
    return reads


def title_like(img: np.ndarray, boxes: list[L.Box]) -> int:
    """How many boxes look like an augment title: a dark card background with bright text. Measured on a real
    game (2560x1440): offer title boxes have median brightness 12-37 with text near 230; gameplay boxes almost
    never have both. A cheap check that saves running OCR on every changing gameplay frame."""
    import cv2

    n = 0
    for (x0, y0, x1, y1) in boxes:
        crop = img[y0:y1, x0:x1]
        if crop.size == 0:
            continue
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        if np.median(gray) <= TITLE_BG_MAX and np.percentile(gray, 99.5) >= TITLE_TEXT_MIN:
            n += 1
    return n


def offer_ids(reads: list[dict]) -> tuple[str | None, ...] | None:
    if any(r["shard"] for r in reads):
        return None
    known = [r["augment_id"] for r in reads if r["augment_id"]]
    if len(set(known)) < MIN_KNOWN or len(set(known)) < len(known):
        return None
    return tuple(r["augment_id"] for r in reads)


def find_titles(img: np.ndarray, origin: tuple[int, int], width: int, height: int, reader,
                matcher: AugmentMatcher) -> L.Layout | None:
    """Full detection on img (whose top-left is `origin` in the window): a row of 3 or 4 matched titles -> the
    measured layout."""
    hits = []
    for tb in reader.detect(img):
        aid, _ = matcher.match(tb.text)
        if aid:
            x0, y0, x1, y1 = tb.box
            hits.append((x0 + origin[0], y0 + origin[1], x1 + origin[0], y1 + origin[1]))
    hits.sort(key=lambda b: (b[1] + b[3]) / 2)
    rows: list[list] = []
    for b in hits:
        yc = (b[1] + b[3]) / 2
        if rows and abs(yc - (rows[-1][0][1] + rows[-1][0][3]) / 2) < SAME_ROW_H * height:
            rows[-1].append(b)
        else:
            rows.append([b])
    for row in sorted(rows, key=len, reverse=True):
        if len(row) >= 3:
            found = L.from_text_boxes(sorted(row, key=lambda b: b[0]), width, height)
            if found:
                return found
    return None


def _union(boxes: list[L.Box]) -> L.Box:
    return min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)


def _relative(boxes: list[L.Box], origin: L.Box) -> list[L.Box]:
    return [(b[0] - origin[0], b[1] - origin[1], b[2] - origin[0], b[3] - origin[1]) for b in boxes]


def best_reading(readings: list[tuple[list[dict], int]]) -> tuple[tuple | None, list[dict], int]:
    """Reads of the same frame with 4 and 3 card boxes -> (ids, reads, count) of the one with most cards read.
    A stat shard title in any reading means the screen is a stat anvil, not an augment offer: boxes of the wrong
    count cut the shard titles into fragments that can look like augment names."""
    if any(r["shard"] for reads, _ in readings for r in reads):
        return None, readings[0][0] if readings else [], 0
    best = None
    for reads, n in readings:
        ids = offer_ids(reads)
        if ids and (best is None or sum(a is not None for a in ids) > sum(a is not None for a in best[0])):
            best = (ids, reads, n)
    return best or (None, readings[0][0] if readings else [], 0)


def read_frame(frame: np.ndarray, layout: L.Layout, reader, matcher) -> tuple[tuple | None, list[dict], int]:
    """A full window image -> (offer ids or None, reads, card count), from 4 and 3 card boxes."""
    h, w = frame.shape[:2]
    readings = [(read_cards(frame, layout.boxes(w, h, n), reader, matcher), n) for n in (4, 3)]
    ids, reads, n = best_reading(readings)
    return (ids, reads, n) if ids else (None, reads, 3)


class GameLog:
    def __init__(self, folder: Path):
        self.folder = folder
        folder.mkdir(parents=True, exist_ok=True)
        self.now = datetime.now

    def event(self, kind: str, **fields) -> None:
        row = {"time": self.now().isoformat(timespec="seconds"), "event": kind, **fields}
        with (self.folder / "log.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    def sample(self, raw: dict) -> Path:
        path = self.folder / f"feed-{datetime.now():%Y%m%d-%H%M%S}.json"
        path.write_text(json.dumps(raw, ensure_ascii=False, indent=1), encoding="utf-8")
        return path

    def frame(self, img: np.ndarray, tag: str) -> Path:
        import cv2

        folder = self.folder / "frames"
        folder.mkdir(exist_ok=True)
        path = folder / f"{datetime.now():%Y%m%d-%H%M%S}-{tag}.png"
        ok, buf = cv2.imencode(".png", img)
        if ok:
            buf.tofile(str(path))
        return path


def _thumb(img: np.ndarray, boxes: list[L.Box], cell: int) -> np.ndarray:
    """The title boxes in grey, one value per cell x cell pixels: fine enough that one other character shows."""
    import cv2

    crops = [cv2.cvtColor(img[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY) for x0, y0, x1, y1 in boxes if x1 > x0]
    return np.concatenate([cv2.resize(c, (max(1, c.shape[1] // cell), max(1, c.shape[0] // cell)),
                                      interpolation=cv2.INTER_AREA).ravel() for c in crops]).astype(np.int16)


def _echo(text: str) -> None:
    print(text, flush=True)


class LiveLoop:
    """One step per tick(); every outside dependency (feed, screen, game window, mouse, clock) can be replaced,
    so a whole game can be simulated in tests."""

    def __init__(self, rec, matcher, reader, layout: L.Layout, layout_path: Path, log: GameLog,
                 post=lambda *m: None, echo=_echo, champion: str | None = None, save_frames: bool = False,
                 show_numbers: bool = False, feed=None, grabber=None, window_fn=None, foreground_fn=None,
                 mouse=None, clock=time.monotonic, on_error=None):
        from .session import Session

        self.rec, self.matcher, self.reader = rec, matcher, reader
        self.layout, self.layout_path, self.log = layout, layout_path, log
        self.post, self.echo, self.champion = post, echo, champion
        self.save_frames, self.show_numbers = save_frames, show_numbers
        self.feed, self.grabber, self.mouse, self.clock = feed, grabber, mouse, clock
        self.window_fn, self.foreground_fn = window_fn, foreground_fn
        self.session = Session()
        self.on_error, self.errors = on_error, 0
        self.state = None
        self.last_feed = self.last_detect = self.last_saved = self.last_forced = -1e9
        self.saved = 0
        self.ended = False
        self.started = False
        self.window_at: float | None = None      # when the game's window was first seen
        self.last_thumb = self.last_read = None
        self.last_count = 4          # Mayhem offers four cards (16.24); three-card offers are tried too
        self.shown: tuple | None = None
        self.card: dict | None = None
        self.hidden = True
        self.hidden_at = -1e9
        self.after_until: float | None = None
        self.after_aid: str | None = None      # the augment of the "Picked" panel
        self.card_items: list[str] = []        # the items the offer or "Picked" panel was made for
        self.redraw = False                # relocalize(): paint the offer panel again, without logging it again
        self.reopen_logged: dict[int, int] = {}
        self.shop_on = False
        self.shop_key = None
        self.shop_card: dict | None = None
        self.item_panel = True          # the app's setting: show the item panel while you can buy
        self.card_labels = True         # the app's setting: the tier word on each card
        self.panel: dict | None = None  # what the panel shows
        self.read_ids: tuple | None = None     # the cards read in this tick
        self.labels: list[dict] = []           # the labels that are up
        self.was_dead = False
        self.alive_until = -1e9
        self.state_at = -1e9            # when the game last answered

    # --- pieces of a tick ---
    def _poll_feed(self, now: float) -> None:
        if now - self.last_feed < FEED_S or self.feed is None:
            return
        self.last_feed = now
        from .feed import parse

        raw = self.feed.fetch()
        st = parse(raw, self.rec.static) if raw else None
        if not st:
            return
        new_game = self.session.on_feed(st.game_time, now)
        if new_game or not self.started:
            champions = sorted(st.allies + st.enemies)
            before = None if self.started or self.session.offers else resume.earlier_offers(
                self.log.folder / "log.jsonl", st.champion_id, st.game_mode, champions, st.game_time, self.log.now())
            if before:
                self.session.restore(*before, st.level)
            self.started, self.ended, self.shown = True, False, None
            if new_game:
                self.stop_mouse()
            self.rec.locale_from_champions(st.champion_names)
            sample = self.log.sample(raw).name if self.save_frames else None
            self.log.event("game_start", champion_id=st.champion_id, game_mode=st.game_mode,
                           game_time=round(st.game_time), level=st.level, locale=self.rec.locale,
                           feed_augments=st.augments, sample=sample, champions=champions, resumed=bool(before))
            note = ""
            if before:
                picks = ", ".join(self.rec.display_name(h) for h in self.session.held)
                note = f"; same game as before the restart, picks so far: {picks or 'none seen'}"
            elif self.session.joined_late:
                note = "; started mid-game, so rounds are estimated from your level"
            self.echo(f"Game found: {self.rec.champion_display(st.champion_id)} ({st.game_mode}), "
                      f"client language {self.rec.locale}{note}")
            if not st.champion_id:     # champion names only, nothing about the players
                self.echo(f"Champion not recognized: feed says {st.champion_name!r} ({st.champion_raw!r}).")
                self.log.event("champion_unknown", name=st.champion_name, raw=st.champion_raw)
        if st.champion_id:
            self.rec.prepare(st.champion_id)
        if st.result and not self.ended:
            self.ended = True
            self.stop_mouse()
            self.log.event("game_end", champion_id=st.champion_id, result=st.result, game_time=round(st.game_time),
                           items=st.items, level=st.level, held=list(self.session.held),
                           unknown_picks=self.session.unknown_picks)
            self.echo(f"Game over: {st.result}. Held: "
                      + (", ".join(self.rec.display_name(h) for h in self.session.held) or "none recorded"))
        if self.was_dead and not st.dead and now - self.state_at <= STATE_OLD_S:
            self.alive_until = now + SHOP_AFTER_RESPAWN_S
        self.was_dead = st.dead
        self.state, self.state_at = st, now

    def _read(self, win) -> tuple[tuple | None, list[dict], int]:
        boxes3 = self.layout.boxes(win.width, win.height, 3)
        boxes4 = self.layout.boxes(win.width, win.height, 4)
        region = _union(boxes3 + boxes4)
        img = self.grabber.grab(win, region)
        thumb = _thumb(img, _relative(boxes4 if self.last_count == 4 else boxes3, region), max(1, win.height // 270))
        now = self.clock()
        force = now - self.last_forced >= FORCE_READ_S
        if (not force and self.last_thumb is not None and self.last_read is not None
                and thumb.shape == self.last_thumb.shape and np.abs(thumb - self.last_thumb).max() < SAME_PIXELS):
            return self.last_read
        ids, reads, count = None, [], self.last_count
        order = (boxes4, boxes3) if self.last_count == 4 else (boxes3, boxes4)
        if force:
            self.last_forced = now
        readings = []
        for boxes in order:
            rel = _relative(boxes, region)
            if not force and title_like(img, rel) < MIN_KNOWN:
                continue
            reads = read_cards(img, rel, self.reader, self.matcher)
            readings.append((reads, len(boxes)))
            if offer_ids(reads) and all(r["augment_id"] for r in reads):
                break                        # every card read: no need to try the other count
        ids, reads, n = best_reading(readings)
        if ids:
            count = self.last_count = n
        elif readings:
            reads = readings[0][0]
        self.last_thumb, self.last_read = thumb, (ids, reads, count)
        self._img = img
        return ids, reads, count

    def _clicks(self, win) -> None:
        if self.mouse is None:
            return
        from .mouse import card_at

        cur = self.session.current
        for _, x, y in self.mouse.take():
            if cur is None:
                continue
            idx = card_at(x, y, win, self.layout, len(cur.ids))
            if idx is not None:
                self.session.on_click(idx)
                self.last_thumb = None   # read the titles again, whatever the picture looks like
                self._hide()             # picked (or rerolled: the overlay comes back when the card changes)

    def stop_mouse(self) -> None:
        """The game ended, a new one started or the helper is stopped: no more clicks, and forget those so far (the
        card may change unseen, so what was picked is unknown)."""
        if self.mouse is not None:
            self.mouse.active.clear()
            self.mouse.take()
            if self.session.current:
                self.session.current.clicked = None

    def relocalize(self) -> None:
        """The language setting changed: the panel that is up is drawn again in the new language on the next
        tick (the offer panel, or the item panel)."""
        self.redraw = True
        self.shown, self.shop_key = None, None

    def pause(self) -> None:
        """The helper is stopped: no clicks, no panel, no labels, even if a tick that was running put one up."""
        self.stop_mouse()
        self._hide()

    def _hide(self) -> None:
        if not self.hidden:
            self.post("hide")            # the labels go with the panel
            self.hidden = True
            self.hidden_at = self.clock()
        self.labels = []

    def _show(self, card: dict, win) -> None:
        self.panel, self.hidden = card, False
        self.labels = self._labels(win)
        self.post("show", {**card, "labels": self.labels}, win)

    def _labels(self, win) -> list[dict]:
        """The tier label of each card, with its place on the screen. Only while the offer panel is up, and only
        what this tick read: a card that can't be read now (it is turning over) has no tier."""
        offer, ids = self.session.current, self.read_ids
        if not self.card_labels or self.hidden or self.panel is None or self.panel is not self.card or offer is None:
            return []
        if ids is None or len(ids) != len(offer.ids) or tuple(c["augment_id"] for c in self.card["cards"]) != offer.ids:
            return []                    # nothing read, or the scores are for other cards
        lg, out = self.card.get("lang", i18n.EN), []
        for aid, now, c, box in zip(offer.ids, ids, self.card["cards"],
                                    self.layout.label_boxes(win.width, win.height, len(ids))):
            if box is None:
                continue
            tier = c["tier"] if aid and now and same_card(aid, now) else "not read"
            pick = tier != "not read" and aid == self.card.get("pick")
            out.append({"text": i18n.label_text(tier, pick, lg), "tier": tier, "pick": pick,
                        "box": (win.left + box[0], win.top + box[1], win.left + box[2], win.top + box[3])})
        return out

    def _update_labels(self, win) -> None:
        """Change the labels alone when the panel stays as it is."""
        labels = self._labels(win) if win else []
        if labels != self.labels:
            self.labels = labels
            self.post("labels", labels)

    def _on_offer(self, win, ids, reads, count, now: float) -> None:
        if not self.layout.confirmed:
            self.layout = replace(self.layout, confirmed=True)
            L.save(self.layout, self.layout_path)
        st = self.state
        offer, changed = self.session.on_offer(ids, now, st.level if st else None)
        self.after_until = None
        if offer.reopened > self.reopen_logged.get(id(offer), 0):
            self.reopen_logged[id(offer)] = offer.reopened
            self.log.event("reopened", round=offer.round, offered=list(offer.ids),
                           game_time=round(st.game_time) if st else None)
            self.echo("Same cards again: the offer was hidden, not picked.")
        if self.mouse is not None and not (st and st.result):
            self.mouse.active.set()
        items = self._build_items()
        if not changed and self.shown == offer.ids:
            if self.hidden and now - self.hidden_at <= RESHOW_S:
                return
            if items == self.card_items:
                if self.hidden and self.card:
                    self._show(self.card, win)       # the click wasn't a pick: the offer is still up
                return
            self.redraw = True                       # bought or sold something: new item advice
        if changed and self.labels:
            self.labels = []                                 # not on the new cards while they are scored
            self.post("labels", [])
        quiet, self.redraw = self.redraw and not changed, False     # same offer, new language: don't log again
        self.shown = offer.ids
        self.shop_on, self.shop_key = False, None          # the offer panel replaces the item panel
        cid = self.champion or (st.champion_id if st else None)
        self.card_items, items = items, st.items if st else []
        if self.rec.locale == "en_us" or not st:
            self.rec.detect_locale(reads)
        try:
            card = self.rec.recommend(cid, list(offer.ids), offer.round, items, self.session.held, offer.estimated,
                                      enemies=st.enemy_items if st else None)
        except Exception:                 # still show what was read
            self._error("recommend")
            card = {"champion": "?", "round": offer.round, "cards": [
                {"augment_id": a, "name": self.rec.display_name(a), "score": None, "tier": "no data", "hints": []}
                for a in offer.ids], "best": None, "tie_break": None, "pick": None, "plan": [],
                "reason": i18n.t("no_score", i18n.lang(getattr(self.rec, "locale", None))), "held": [],
                "lang": i18n.lang(getattr(self.rec, "locale", None))}
        card["show_numbers"] = self.show_numbers
        # the card frame is a little wider than its title box
        card["cards_right"] = self.layout.boxes(win.width, win.height, count)[-1][2] + int(0.02 * win.height)
        self.card = card
        self._show(card, win)
        if quiet:
            return
        self.echo(format_text(card))
        self.log.event("offer", champion_id=cid, round=offer.round, round_estimated=offer.estimated,
                       rerolls=offer.rerolls, offered=list(offer.ids), reads=[r["text"] for r in reads],
                       best=card["best"], pick=card["pick"],
                       scores={c["augment_id"]: c["score"] for c in card["cards"] if c["augment_id"]},
                       held=list(self.session.held), items=items, level=st.level if st else None,
                       game_time=round(st.game_time) if st else None)
        if self.save_frames:
            self.log.frame(self._img, "offer")

    def _show_after_pick(self, win, aid: str, now: float) -> None:
        st = self.state
        cid = self.champion or (st.champion_id if st else None)
        self.after_aid, self.card_items = aid, self._build_items()
        try:
            card = self.rec.after_pick(cid, aid, st.items if st else [], enemies=st.enemy_items if st else None)
        except Exception:
            self._error("after_pick")
            card = None
        if not card or not card.get("panel_plan"):
            if self.after_until is not None:             # an update after buying, with nothing left to say
                self.after_until = None
                self._hide()
            return
        card["cards_right"] = (self.card or {}).get("cards_right")
        self._show(card, win)
        self.after_until = self.after_until or now + AFTER_PICK_S
        self.shop_on, self.shop_key = False, None

    def _build_items(self) -> list[str]:
        """The held items that decide the advice: not potions, and whatever slot they are in."""
        items = self.state.items if self.state else []
        return sorted(i for i in items if "Consumable" not in (self.rec.static.items.get(i) or {}).get("tags", []))

    def can_buy(self, now: float) -> bool:
        """ARAM: you can buy only at the start and while dead (and in the fountain right after respawning)."""
        st = self.state
        if st is None or self.ended or st.result or now - self.state_at > STATE_OLD_S:
            return False
        return st.dead or st.game_time < SHOP_START_S or now < self.alive_until

    def _shop(self, win, now: float) -> None:
        """The item panel while you can buy, when no offer or after-pick panel is up."""
        if self.session.current is not None or self.after_until is not None:
            return
        if not self.item_panel or not self.can_buy(now):
            if self.shop_on:
                self._hide()
                self.shop_on, self.shop_key = False, None
            return
        st = self.state
        cid = self.champion or st.champion_id
        bonus = SB.can_buy(self.rec.static, st.game_mode, st.level, st.gold)
        key = (cid, tuple(self._build_items()), tuple(self.session.held),
               tuple((c, tuple(i)) for c, i in st.enemy_items),
               self.rec.locale, self.show_numbers, bonus)
        if key == self.shop_key and not (self.hidden and self.shop_on):
            return
        changed = key != self.shop_key
        self.shop_key = key
        try:
            card = self.rec.shop(cid, list(st.items), list(self.session.held), st.enemy_items, bonus)
        except Exception:
            self._error("shop")
            return
        if not card or not card.get("panel_plan"):
            if self.shop_on:                             # nothing left to buy: not the advice from before
                self._hide()
                self.shop_on = False
            return
        if changed and self.shop_on and not self.hidden and card == self.shop_card:
            return                          # same advice (only the gold changed): no redraw, no second log entry
        self.shop_card = dict(card)
        self._show(card, win)
        self.shop_on = True
        if changed:
            self.echo("Items: " + " | ".join(card.get("plan", [])))
            self.log.event("shop", champion_id=cid, items=list(st.items), held=list(self.session.held),
                           enemies=[c for c, _ in st.enemy_items], plan=card.get("plan", []),
                           game_time=round(st.game_time), dead=st.dead)

    def _on_nothing(self, win, reads, now: float) -> None:
        closed = self.session.on_nothing(now)
        if self.after_until is not None and now >= self.after_until:
            self.after_until = None
            self._hide()
        if self.after_until is not None and not closed and (self.hidden or self._build_items() != self.card_items):
            # back from another window (maybe with a new language setting), or bought something
            self._show_after_pick(win, self.after_aid, now)
        if closed:
            self._hide()
            self.shown = None
            if self.mouse is not None:
                self.mouse.active.clear()
            rec_pick = (self.card or {}).get("pick")
            self.log.event("pick", round=closed.round, offered=list(closed.ids), picked=closed.picked,
                           recommended=rec_pick, followed=(closed.picked == rec_pick) if closed.picked else None)
            self.echo("Picked: " + (self.rec.display_name(closed.picked) if closed.picked else
                                    "not seen (no click on a card was detected)"))
            if closed.picked:
                self._show_after_pick(win, closed.picked, now)
        if not self.layout.confirmed and now - self.last_detect >= DETECT_S:
            self.last_detect = now
            band = self.layout.band(win.width, win.height)
            found = find_titles(self.grabber.grab(win, band), band[:2], win.width, win.height, self.reader,
                                self.matcher)
            if found:
                self.layout = found
                L.save(found, self.layout_path)
                self.last_thumb = None
                self.echo(f"Card titles found and layout saved ({found.source}).")
        try:
            self._shop(win, now)
        except Exception:
            self._error("shop")
        if (self.save_frames and self.saved < MAX_FRAMES and now - self.last_saved >= 5.0
                and sum(len(normalize(r["text"])) >= 2 and r["conf"] >= 0.7 for r in reads) >= 2):
            self.last_saved, self.saved = now, self.saved + 1
            band = self.layout.band(win.width, win.height)
            self.log.frame(self.grabber.grab(win, band), "unmatched")
            self.log.event("unmatched", reads=[(r["text"], r["conf"]) for r in reads],
                           window=[win.width, win.height])

    # --- the step ---
    def _error(self, where: str) -> None:
        import traceback

        self.errors += 1
        if self.on_error:
            self.on_error(where, traceback.format_exc())

    def tick(self) -> float:
        """Returns how long to wait before the next tick."""
        now = self.clock()
        self.rec.show_numbers = self.show_numbers
        try:
            self._poll_feed(now)
        except Exception:                 # a feed problem must not stop the card reading
            self._error("feed")
        self.read_ids = win = None           # if a step fails, the labels go
        try:
            win = self.window_fn()
            if not win or not self.foreground_fn(win):
                self._hide()             # clicks made in the game just before wait in the queue until it is back
                return 1.0 if not win else TICK_S
            if self.window_at is None:
                self.window_at = now if self.feed and resume.recent(self.log.folder / "log.jsonl") else -1e9
            if not self.started and now - self.window_at < FIRST_ANSWER_S:
                return TICK_S            # which game is it? Its earlier offers decide what the cards are
            ids, reads, count = self._read(win)
            self.read_ids = ids
            self._clicks(win)
            if ids:
                self._on_offer(win, ids, reads, count, now)
            else:
                self._on_nothing(win, reads, now)
        except Exception:
            self.read_ids = None
            raise
        finally:
            self._update_labels(win)
        return TICK_S


def _major_minor(version: str) -> tuple[int, ...]:
    try:
        return tuple(int(x) for x in str(version).split(".")[:2])
    except ValueError:
        return ()


def update_reason(data_root: Path, latest_version: str | None = None) -> str | None:
    """Why the statistics should be refreshed before playing, or None if they are current: none yet, a newer
    game patch on Data Dragon than the statistics' patch, or older than STALE_DAYS."""
    from ..show import latest_dir
    from ..sources import read_json
    from ..static import load_static

    am = latest_dir(data_root / "processed" / "arammeta")
    if am is None or load_static(data_root / "static") is None:
        return "no statistics downloaded yet"
    patch = (read_json(am / "manifest.json") or {}).get("patch", "")
    if latest_version is None:
        try:
            import requests

            latest_version = requests.get("https://ddragon.leagueoflegends.com/api/versions.json",
                                          timeout=5).json()[0]
        except Exception:
            latest_version = None
    if latest_version and _major_minor(latest_version) > _major_minor(patch):
        return f"game patch {'.'.join(map(str, _major_minor(latest_version)))} is out; statistics are for {patch}"
    try:
        age = (time.time() - (am / "manifest.json").stat().st_mtime) / 86400
    except OSError:
        return None
    if age > STALE_DAYS:
        return f"statistics are {age:.0f} days old"
    return None


def data_age_note(rec) -> str | None:
    """A hint when the statistics are behind (checked without downloading anything big)."""
    reason = update_reason(rec.data_root)
    if reason:
        return (f"Note: {reason}. Run `uv run python -m hexplan live --update` (or `hexplan refresh`) to refresh, "
                "a few minutes.")
    return None


def error_logger(live_dir: Path, echo=_echo):
    """on_error callback: the traceback to data/live/errors.log, a short note at most once a minute."""
    last = [-1e9]

    def on_error(where: str, trace: str) -> None:
        live_dir.mkdir(parents=True, exist_ok=True)
        with (live_dir / "errors.log").open("a", encoding="utf-8") as f:
            f.write(f"{datetime.now().isoformat(timespec='seconds')} [{where}]\n{trace}\n")
        if time.monotonic() - last[0] > 60:
            echo(f"hexplan live: an error was logged to {live_dir / 'errors.log'}; continuing.")
            last[0] = time.monotonic()

    return on_error


def build_loop(data_root: Path, post, echo=_echo, champion: str | None = None, save_frames: bool = False,
               show_numbers: bool = False, mouse=None, on_error=None) -> LiveLoop:
    """The live loop wired to the real game: feed, screen, game window, mouse. Loads the statistics (a few
    seconds)."""
    from .capture import Grabber, game_window, is_foreground
    from .engine import Recommender
    from .feed import Feed
    from .ocr import Reader

    rec = Recommender(data_root)
    from . import icons

    threading.Thread(target=icons.prefetch, args=(data_root, rec.static), name="hexplan-icons", daemon=True).start()
    matcher = AugmentMatcher(rec.mayhem_names(), rec.rarities())
    reader = Reader()
    live_dir = data_root / "live"
    layout_path = live_dir / "layout.json"
    echo(f"hexplan live: patch {rec.patch} statistics, {len(rec.mayhem_ids())} Mayhem augments. Waiting for a "
         "game (borderless or windowed).")
    note = data_age_note(rec)
    if note:
        echo(note)
    return LiveLoop(rec, matcher, reader, L.load(layout_path), layout_path, GameLog(live_dir), post=post, echo=echo,
                    champion=champion, save_frames=save_frames, show_numbers=show_numbers, feed=Feed(),
                    grabber=Grabber(), window_fn=game_window, foreground_fn=is_foreground, mouse=mouse,
                    on_error=on_error or error_logger(live_dir, echo))


def run_loop(loop: LiveLoop, stop: threading.Event, paused=lambda: False) -> None:
    """Tick until stop is set; one bad frame must not end the helper. While paused() (the app's Stop), no ticks:
    no screen reading and no panels."""
    while not stop.is_set():
        if paused():
            loop.pause()             # here too: a tick that was running when Stop was pressed may have shown a panel
            stop.wait(0.5)
            continue
        try:
            wait = loop.tick()
        except Exception:
            import traceback

            if loop.on_error:
                loop.on_error("tick", traceback.format_exc())
            wait = 1.0
        stop.wait(wait)


def run(data_root: Path, overlay: bool = True, champion: str | None = None, save_frames: bool = False,
        show_numbers: bool = False, echo=_echo) -> int:
    from .capture import dpi_aware
    from .mouse import MouseWatcher

    dpi_aware()
    stop = threading.Event()
    ui = None
    if overlay:
        from .overlay import Overlay

        ui = Overlay()
    post = (lambda *m: ui.post(*m)) if ui else (lambda *m: None)
    mouse = MouseWatcher()
    loop = build_loop(data_root, post, echo, champion=champion, save_frames=save_frames, show_numbers=show_numbers,
                      mouse=mouse)
    echo("Ctrl+C to stop.")
    t = threading.Thread(target=run_loop, args=(loop, stop), name="hexplan-live", daemon=True)
    t.start()
    try:
        if ui:
            ui.run(should_stop=stop.is_set)
        else:
            while t.is_alive():
                t.join(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        mouse.stop()
    return 0


def _imread(path: Path) -> np.ndarray | None:
    import cv2

    try:
        data = np.fromfile(str(path), dtype=np.uint8)
    except OSError:
        return None
    return cv2.imdecode(data, cv2.IMREAD_COLOR) if data.size else None


def read_images(paths: list[Path], data_root: Path, champion: str | None = None, rnd: int | None = None,
                items: list[str] | None = None, save_layout: bool = True, echo=print) -> int:
    """Run recognition on screenshots of the game window (or the whole screen with the game borderless)."""
    from .engine import Recommender, format_text
    from .ocr import Reader
    from ..recommend import resolve_item
    from ..show import find_champion

    rec = Recommender(data_root)
    matcher = AugmentMatcher(rec.mayhem_names(), rec.rarities())
    reader = Reader()
    layout_path = data_root / "live" / "layout.json"
    layout = L.load(layout_path)
    cid = find_champion(rec.static, champion) if champion else None
    if champion and not cid:
        echo(f"Unknown champion {champion!r}")
        return 2
    item_ids = [i for i in (resolve_item(rec.static, q) for q in items or []) if i]
    failed = 0
    for path in paths:
        frame = _imread(path)
        if frame is None:
            echo(f"{path}: can't read this image")
            failed += 1
            continue
        h, w = frame.shape[:2]
        ids, reads, count = read_frame(frame, layout, reader, matcher)
        how = f"known boxes ({layout.source})"
        if not ids:
            band = layout.band(w, h)
            found = find_titles(frame[band[1]:band[3], band[0]:band[2]], band[:2], w, h, reader, matcher)
            if found:
                layout, how = found, f"full detection, {found.source}"
                ids, reads, count = read_frame(frame, layout, reader, matcher)
                if ids and save_layout:
                    L.save(layout, layout_path)
                    how += f"; saved to {layout_path}"
        echo(f"== {path.name} ({w}x{h}): read with {how}")
        for pos, r in zip(("card 1", "card 2", "card 3", "card 4"), reads):
            name = " / ".join(rec.static.augments.get(a, {}).get("name", "-") for a in split_ids(r["augment_id"] or ""))
            echo(f"  {pos:<6} read {r['text']!r} (ocr {r['conf']:.2f}) -> {name} (similarity {r['similarity']:.0f})")
        if not ids:
            echo("  No augment offer recognised in this image.")
            failed += 1
            continue
        rec.detect_locale(reads)
        echo(format_text(rec.recommend(cid, list(ids), rnd, item_ids)))
    return 1 if failed and failed == len(paths) else 0
