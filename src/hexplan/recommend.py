"""`hexplan recommend`: rank offered augments, then the plan that goes with the pick."""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

from .item_groups import BOUGHT_AS, can_add, held_names, is_held, slots_full, with_finished
from .model import TIE_PP, Model, score_offers, tier
from .show import latest_dir
from .sources import read_csv, read_json
from .sources.arammeta import credit
from .static import StaticData, is_core_item

WEAPON_OF_DESTINY = "3081"


def _norm(s: str) -> str:
    """Letters and digits of any language, lower case."""
    return re.sub(r"[\W_]", "", s.lower())


def _by_name(q: str, english: dict[str, str], local: list[dict[str, str]]) -> list[str]:
    """The ids named `q`, by letters and digits only, else those whose name starts with it. English names win; the
    client's other languages count together. There one name can mean different things (exact spelling may tell them
    apart): then no hit, better unknown than the wrong one."""
    key = _norm(q)
    if not key:                  # "???" is an augment's name: without letters, only the exact name counts
        return list(dict.fromkeys(i for t in (english, *local) for i, n in t.items() if n and n == q))
    for same in (str.__eq__, str.startswith):
        hits = [i for i, n in english.items() if same(_norm(n or ""), key)]
        if hits:
            return hits
        found = [(i, n) for t in local for i, n in t.items() if same(_norm(n or ""), key)]
        for hits in ({i for i, _ in found}, {i for i, n in found if n == q}):
            kinds = {re.sub(r"^the ", "", english.get(i, "").lower()) for i in hits}         # "The Black Cleaver"
            if hits and (len(kinds) == 1 or len({i[-4:] for i in hits}) == 1):    # 226675: a mode's copy of 6675
                return list(hits)
        if found:
            return []
    return []


def resolve_augment(static: StaticData, query: str, prefer: set[str]) -> str | None:
    """Id or name (English, or as in a Chinese client). Arena and Mayhem share some names, so ids with data for this
    champion win."""
    q = query.strip()
    if q.isdigit():
        return q
    english = {aid: a["name"] for aid, a in static.augments.items()}
    hits = _by_name(q, english, list((static.augment_names or {}).values()))
    return min([h for h in hits if h in prefer] or hits, key=int, default=None)


def upgrade_items(static: StaticData, augment_id: str) -> tuple[str, list[str]]:
    """'Upgrade X' augments -> (X as named, the completed items it upgrades), most expensive first:
    'Upgrade Zhonya's' -> Zhonya's Hourglass; 'Upgrade Collector' -> The Collector; a component ('Upgrade Sheen')
    -> the completed items built from it (Spellblade items); an item effect ('Upgrade Immolate') -> the completed
    items whose description names it. The explicit augment -> item links in the names."""
    name = (static.augments.get(augment_id) or {}).get("name", "")
    if not name.lower().startswith("upgrade "):
        return "", []
    label = name[len("upgrade "):]
    target = _norm(label)
    base = {iid: it for iid, it in static.items.items() if len(iid) <= 4}       # not the mode-specific copies
    done = lambda iid: base.get(iid, {}).get("total", 0) >= 2000
    key = lambda it: _norm(re.sub(r"^the\s+", "", it["name"], flags=re.I))
    hits = [iid for iid, it in base.items() if key(it).startswith(target) and done(iid)]
    if not hits:
        parts = [iid for iid, it in base.items() if key(it).startswith(target)]
        hits = sorted({i for p in parts for i in base[p].get("into", []) if done(i)})
    if not hits:
        word = re.compile(r"\b" + re.escape(label) + r"\b", re.I)
        hits = [iid for iid, it in base.items() if done(iid) and word.search(it.get("desc", ""))]
    return label, sorted(hits, key=lambda i: -base[i]["total"])


def upgrade_item(static: StaticData, augment_id: str) -> str | None:
    """The single item an 'Upgrade X' augment upgrades, when there is exactly one kind (see upgrade_items)."""
    _, hits = upgrade_items(static, augment_id)
    return hits[0] if hits else None


