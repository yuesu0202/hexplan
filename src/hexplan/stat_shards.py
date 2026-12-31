"""Which stat shard to pick when a Stat Anvil opens. Not shown in the overlay yet: where the shard cards are on the
screen, and how their texts read, still has to be checked on real screenshots.

This is a rule, not a measured result: public data has no win rates for shards. Among the shards whose stats the build
uses, the one worth the most gold, at the LoL wiki's gold value of each stat. When the title, the tier or a value is
not certain, there is no answer.

Values: https://wiki.leagueoflegends.com/en-us/Stat_Bonus_(ARAM:_Mayhem), read 31 Dec 2026 (last change there: patch
26.06). Titles: the game's own string table by CommunityDragon (cherry_*statanvil_*_name), the same day. After a patch
that changes shards, only the tables below need an update.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .matchup import AD_STAT, AP_STAT, MOSTLY, _finished
from .static import StaticData

SILVER, GOLD, PRISMATIC = "silver", "gold", "prismatic"

# Gold per point of a stat (per percent for the ones in percent).
WORTH = {"haste": 50, "ap": 20, "armor": 20, "mr": 20, "ad": 35, "attack_speed": 25, "crit": 40, "health": 293.33 / 110,
         "lethality": 30, "magic_pen": 369.2 / 8, "armor_pen_pct": 729.17 / 17.5, "magic_pen_pct": 807.63 / 17.5,
         "move_speed": 1171.89 / 18, "omnivamp": 56, "heal_shield": 50, "tenacity": 310 / 30}

# shard -> tier -> what it gives. "crit_damage" and "health_pct" have no gold value on the wiki.
SHARDS: dict[str, dict[str, dict[str, float]]] = {
    "Ability Haste": {SILVER: {"haste": 11}, GOLD: {"haste": 35}},
    "Ability Power": {SILVER: {"ap": 15}, GOLD: {"ap": 50}},
    "Armor": {SILVER: {"armor": 12}, GOLD: {"armor": 45}},
    "Attack Damage": {SILVER: {"ad": 11}, GOLD: {"ad": 35}},
    "Attack Speed": {SILVER: {"attack_speed": 11}, GOLD: {"attack_speed": 35}},
    "Critical": {SILVER: {"crit": 8}, GOLD: {"crit": 25}},
    "Health": {SILVER: {"health": 110}, GOLD: {"health": 375}},
    "Lethality": {SILVER: {"lethality": 8}, GOLD: {"lethality": 20}},
    "Magic Penetration": {SILVER: {"magic_pen": 8}, GOLD: {"magic_pen": 18}, PRISMATIC: {"magic_pen_pct": 17.5}},
    "Magic Resist": {SILVER: {"mr": 14}, GOLD: {"mr": 45}},
    "Might": {SILVER: {"ad": 8, "ap": 12}, GOLD: {"ad": 25, "ap": 25}},
    "Swiftness": {SILVER: {"attack_speed": 10, "haste": 8}, GOLD: {"attack_speed": 25, "haste": 20}},
    "Unbreakable": {SILVER: {"armor": 10, "mr": 10}, GOLD: {"armor": 30, "mr": 30}},
    "Armor Penetration": {PRISMATIC: {"armor_pen_pct": 17.5}},
    "Critical Damage": {PRISMATIC: {"crit_damage": 25}},
    "Health and Size": {PRISMATIC: {"health_pct": 15}},
    "Move Speed": {PRISMATIC: {"move_speed": 18}},
    "Omnivamp": {PRISMATIC: {"omnivamp": 20}},                  # half for ranged champions
    "Heal & Shield Power": {PRISMATIC: {"heal_shield": 25}},
    "Tenacity": {PRISMATIC: {"tenacity": 30}},
}

# The titles in the client: English, Malaysian Chinese (also the 简体 of the US client), Taiwanese Chinese.
TITLES: dict[str, tuple[str, ...]] = {
    "Ability Haste": ("Ability Haste Shard", "技能加速碎片"),
    "Ability Power": ("Ability Power Shard", "魔法攻击碎片", "魔法攻擊碎片"),
    "Armor": ("Armor Shard", "物理防御碎片", "物理防禦碎片"),
    "Attack Damage": ("Attack Damage Shard", "物理攻击碎片", "物理攻擊碎片"),
    "Attack Speed": ("Attack Speed Shard", "攻击速度碎片", "攻速碎片"),
    "Critical": ("Critical Shard", "Critical Strike Shard", "暴击碎片", "暴擊碎片"),
    "Health": ("Health Shard", "生命值碎片", "生命碎片"),
    "Lethality": ("Lethality Shard", "物理致命碎片"),
    "Magic Penetration": ("Magic Penetration Shard", "魔法穿透碎片"),
    "Magic Resist": ("Magic Resist Shard", "Magic Resistance Shard", "魔法防御碎片", "魔法防禦碎片"),
    "Might": ("Might Shard", "勇猛碎片", "攻擊碎片", "力量碎片"),
    "Swiftness": ("Swiftness Shard", "速度碎片"),
    "Unbreakable": ("Unbreakable Shard", "坚不可摧碎片", "不屈碎片"),
    "Armor Penetration": ("Armor Penetration Shard", "物理穿透碎片"),
    "Critical Damage": ("Critical Damage Shard", "暴击伤害碎片", "暴擊傷害碎片"),
    "Health and Size": ("Health and Size Shard", "生命值和体型碎片", "生命和體型碎片"),
    "Move Speed": ("Move Speed Shard", "移动速度碎片", "跑速碎片"),
    "Omnivamp": ("Omnivamp Shard", "全能吸血碎片"),
    "Heal & Shield Power": ("Heal & Shield Power Shard", "Spirit Shard", "治疗和护盾强度碎片", "治療與護盾量碎片"),
    "Tenacity": ("Tenacity Shard", "韧性碎片", "韌性碎片"),
}

# A finished item's description starts with the stats it gives ("60 Attack Damage 15 Ability Haste ..."); the text after
# them names stats for other reasons ("below 5% Health").
_NAMES = {"Ability Haste": "haste", "Ability Power": "ap", "Attack Damage": "ad", "Attack Speed": "attack_speed",
          "Critical Strike Chance": "crit", "Health": "health", "Armor": "armor", "Magic Resist": "mr",
          "Move Speed": "move_speed", "Omnivamp": "omnivamp", "Life Steal": "omnivamp",
          "Heal and Shield Power": "heal_shield", "Tenacity": "tenacity"}
_OTHER = ("Critical Strike Damage", "Armor Penetration", "Magic Penetration", "Lethality", "Mana", "Base Mana Regen",
          "Base Health Regen", "Gold Per 10 Seconds", "Adaptive Force")
_STAT = re.compile(r"\s*\d+(?:\.\d+)?%? (" + "|".join(sorted([*_NAMES, *_OTHER], key=len, reverse=True)) + r")\b")
# Moonstone Renewer and Echoes of Helia work with heals and shields without giving Heal and Shield Power.
_HEALS_ALLIES = re.compile(r"\bHealing or Shielding an ally\b", re.I)
_TANKY, _NOT_TANKY = {"health", "armor", "mr"}, {"ad", "ap", "attack_speed", "crit", "heal_shield"}
USED = 1 / 2            # the build uses a stat when at least this share of its finished items gives it
HYBRID = 2 / 3          # AD and AP both count only when the smaller one is worth at least this share of the other
CRIT_CAP, ATTACK_SPEED_CAP = 100.0, 3.0      # percent; attacks per second (3.003 in game)


def _plain(title: str | None) -> str:
    return re.sub(r"\s+", "", title or "").casefold()


_BY_TITLE = {_plain(t): shard for shard, titles in TITLES.items() for t in titles}


def shard_of(title: str | None) -> str | None:
    """The shard with exactly this title. One wrong character can be another shard (攻擊碎片 / 物理攻擊碎片), so
    nothing else counts."""
    return _BY_TITLE.get(_plain(title))


def _gives(desc: str) -> set[str]:
    out, at = set(), 0
    while m := _STAT.match(desc, at):
        out.add(_NAMES.get(m[1]))
        at = m.end()
    return out - {None}


def used_stats(static: StaticData, items: list[str], physical_share: float | None = None) -> set[str]:
    """The stats that help this build. items: the finished items held, or the build's. AD and AP both count only for a
    real hybrid; a crit build without AP uses AD. Penetration follows AD and AP, but not for tanks and
    healers. Both resists count for a tank only, except the one that mostly misses the enemies' damage."""
    items = _finished(static, items)
    if not items:
        return set()
    descs = [(static.items.get(i) or {}).get("desc") or "" for i in items]
    gives = [_gives(d) | ({"heal_shield"} if _HEALS_ALLIES.search(d) else set()) for d in descs]
    used = {s for s in _NAMES.values() if sum(s in g for g in gives) / len(items) >= USED}
    if "crit" in used and "ap" not in used:
        used.add("ad")                      # Runaan's Hurricane and Navori Flickerblade give crit, but no AD
    if {"ad", "ap"} <= used:
        gold = {s: WORTH[s] * sum((static.items[i].get("stats") or {}).get(k, 0) for i in items)
                for s, k in (("ad", AD_STAT), ("ap", AP_STAT))}
        used -= {s for s in gold if gold[s] < HYBRID * max(gold.values())}
    tank = sum(bool(g & _TANKY) and not g & _NOT_TANKY for g in gives) / len(items) > 1 / 2
    if not tank and "heal_shield" not in used:
        used |= {"lethality", "armor_pen_pct"} if "ad" in used else set()
        used |= {"magic_pen", "magic_pen_pct"} if "ap" in used else set()
    if "crit" in used:
        used.add("crit_damage")
    if "health" in used:
        used.add("health_pct")
    used = used | {"armor", "mr"} if tank else used - {"armor", "mr"}
    if physical_share is not None:
        used -= {"mr"} if physical_share >= MOSTLY else {"armor"} if physical_share <= 1 - MOSTLY else set()
    return used


