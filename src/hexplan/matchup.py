"""Item advice from the enemy team: armor or magic resist, and items against tanks or healing.

The statistics give the items that win most for a champion across all games, whatever the enemies. Some choices
depend on this game's enemies, and the standard ones are rules, not measured results (public data has no
item x enemy team numbers):

- Defense: when most enemy damage is physical, magic resist does little (and the other way round).
  Each enemy's damage type is the share of physical vs magic damage in its items: the ones it holds once it has
  two finished items, before that its usual items in the data, averaged with its ability texts ("physical
  damage" vs "magic damage"). Tanks count half: they deal less of the team's damage.
- Tanks: against two or more tanks, a damage dealer gets more from armor or magic penetration and damage based on
  the target's health (Lord Dominik's Regards, Blade of The Ruined King, Void Staff, Liandry's Torment ...). An
  enemy is a tank if Riot's main class for it is Tank, or if most of its items (held, else usual) are health or
  resist items without damage stats.
- Healing: against two or more champions that heal a lot, an item with Grievous Wounds.

Counter items are taken from the champion's own usual items when one fits, else from all finished items that
give the champion's damage type. Item properties are read from Data Dragon's item text, by the patterns below.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .item_groups import can_add, held_names, is_held
from .static import StaticData, is_core_item

AD_STAT, AP_STAT = "FlatPhysicalDamageMod", "FlatMagicDamageMod"
HP_STAT, ARMOR_STAT, MR_STAT = "FlatHPPoolMod", "FlatArmorMod", "FlatSpellBlockMod"
ANTI_TANK = re.compile(
    r"\d+% (?:Armor|Magic) Penetration|reduces the target's (?:Armor|Magic Resist)"
    r"|(?:current|max(?:imum)?|bonus) Health (?:as )?(?:bonus )?(?:physical |magic |true )?damage"
    r"|of (?:the |enemy's |their |target's |the target's )*(?:current|max(?:imum)?) Health"
    r"|based on their bonus Health", re.I)
ANTI_HEAL = re.compile(r"Grievous Wounds|\bWounds\b", re.I)
HEAL_TEXT = re.compile(r"\bheal(?:s|ing|ed)?\b|life ?steal|omnivamp|physical vamp|restores? (?:\S+ )?health", re.I)
SUSTAIN_TAGS = {"LifeSteal", "SpellVamp"}
PHYS_TEXT, MAGIC_TEXT = re.compile(r"physical damage", re.I), re.compile(r"magic damage", re.I)
MOSTLY = 0.70          # this share of enemy damage of one type: say which resist to build
TANKS_MIN = 2
HEALERS_MIN = 2
HELD_MIN = 2           # finished items an enemy must hold before its own items replace its usual ones


def _stats(static: StaticData, iid: str) -> dict:
    return (static.items.get(str(iid)) or {}).get("stats") or {}


def damage_kind(static: StaticData, iid: str) -> tuple[float, float]:
    """(physical, magic) weight of an item's damage stats; (0, 0) for items without damage stats."""
    s = _stats(static, iid)
    ad, ap = bool(s.get(AD_STAT)), bool(s.get(AP_STAT))
    if ad and ap:
        return 0.5, 0.5
    return float(ad), float(ap)


def is_tank_item(static: StaticData, iid: str) -> bool:
    s = _stats(static, iid)
    return bool(s.get(HP_STAT) or s.get(ARMOR_STAT) or s.get(MR_STAT)) and not (s.get(AD_STAT) or s.get(AP_STAT))


def _finished(static: StaticData, items: list[str]) -> list[str]:
    return [i for i in items if is_core_item(static.items.get(str(i)))]


@dataclass
class Enemy:
    cid: str
    physical: float          # share of its damage that is physical, 0..1
    tank: bool
    healer: bool


@dataclass
class Matchup:
    enemies: list[Enemy] = field(default_factory=list)

    @property
    def physical_share(self) -> float | None:
        w = [(0.5 if e.tank else 1.0, e.physical) for e in self.enemies]
        total = sum(x for x, _ in w)
        return sum(x * p for x, p in w) / total if total else None

    @property
    def tanks(self) -> list[str]:
        return [e.cid for e in self.enemies if e.tank]

    @property
    def healers(self) -> list[str]:
        return [e.cid for e in self.enemies if e.healer]