def quest_items(static: StaticData, augment_id: str) -> list[str]:
    """Quest augments name the items they need: 'Requirement: Possess Rabadon's Deathcap and Zhonya's Hourglass.'"""
    desc = (static.augments.get(augment_id) or {}).get("desc", "")
    m = re.search(r"Requirement:\s*(.*?)(?:Reward:|$)", desc)
    if not m:
        return []
    text = _norm(m.group(1))
    hits = []
    for iid, it in static.items.items():
        n = _norm(it["name"])
        if len(n) >= 5 and n in text and it.get("purchasable") and len(iid) <= 4 and it["total"] >= 2000:
            hits.append((text.index(n), iid))
    return [iid for _, iid in sorted(hits)]


def _next_options(static: StaticData, rows: list[dict], owned: set[str], skip: set[str] | None = None) -> list[dict]:
    """The group's next-item options that can be bought next to the `owned` items (and are not in `skip`), best lower
    confidence bound first (well-sampled ones only, unless none are)."""
    rows = [o for o in rows if o["option_item"] not in owned and o["option_item"] not in (skip or ())
            and can_add(static, [o["option_item"]], owned)]
    solid = [o for o in rows if float(o["option_games"] or 0) >= 1000]
    lcb = lambda o: float(o["option_lcb"]) if o["option_lcb"] not in ("", None) else -1.0   # 0.0 is a value
    return sorted(solid or rows, key=lambda o: -lcb(o))


def _two(static: StaticData, options: list[dict]) -> list[dict]:
    """The first option and the next one that doesn't exclude it."""
    return options[:1] + [o for o in options[1:]
                          if can_add(static, [o["option_item"]], [options[0]["option_item"]])][:1]


# Tags that decide a build. Health, sustain, crowd control, haste etc. come with almost every build, so they would
# move the advice on noise.
BUILD_TAGS = frozenset({"ap", "ad", "attack_speed", "crit", "on_hit", "pen", "resists", "mana", "dot"})
AUG_GROUP_MARGIN = 0.15     # a group must fit the augment this much better than the default one to replace it
AUG_GROUP_MIN_SHARE = 0.15  # ... and be played at least this share as often as the most played one
AUG_BUILD_LIMIT = 2.0       # points, as shown: an augment's text may put a build first that wins this much less
HELD_RATIO = 2.0            # an item belongs to the build in which it is taken at least this much more often ...
HELD_MIN_PICK = 0.02        # ... and by at least this share of its players
POPULAR_GAP = 0.02          # warn about the most played group when it wins this much less than the one shown first


def _f(x, default: float = 0.0) -> float:
    return float(x) if x not in ("", None) else default


def ranked_groups(groups: dict[str, list[dict]]) -> list[list[dict]]:
    """Item groups best first: the well-played ones (at least AUG_GROUP_MIN_SHARE of the most played group's
    games) by lift, then the rest by games. Not by games alone: a champion's most played build is sometimes
    clearly worse (Ashe's AP build wins about 6.6 points less than crit Ashe in 16.24)."""
    rs = list(groups.values())
    if not rs:
        return []
    games = lambda r: _f(r[0]["group_games"])
    most = max(games(r) for r in rs)
    solid = [r for r in rs if games(r) >= AUG_GROUP_MIN_SHARE * most]
    rest = [r for r in rs if r not in solid]
    return (sorted(solid, key=lambda r: (-_f(r[0].get("group_lift")), -games(r)))
            + sorted(rest, key=lambda r: -games(r)))


def group_profile(static: StaticData, rows: list[dict]) -> dict[str, float]:
    """Mechanics tags of an item group: its core items plus its next-item options weighted by how often each
    is taken."""
    from . import features as F

    return F.build_profile(static, build_items(rows))