@dataclass
class Pick:
    best: list[int]                  # positions of the shards worth most (more than one: equally good)
    no_value: list[int]              # shards that suit the build but can't be compared by gold value


def _value(gives: dict[str, float], used: set[str], ranged: bool, crit: float | None, attack_speed: float | None,
           max_health: float | None) -> float | None:
    """Gold value of the part this build uses; None: it suits the build, but its value is not known."""
    total = 0.0
    for stat, n in gives.items():
        if stat not in used:
            continue
        if stat == "health_pct" and max_health:
            stat, n = "health", max_health * n / 100
        if stat not in WORTH:
            return None
        if stat == "crit" and crit is not None:
            n = min(n, max(0.0, CRIT_CAP - crit))
        if stat == "attack_speed" and attack_speed is not None and attack_speed >= ATTACK_SPEED_CAP:
            n = 0.0
        if stat == "omnivamp" and ranged:
            n /= 2
        total += n * WORTH[stat]
    return total


def pick(titles: list[str], used: set[str], *, ranged: bool = False, crit: float | None = None,
         attack_speed: float | None = None, max_health: float | None = None) -> Pick | None:
    """The best of the shards on screen, or None when that is not certain. crit: critical strike chance in percent;
    attack_speed: attacks per second; max_health: all from the game's local API. All shards of a choice share one tier:
    where the titles leave more than one possible, the answer must be the same for each."""
    shards = [shard_of(t) for t in titles]
    if len(shards) < 2 or None in shards:
        return None
    answers = []
    for tier in (SILVER, GOLD, PRISMATIC):
        if not all(tier in SHARDS[s] for s in shards):
            continue
        values = [_value(SHARDS[s][tier], used, ranged, crit, attack_speed, max_health) for s in shards]
        top = max((v for v in values if v is not None), default=0.0)
        answers.append(Pick([i for i, v in enumerate(values) if v is not None and v > 0 and top - v < 1],
                            [i for i, v in enumerate(values) if v is None]))
    if not answers or any(a != answers[0] for a in answers) or not (answers[0].best or answers[0].no_value):
        return None
    return answers[0]