def enemy(static: StaticData, cid: str, held: list[str] | None, usual: dict[str, float] | None) -> Enemy:
    info = static.champion_info.get(cid) or {}
    texts = [info.get("passive", "")] + list((info.get("spells") or {}).values())
    phys_t = sum(len(PHYS_TEXT.findall(t)) for t in texts)
    mag_t = sum(len(MAGIC_TEXT.findall(t)) for t in texts)
    kit = phys_t / (phys_t + mag_t) if phys_t + mag_t else None
    done = _finished(static, held or [])
    if len(done) >= HELD_MIN:
        weights = {i: 1.0 for i in done}
    else:
        weights = dict(usual or {})
    p = sum(w * damage_kind(static, i)[0] for i, w in weights.items())
    m = sum(w * damage_kind(static, i)[1] for i, w in weights.items())
    build = p / (p + m) if p + m else None
    if len(done) >= HELD_MIN and build is not None:
        physical = build                                  # what it actually built wins over its usual build
    elif build is not None and kit is not None:
        physical = (2 * build + kit) / 3                  # items say more than ability wording
    else:
        physical = build if build is not None else kit if kit is not None else 0.5
    total = sum(weights.values())
    tank_share = sum(w for i, w in weights.items() if is_tank_item(static, i)) / total if total else 0.0
    tags = info.get("tags") or []
    tank = (bool(tags) and tags[0] == "Tank") or tank_share >= 0.5
    heal_texts = sum(bool(HEAL_TEXT.search(t)) for t in texts if t)
    sustain_items = sum(bool(SUSTAIN_TAGS & set((static.items.get(str(i)) or {}).get("tags") or [])) for i in done)
    healer = heal_texts >= 2 or (heal_texts >= 1 and "Support" in tags[:1]) or sustain_items >= 2
    return Enemy(cid, round(physical, 3), tank, healer)


def matchup(static: StaticData, enemies: list[tuple[str, list[str]]], usual_items: dict[str, dict[str, float]]
            ) -> Matchup:
    """enemies: (champion id, items held) for each enemy champion."""
    return Matchup([enemy(static, cid, items, usual_items.get(cid)) for cid, items in enemies if cid])


def _my_kind(static: StaticData, usual: dict[str, float]) -> tuple[str | None, bool]:
    """('ad' | 'ap' | None, is a tank) from a set of items (weights)."""
    total = sum(usual.values())
    if not total:
        return None, False
    p = sum(w * damage_kind(static, i)[0] for i, w in usual.items())
    m = sum(w * damage_kind(static, i)[1] for i, w in usual.items())
    tank = sum(w for i, w in usual.items() if is_tank_item(static, i)) / total >= 0.5
    if p + m == 0:
        return None, tank
    return ("ad" if p >= m else "ap"), tank


def _candidates(static: StaticData, test, kind: str | None, usual: dict[str, float], owned: set[str],
                k: int = 2, seen: set[str] | None = None) -> list[str]:
    """Items passing `test`: the champion's usual ones first (most played first), else finished items giving its
    damage type that appear in Mayhem data at all (`seen`; Data Dragon also lists Arena-only items). Only items
    that can be held together, and next to the owned ones."""
    held = held_names(static, owned)

    def first(items: list[str]) -> list[str]:
        out: list[str] = []
        for i in items:
            if len(out) < k and can_add(static, [i], owned) and can_add(static, [i], out):
                out.append(i)
        return out

    mine = [i for i in sorted(usual, key=lambda i: -usual[i]) if not is_held(static, i, held) and test(i)]
    if mine:
        return first(mine)               # may be none: better no line than an item the champion never builds
    stat = {"ad": AD_STAT, "ap": AP_STAT}.get(kind or "")
    pool = [i for i, it in static.items.items() if len(i) <= 4 and is_core_item(it) and test(i)
            and not is_held(static, i, held)
            and (stat is None or _stats(static, i).get(stat)) and (seen is None or i in seen)]
    return first(sorted(pool, key=lambda i: -static.items[i]["total"])[:k])


def _defense(static: StaticData, stat: str, kind: str | None, tank_me: bool, usual: dict[str, float],
             owned: set[str], seen: set[str] | None = None) -> list[str]:
    """Items giving this resist that suit the champion: for a tank, its health / resist items; for a damage
    dealer, items that give the resist and its damage stat (Zhonya's Hourglass, Death's Dance ...); then the boots
    with that resist if it has no such boots."""
    dmg = {"ad": AD_STAT, "ap": AP_STAT}.get(kind or "")
    if tank_me or dmg is None:
        test = lambda i: bool(_stats(static, i).get(stat)) and is_tank_item(static, i)
    else:
        test = lambda i: bool(_stats(static, i).get(stat)) and bool(_stats(static, i).get(dmg))
    picks = _candidates(static, test, None, usual, owned, k=2, seen=seen)
    boots = [i for i, it in static.items.items() if len(i) <= 4 and "1001" in it["from"] and it["purchasable"]
             and it["stats"].get(stat)]                  # Plated Steelcaps / Mercury's Treads (built from Boots)
    if boots and not any("Boots" in (static.items.get(i) or {}).get("tags", []) and _stats(static, i).get(stat)
                         for i in owned):
        picks.append(sorted(boots, key=lambda i: static.items[i]["total"])[0])
    return picks