def augment_group(groups: dict[str, list[dict]], static: StaticData, aug: dict[str, float] | None) -> str | None:
    """The item group (key) that fits the augment's mechanics clearly better than the champion's most played
    group, or None. A text-based match (augment description and Riot augment groups vs item stats), not measured
    augment x item results: public data has none."""
    from . import features as F

    aug = {t: w for t, w in (aug or {}).items() if t in BUILD_TAGS}
    if not aug or len(groups) < 2:
        return None
    games = {k: float(rs[0]["group_games"] or 0) for k, rs in groups.items()}
    first = ranked_groups(groups)[0]
    top = next(k for k, rs in groups.items() if rs is first)
    profiles = {k: group_profile(static, rs) for k, rs in groups.items()}
    mean = F.centre(profiles)
    fits = {k: F.fit(aug, p, mean) for k, p in profiles.items() if games[k] >= AUG_GROUP_MIN_SHARE * games[top]}
    best = max(fits, key=fits.get)
    return best if best != top and fits[best] - fits[top] >= AUG_GROUP_MARGIN else None


def build_gap(best: list[dict], rows: list[dict]) -> float:
    """How many win-rate points `rows` wins less than `best`, to the decimal the panel shows. An average over all
    augments (nobody publishes builds per augment), and a point estimate: the data gives no range for builds, and
    from their game counts it is typically good to about +-0.7 points."""
    return round((_f(best[0].get("group_lift")) - _f(rows[0].get("group_lift"))) * 100, 1)


def holds_build(best: list[dict], rows: list[dict], held: set[str]) -> bool:
    """Has the player started the `best` build rather than `rows`? One item that clearly belongs to it is enough (a
    finished item is a fifth of a build, and a held core item already means "finish the core"), unless they hold
    more items of the other one."""
    a, b = build_items(best), build_items(rows)
    count = lambda x, y: sum(x.get(i, 0.0) >= max(HELD_MIN_PICK, HELD_RATIO * y.get(i, 0.0)) for i in held)
    n_best, n_rows = count(a, b), count(b, a)
    return n_best > 0 and n_best >= n_rows


def _other_items(groups: dict[str, list[dict]], static: StaticData, have: set[str], avoid: set[str] | None,
                 usual: list[dict]) -> list[dict]:
    """No item left in the builds that were started, and slots are: the best next items of the champion's other builds,
    else its usual items by win rate. Only items that win more than average, and that suit the held ones: no AP next to
    AD items (or the other way round), and only tank items next to tank items."""
    from .matchup import damage_kind, is_tank_item

    ad, ap = (sum(damage_kind(static, i)[k] for i in have) for k in (0, 1))
    wrong = (0.0, 1.0) if ad > ap else (1.0, 0.0) if ap > ad else None

    def suits(iid: str, lift) -> bool:
        if _f(lift) <= 0:
            return False
        return is_tank_item(static, iid) if ad == ap == 0 else damage_kind(static, iid) != wrong

    best: dict[str, dict] = {}
    for o in _next_options(static, [o for rows in groups.values() for o in rows], have, avoid):
        best.setdefault(o["option_item"], o)
    found = [o for o in best.values() if suits(o["option_item"], o["option_lift"])]
    if not found:
        rows = [{"option_item": r["items"], "option_lift": _f(r["lift"])} for r in usual
                if r["kind"] == "item" and _f(r["pick"]) >= HELD_MIN_PICK and is_core_item(static.items.get(r["items"]))
                and r["items"] not in have and r["items"] not in (avoid or ()) and can_add(static, [r["items"]], have)
                and suits(r["items"], r["lift"])]
        found = sorted(rows, key=lambda o: -o["option_lift"])
    return _two(static, found)


def item_lines(groups: dict[str, list[dict]], static: StaticData, owned: list[str] | None = None,
               aug: dict[str, float] | None = None, avoid: set[str] | None = None,
               usual: list[dict] | None = None) -> list[str]:
    """Item advice from arammeta's item groups (a core pair and the best next items after it). With the items
    owned: the group whose core you hold -> the next item you don't have yet; a core you half hold -> finish it,
    unless it is more than AUG_BUILD_LIMIT weaker than the best one and you hold as many items of that.
    With the augment's mechanics tags (`aug`) and no build started yet: the group that fits the augment, if one
    clearly does; when it wins more than AUG_BUILD_LIMIT less than the best one, it comes second as an alternative;
    with a core held, a next item that shares the augment's tags is moved first.
    An item you hold is never named as one to buy. With nothing left in it, the champion's other good items follow
    (`usual`: its rows of champion_items.csv); with six finished items there is nothing to say."""
    from . import features as F

    name = static.item_name
    pp = lambda o: f"{name(o['option_item'])} ({float(o['option_lift']) * 100:+.1f})"
    ranked = ranked_groups(groups)
    if slots_full(static, owned or []):
        return []
    have = with_finished(static, set(owned or []), {i for rows in groups.values() for i in build_items(rows)}
                         | {r["items"] for r in usual or [] if r["kind"] == "item"})
    names = {name(i) for i in owned or []}
    as_held = lambda i: BOUGHT_AS[name(i)] if name(i) not in names and BOUGHT_AS.get(name(i)) in names else name(i)
    build_tags = set(aug or {}) & BUILD_TAGS
    fits_aug = lambda o: bool(build_tags & set(F.item_profile(static, o["option_item"])))
    core_of = lambda rows: [i for i in rows[0]["core"].split("+") if i]
    to_buy = lambda rows: " + ".join(name(i) for i in core_of(rows) if i not in have)

    def then(rows: list[dict], items: set[str]) -> str:
        nxt = _two(static, _next_options(static, rows, items, avoid))
        return ", then " + " or ".join(pp(o) for o in nxt) if nxt else ""

    if have:
        complete = False
        for rows in ranked:
            core = core_of(rows)
            if core and set(core) <= have:
                complete = True
                nxt = _next_options(static, rows, have, avoid)
                if nxt:
                    first = next((o for o in nxt[:3] if fits_aug(o)), None)
                    if first is not None and first is not nxt[0]:
                        nxt = _two(static, [first] + [o for o in nxt if o is not first])
                        return [f"Next item for this augment ({rows[0]['group_name']}, you have "
                                f"{' + '.join(as_held(i) for i in core)}): " + " or ".join(pp(o) for o in nxt)]
                    return [f"Next item ({rows[0]['group_name']}, you have {' + '.join(as_held(i) for i in core)}): "
                            + " or ".join(pp(o) for o in _two(static, nxt))]
        for rows in ranked:
            core = core_of(rows)
            missing = [i for i in core if i not in have]
            left = (not complete and build_gap(ranked[0], rows) > AUG_BUILD_LIMIT
                    and can_add(static, core_of(ranked[0]), have) and holds_build(ranked[0], rows, have))
            if missing and len(missing) < len(core) and can_add(static, missing, have) and not left:
                return [f"Finish the core ({rows[0]['group_name']}): {' + '.join(name(i) for i in missing)}"
                        + then(rows, have | set(core))]
        fit = {k: rows for k, rows in groups.items() if can_add(static, core_of(rows), have)}
        if complete or groups and not fit:                  # done, or what is held rules out every known core
            nxt = _other_items(groups, static, have, avoid, usual or [])
            return ["Next item (other good items): " + " or ".join(pp(o) for o in nxt)] if nxt else []
        groups, ranked = fit, ranked_groups(fit)
    lines = []
    key = augment_group(groups, static, aug)
    if key and holds_build(ranked[0], groups[key], have):
        key = None
    if key:
        g, gap = groups[key][0], build_gap(ranked[0], groups[key])
        alternative = gap > AUG_BUILD_LIMIT
        head = (f"Alternative for this augment ({g['group_name']}, {gap:.1f} points weaker on average)" if alternative
                else f"Items for this augment ({g['group_name']})")
        lines.append(f"{head}: {to_buy(groups[key])}"
                     + then(groups[key], have | set(core_of(groups[key]))))
        ranked = [rs for rs in ranked if rs is not groups[key]]
    shown = ranked[:2 - len(lines)]
    for rows in shown:
        g = rows[0]
        lines.append(f"Items ({g['group_name']}): {to_buy(rows)}"
                     + then(rows, have | set(core_of(rows))))
    if key and alternative:
        lines.reverse()                    # the best build first
    popular = max(groups.values(), key=lambda rs: _f(rs[0]["group_games"])) if groups else None
    if shown and popular is not None and popular not in shown and (key is None or popular is not groups[key]):
        gap = _f(shown[0][0].get("group_lift")) - _f(popular[0].get("group_lift"))
        if gap >= POPULAR_GAP and not have & set(core_of(popular)):          # started: too late for a warning
            g = popular[0]
            core = " + ".join(name(i) for i in g["core"].split("+") if i)
            lines.append(f"Popular but weaker ({g['group_name']}): {core}, wins {gap * 100:.1f} pp less than "
                         f"the first build")
    return lines