def _text(static: StaticData, iid: str) -> str:
    return (static.items.get(str(iid)) or {}).get("desc", "")


def avoid_items(static: StaticData, m: Matchup) -> set[str]:
    """Items whose main defensive stat does little against this team: magic resist against mostly physical
    damage, armor against mostly magic damage (unless the item also gives the other resist)."""
    share = m.physical_share
    if share is None or not m.enemies:
        return set()
    out = set()
    for iid in static.items:
        s = _stats(static, iid)
        if share >= MOSTLY and s.get(MR_STAT) and not s.get(ARMOR_STAT):
            out.add(iid)
        elif share <= 1 - MOSTLY and s.get(ARMOR_STAT) and not s.get(MR_STAT):
            out.add(iid)
    return out


def soften(lines: list[str]) -> list[str]:
    """For a shown build that holds an item of the resist the damage line advises against: the build stays (it wins
    most on average), and the line is about the other items."""
    return [re.sub(r"(armor|magic resist), not (?:armor|magic resist)", r"prefer \1 for other items", ln, count=1)
            if ln.startswith("Enemy damage ") else ln for ln in lines]


def lines(static: StaticData, cid: str, m: Matchup, usual: dict[str, float], owned: list[str] | None = None,
          build: dict[str, float] | None = None, seen: set[str] | None = None) -> list[str]:
    """Matchup lines for the plan (English; the panel translates them). usual: the champion's usual items
    (candidates); build: the items of the build recommended for it, which say whether it deals physical or magic
    damage (its finished items held, once it has one, decide instead); seen: items found in Mayhem data."""
    have = set(owned or [])
    name = static.item_name
    champ = static.champion_name
    out: list[str] = []
    if not m.enemies:
        return out
    held = {i: 1.0 for i in _finished(static, list(have)) if any(damage_kind(static, i)) or is_tank_item(static, i)}
    kind, tank_me = _my_kind(static, held or build or usual)
    share = m.physical_share
    n = len(m.enemies)
    n_phys = sum(e.physical >= 0.5 for e in m.enemies)
    if share is not None and share >= MOSTLY:
        armor = _defense(static, ARMOR_STAT, kind, tank_me, usual, have, seen)
        out.append(f"Enemy damage mostly physical ({n_phys} of {n}): armor, not magic resist"
                   + (f" ({' or '.join(name(i) for i in armor)})" if armor else ""))
    elif share is not None and share <= 1 - MOSTLY:
        mr = _defense(static, MR_STAT, kind, tank_me, usual, have, seen)
        out.append(f"Enemy damage mostly magic ({n - n_phys} of {n}): magic resist, not armor"
                   + (f" ({' or '.join(name(i) for i in mr)})" if mr else ""))
    if len(m.tanks) >= TANKS_MIN and kind and not tank_me:
        stat = AD_STAT if kind == "ad" else AP_STAT
        anti = _candidates(static, lambda i: bool(ANTI_TANK.search(_text(static, i))) and bool(_stats(static, i).get(stat)),
                           kind, usual, have, seen=seen)
        if anti:
            out.append(f"Enemy tanks ({', '.join(champ(c) for c in m.tanks)}): "
                       f"{' or '.join(name(i) for i in anti)} (penetration / damage from their health)")
    if len(m.healers) >= HEALERS_MIN:
        stat = {"ad": AD_STAT, "ap": AP_STAT}.get(kind or "")
        test = (lambda i: bool(ANTI_HEAL.search(_text(static, i)))
                and (is_tank_item(static, i) if tank_me else stat is None or bool(_stats(static, i).get(stat))))
        heal = _candidates(static, test, None if tank_me else kind, usual, have, k=1, seen=seen)
        if heal and not any(ANTI_HEAL.search(_text(static, i)) for i in have):
            out.append(f"Enemy healing ({', '.join(champ(c) for c in m.healers)}): {name(heal[0])} (Grievous Wounds)")
    return out