@lru_cache(maxsize=64)
def _rows_cached(path: str, mtime: float, cid: str, field: str) -> tuple[dict, ...]:
    return tuple(r for r in read_csv(Path(path)) if r.get(field) == cid)


def champion_rows(path: Path, cid: str, field: str = "champion_id") -> list[dict]:
    """The rows of a processed CSV for one champion, cached until the file changes."""
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return []
    return list(_rows_cached(str(path), mtime, cid, field))


def build_items(rows: list[dict]) -> dict[str, float]:
    """An item group as item -> weight: its core items, plus its next-item options weighted by how often each
    is taken."""
    items = {i: 1.0 for i in rows[0]["core"].split("+") if i}
    for o in rows:
        items[o["option_item"]] = items.get(o["option_item"], 0.0) + _f(o.get("option_pick", ""))
    return items


@lru_cache(maxsize=4)
def _usual_cached(path: str, mtime: float) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = {}
    for r in read_csv(Path(path)):
        if r["kind"] == "item" and r["pick"] not in ("", None):
            out.setdefault(r["champion_id"], {})[r["items"]] = float(r["pick"])
    return out


def usual_items(am: Path) -> dict[str, dict[str, float]]:
    """Champion -> its items in the data -> pick rate (all champions)."""
    path = am / "champion_items.csv"
    try:
        return _usual_cached(str(path), path.stat().st_mtime)
    except OSError:
        return {}


def matchup_advice(cid: str, static: StaticData, am: Path, groups: dict[str, list[dict]],
                   enemies: list[tuple[str, list[str]]] | None, owned: list[str] | None
                   ) -> tuple[list[str], set[str]]:
    """(matchup lines, items to leave out of the item advice) for this enemy team."""
    from . import matchup as MU

    if not enemies or not am:
        return [], set()
    usual = usual_items(am)
    m = MU.matchup(static, enemies, usual)
    ranked = ranked_groups(groups)
    build = build_items(ranked[0]) if ranked else None
    seen = {i for items in usual.values() for i in items}
    return MU.lines(static, cid, m, usual.get(cid, {}), owned, build, seen), MU.avoid_items(static, m)


def plan(cid: str, augment_id: str, static: StaticData, data_root: Path, model: Model,
         owned: list[str] | None = None, aug: dict[str, float] | None = None,
         enemies: list[tuple[str, list[str]]] | None = None) -> list[str]:
    """aug: the augment's mechanics tags (features.Features.aug), to fit the item advice to it. enemies:
    (champion id, items held) of the enemy team, for the matchup lines."""
    lines = []
    am = latest_dir(data_root / "processed" / "arammeta")
    items = champion_rows(am / "champion_items.csv", cid) if am else []
    label, ups = upgrade_items(static, augment_id)
    names, full = held_names(static, owned or []), slots_full(static, owned or [])
    there = held_names(static, owned or [], spent=False)
    held_ups = [i for i in ups if is_held(static, i, there)]
    if any(is_held(static, i, names) for i in ups) and not held_ups:
        pass                                                # its quest took the item: nothing to build, nothing held
    elif held_ups:
        what = static.item_name(ups[0]) if len(ups) == 1 else label
        lines.append(f"- This augment upgrades {what}: you have {static.item_name(held_ups[0])}.")
    elif ups and full:
        lines.append(f"- This augment upgrades {static.item_name(ups[0]) if len(ups) == 1 else label}: your slots are "
                     "full without it.")
    elif ups:
        rows = sorted((r for r in items if r["kind"] == "item" and r["items"] in ups),
                      key=lambda r: -float(r["pick"] or 0))
        fits = [r for r in rows if can_add(static, [r["items"]], owned or [])]
        what = static.item_name(ups[0]) if len(ups) == 1 else label
        if fits:
            r = fits[0]
            other = next((o["items"] for o in fits[1:] if o["items"] != r["items"]
                          and can_add(static, [o["items"]], [r["items"]])), None)
            alt = f" (or {static.item_name(other)})" if other else ""
            lines.append(f"- This augment upgrades {what}: build {static.item_name(r['items'])}{alt}, in "
                         f"{float(r['pick']) * 100:.0f}% of this champion's games, lift "
                         f"{float(r['lift']) * 100:+.1f} pp.")
        elif not rows:
            which = f" ({', '.join(static.item_name(i) for i in ups[:3])})" if len(ups) > 1 else ""
            lines.append(f"- This augment upgrades {what}, which is not among this champion's usual items{which}: "
                         "only take it if you plan to build it.")
    for iid in quest_items(static, augment_id):
        if is_held(static, iid, names):
            if is_held(static, iid, there):
                lines.append(f"- Quest requirement: you have {static.item_name(iid)}.")
            continue
        if full:
            lines.append(f"- Quest requirement: {static.item_name(iid)}; your slots are full without it.")
            continue
        row = next((r for r in items if r["kind"] == "item" and r["items"] == iid), None)
        seen = f" (in {float(row['pick']) * 100:.0f}% of this champion's games)" if row else \
            " (not among this champion's usual items)"
        lines.append(f"- Quest requirement: build {static.item_name(iid)}{seen}.")
    if augment_id == WEAPON_OF_DESTINY:
        d = model.champions.get(cid, {})
        if d.get("destiny_item") and not full and not is_held(static, d["destiny_item"], names):
            lines.append(f"- Weapon of Destiny: best first pick {static.item_name(d['destiny_item'])} "
                         f"(lift {(d.get('destiny_lift') or 0) * 100:+.1f} pp).")
    groups: dict[str, list[dict]] = {}
    if am:
        for r in champion_rows(am / "item_groups.csv", cid):
            groups.setdefault(r["group"], []).append(r)
    mu_lines, avoid = matchup_advice(cid, static, am, groups, enemies, owned)
    builds = item_lines(groups, static, owned, aug, avoid, items)
    shown = " ".join(builds[:1] + [ln for ln in builds[1:] if ln.startswith("Alternative ")])      # as in the panel
    against = {i for rows in groups.values() for i in build_items(rows)} & avoid        # ids: names are not unique
    if any(static.item_name(i) in shown for i in against):
        from .matchup import soften

        mu_lines = soften(mu_lines)
    lines += ["- " + ln for ln in builds + mu_lines]
    tc = latest_dir(data_root / "processed" / "tencent")
    if tc:
        orders = champion_rows(tc / "skill_orders.csv", cid)
        seqs = {r["max_order"]: r["sequence"] for r in champion_rows(tc / "skill_sequences.csv", cid)
                if r["rank"] == "1"}
        if orders:
            o = max(orders, key=lambda r: float(r["games"] or 0))
            lines.append(f"- Skills: max {o['max_order']} (most played, {float(o['win']) * 100:.1f}% over "
                         f"{o['games']} games, CN server); usual order {seqs.get(o['max_order'], '?')}")
    lines.append("- Not in public data: measured results of items or skill order with this specific augment (the "
                 "item links above are explicit; \"for this augment\" is a match of its text with item stats, and how "
                 "much weaker an alternative is, is an average over all augments)"
                 + (", or against this enemy team (the enemy lines are rules)." if mu_lines else "."))
    return lines


def resolve_item(static: StaticData, query: str) -> str | None:
    q = query.strip()
    if q.isdigit():
        return q if q in static.items else None
    shop = {iid: it["name"] for iid, it in static.items.items() if it.get("purchasable")}
    local = [{iid: n for iid, n in names.items() if iid in shop} for names in (static.item_names or {}).values()]
    hits = _by_name(q, shop, local)
    return sorted(hits, key=lambda i: (len(i), int(i)))[0] if hits else None


def _context(cid: str, model: Model, static: StaticData, am: Path, feats=None):
    """Category features and, if `hexplan analyze` saved one, the tested prior for this champion's cells. The features
    cover all champions (about 10 MB): pass the `feats` of an earlier call to use them again."""
    from .category import CategoryData, Features, prior
    from .pipeline import CATEGORY_FILE

    if feats is None:
        cat = CategoryData.load(am)
        if not cat.pools:
            return None, None
        feats = Features(model, static, cat)
    try:
        cfg = read_json(am / CATEGORY_FILE)
    except (OSError, ValueError):        # not written yet, or broken: the next refresh writes it again
        cfg = None
    if cfg:
        pri = {(c, a): prior(feats, c, a, cfg["beta"]) for (c, a) in model.stats if c == cid}
        model.set_prior(pri, cfg["k"], f"{cfg['name']} prior, tested against patch {cfg['tested_against']}")
    return feats, cfg


def fit_score(feats, static: StaticData, cid: str, aid: str, planned: dict[str, float] | None) -> float:
    """Mechanics fit of the augment with the champion's kit and the build (planned, else the usual items). Used only
    to break near ties."""
    from . import features as F

    aug = feats.aug.get(aid) or {}
    build = F.build_profile(static, planned) if planned else feats.build.get(cid, {})
    return F.fit(aug, feats.kit.get(cid, {}), feats.kit_mean) + F.fit(aug, build, feats.build_mean)


def render(cid: str, offered_q: list[str], rnd: int | None, static: StaticData, data_root: Path,
           items: list[str] | None = None, held: list[str] | None = None,
           enemies: list[tuple[str, list[str]]] | None = None) -> str:
    from . import features as F
    from .category import mechanics_note
    from .sources.arammayhem import ATTRIBUTION as AM_ATTRIBUTION, load_combos

    am = latest_dir(data_root / "processed" / "arammeta")
    if not am:
        return "No arammeta data: run `python -m hexplan fetch arammeta` first.\n"
    model = Model.load(am)
    man = read_json(am / "manifest.json")
    have = {aid for (c, aid) in model.stats if c == cid}
    lines = []
    offered, held_ids, item_ids = [], [], {}
    for q in offered_q:
        aid = resolve_augment(static, q, have)
        (offered.append(aid) if aid else lines.append(f"(unknown augment {q!r}, or a name of several: use the id)"))
    for q in held or []:
        aid = resolve_augment(static, q, have)
        (held_ids.append(aid) if aid else
         lines.append(f"(unknown held augment {q!r}, or a name of several: use the id)"))
    for q in items or []:
        iid = resolve_item(static, q)
        if iid:
            item_ids[iid] = 1.0
        else:
            lines.append(f"(unknown item {q!r}, or a name of several: use the id)")
    feats, cfg = _context(cid, model, static, am)
    planned = (F.planned_build(item_ids, feats.cat.usual_items.get(cid, {})) if feats and item_ids else None)
    combos = [c for c in load_combos(latest_dir(data_root / "processed" / "arammayhem")) if c["champion_id"] == cid]
    res = score_offers(model, cid, offered, rnd)
    name = lambda a: static.augment_name(a)
    short = lambda a: name(a).split(" (")[0]
    head = (f"# {static.champion_name(cid)}" + (f", round {rnd}" if rnd else "")
            + f"  (TW server, patch {man['patch']}; {credit(static, cid)})")
    out = [head, *lines]
    if item_ids:
        out.append("Items: " + ", ".join(static.item_name(i) for i in item_ids))
    if held_ids:
        out.append("Held augments: " + ", ".join(short(a) for a in held_ids))
    out.append("")
    order = sorted(res["results"], key=lambda r: -(r["score"] if r["score"] is not None else -1e9))
    fits = {}
    for r in order:
        aid = r["augment_id"]
        out.append(f"{r['verdict'].upper():<7} {name(aid)}: {tier(r['score'])}")
        out += [f"        {why}" for why in r["reasons"]]
        if feats:
            if r["score"] is None and aid in feats._sum:
                out.append(f"        on other champions: {tier(feats.aug_mean(aid, cid) * 100)} on average")
            note = mechanics_note(feats, cid, aid, planned)
            if note:
                out.append(f"        fits {note}")
            aug = feats.aug.get(aid) or {}
            fits[aid] = fit_score(feats, static, cid, aid, planned)
            if planned and cfg and "items" in cfg["beta"] and aid in feats.aug:
                dx = feats.x(cid, aid, planned)["items"] - feats.x(cid, aid)["items"]
                adj = 100 * cfg["beta"]["items"] * dx
                if abs(adj) >= TIE_PP:
                    effect = "better" if adj > 0 else "worse"
                    out.append(f"        with your items: {effect} (assumption: the across-champion link between item "
                               "style and augment value also holds within a game)")
            for h in held_ids:
                both = F.shared(aug, feats.aug.get(h) or {})
                if both:
                    out.append(f"        with {short(h)}: both use {', '.join(both)} (hypothesis from the "
                               "descriptions, not measured)")
        for c in combos:
            if aid in c["augment_ids"] and (len(c["augment_ids"]) == 1 or set(held_ids) & set(c["augment_ids"])):
                others = [short(a) for a in c["augment_ids"] if a != aid]
                tag = "/".join(c["types"]) or "listed"
                out.append(f"        curated combo ({tag}){' with ' + ' + '.join(others) if others else ''}: "
                           "editorial, not measured")
    if res["best"]:
        out.append("")
        advice = res["advice"]
        for aid in [res["best"], *res.get("ties", [])]:
            advice = advice.replace(aid, short(aid))
        out.append(advice[0].upper() + advice[1:])
        if res.get("ties") and fits:
            tied = [res["best"], *res["ties"]]
            pick = max(tied, key=lambda a: fits.get(a, 0.0))
            out.append(f"Tie-break by mechanics fit with the champion and {'your' if item_ids else 'its usual'} "
                       f"items: {short(pick)}")
        out.append("")
        out.append("Plan with " + short(res["best"]) + ":")
        out += plan(cid, res["best"], static, data_root, model, owned=list(item_ids),
                    aug=feats.aug.get(res["best"]) if feats else None, enemies=enemies)
    sh = model.shrink
    k_round = "inf (rounds add nothing)" if sh.k_round == float("inf") else f"{sh.k_round:.0f}"
    shrink = (f"K = {model.k_prior:.0f} games toward the {model.prior_source}" if model.k_prior
              else f"K_aug = {sh.k_aug:.0f} games toward 0")
    out += ["", f"Shrinkage: {shrink}; K_round = {k_round} games ({sh.k_round_source})"]
    if combos:
        out.append(AM_ATTRIBUTION)
    return "\n".join(out) + "\n"
