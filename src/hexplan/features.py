"""Mechanics profiles: what an augment uses or gives, what a champion's kit does, and what its items give.

Each profile is a dict tag -> weight in [0, 1] over the same vocabulary, so they can be compared:

  augment   tags its description (and Riot's augment groups) mention
  champion  "kit": share of its passive + Q/W/E/R texts that mention each tag, plus melee/ranged
            "items": pick-weighted share of its usual items that give each tag (or the items you hold)

Fit of augment a with champion c on one channel = mean over a's tags of (profile_c[tag] - mean over champions),
so fit is about what this champion has *more than other champions*, which is what can explain why the same
augment is better on one champion than on another. These are hypotheses from text; analysis.category_fit tests
them against the win-rate data.
"""

from __future__ import annotations

import re

from .static import StaticData

# tag: regex on English descriptions. Kept short and literal so a reader can audit a match.
TEXT_TAGS: dict[str, str] = {
    "ap": r"ability power|adaptive force|\bAP\b",
    "ad": r"attack damage|adaptive force|\bAD\b",
    "attack_speed": r"attack speed",
    "crit": r"critical strike|\bcrit",
    "on_hit": r"on-hit|on hit|basic attack|attacks (?:deal|apply|against|on|grant|heal)|your attacks|\battacking\b",
    "haste": r"ability haste|cooldown",
    "mana": r"\bmana\b",
    "health": r"(?:maximum|max|bonus) health|\bhealth\b",
    "resists": r"\barmor\b|magic resist",
    "sustain": r"\bheal|life ?steal|omnivamp|physical vamp|restore",
    "shield": r"\bshield",
    "speed": r"move(?:ment)? speed",
    "pen": r"lethality|penetration",
    "cc": r"\bstun|\broot|\bslow|knock|immobiliz|charm|taunt|\bfear|crowd control|airborne|suppress|silence|polymorph",
    "mobility": r"\bdash|\bblink|teleport|\bleap|\blunge",
    "ultimate": r"\bultimate\b",
    "abilities": r"\babilit(?:y|ies)\b(?!\s+(?:haste|power))",    # casting; not the Ability Haste/Power stats
    "ally": r"\ball(?:y|ies)\b",
    "dot": r"\bburn|over time|damage every",
    "true_damage": r"true damage",
}
TAGS = list(TEXT_TAGS) + ["melee", "ranged"]
_RE = {t: re.compile(p, re.I) for t, p in TEXT_TAGS.items()}

# Data Dragon item tags / stats that mean a mechanics tag even when the text doesn't say it.
ITEM_TAGS = {"SpellDamage": "ap", "Damage": "ad", "AttackSpeed": "attack_speed", "CriticalStrike": "crit",
             "OnHit": "on_hit", "AbilityHaste": "haste", "CooldownReduction": "haste", "Mana": "mana",
             "ManaRegen": "mana", "Health": "health", "Armor": "resists", "SpellBlock": "resists",
             "LifeSteal": "sustain", "SpellVamp": "sustain", "HealthRegen": "sustain", "NonbootsMovement": "speed",
             "ArmorPenetration": "pen", "MagicPenetration": "pen", "Slow": "cc"}
ITEM_STATS = {"FlatMagicDamageMod": "ap", "FlatPhysicalDamageMod": "ad", "PercentAttackSpeedMod": "attack_speed",
              "FlatCritChanceMod": "crit", "FlatHPPoolMod": "health", "FlatArmorMod": "resists",
              "FlatSpellBlockMod": "resists", "PercentLifeStealMod": "sustain", "FlatMovementSpeedMod": "speed",
              "PercentMovementSpeedMod": "speed"}
# Riot augment groups (arammeta augment-pools.json, from augmentgroups.bin) whose label names a tag.
POOL_LABEL_TAGS = {"Ability Haste": "haste", "Crowd Control": "cc", "Ability Power": "ap", "Attack Speed": "attack_speed",
                   "Magic Resist": "resists", "Move Speed": "speed", "Armor": "resists", "Armor Pen": "pen",
                   "Omnivamp": "sustain", "Crit Chance": "crit", "Magic Pen": "pen", "Ultimate": "ultimate",
                   "Self Shield": "shield", "Dash & Blink": "mobility", "Self Heal": "sustain", "Burn": "dot",
                   "Ally Heal": "ally", "Mana": "mana", "Life Steal": "sustain", "Health": "health",
                   "Ally Shield": "ally", "Attack Damage": "ad", "Melee general": "melee", "Ranged general": "ranged"}
MELEE_RANGE = 350


def text_tags(text: str) -> set[str]:
    return {t for t, rx in _RE.items() if rx.search(text or "")}


def augment_profile(static: StaticData, aid: str, pools: dict[str, list[str]] | None = None,
                    extra_desc: dict[str, str] | None = None) -> dict[str, float]:
    a = static.augments.get(aid) or {}
    desc = a.get("desc") or (extra_desc or {}).get(aid, "")
    tags = text_tags(desc)
    if re.search(r"\bmelee\b", desc, re.I):
        tags.add("melee")
    if re.search(r"\branged\b", desc, re.I):
        tags.add("ranged")
    for label in (pools or {}).get(aid, []):
        if label in POOL_LABEL_TAGS:
            tags.add(POOL_LABEL_TAGS[label])
    return {t: 1.0 for t in tags}


def item_profile(static: StaticData, iid: str) -> dict[str, float]:
    it = static.items.get(str(iid)) or {}
    tags = text_tags(it.get("desc", ""))
    tags |= {ITEM_TAGS[t] for t in it.get("tags", []) if t in ITEM_TAGS}
    tags |= {ITEM_STATS[s] for s in it.get("stats", {}) if s in ITEM_STATS}
    return {t: 1.0 for t in tags}


def kit_profile(static: StaticData, cid: str) -> dict[str, float]:
    info = static.champion_info.get(cid) or {}
    texts = [info.get("passive", "")] + list((info.get("spells") or {}).values())
    texts = [t for t in texts if t]
    out: dict[str, float] = {}
    for text in texts:
        for t in text_tags(text):
            out[t] = out.get(t, 0.0) + 1.0 / len(texts)
    rng = info.get("range")
    if rng:
        out["melee" if rng <= MELEE_RANGE else "ranged"] = 1.0
    if "Marksman" in info.get("tags", []):        # marksmen are built around basic attacks even if Q/W/E/R don't say so
        out["on_hit"] = max(out.get("on_hit", 0.0), 1.0)
    return out


# Riot's champion classes (Data Dragon tags) -> what that class usually uses. A judgement call, kept small and
# visible; the first tag is the main class and counts fully, a second tag counts half.
CLASS_TAGS = {"Marksman": ["ad", "attack_speed", "crit", "on_hit"], "Mage": ["ap", "abilities", "haste", "mana"],
              "Tank": ["health", "resists", "cc"], "Fighter": ["ad", "health", "sustain"],
              "Assassin": ["ad", "pen", "mobility"], "Support": ["ally", "shield", "sustain", "cc"]}


def class_profile(static: StaticData, cid: str) -> dict[str, float]:
    info = static.champion_info.get(cid) or {}
    out: dict[str, float] = {}
    for i, cls in enumerate(info.get("tags", [])[:2]):
        for t in CLASS_TAGS.get(cls, []):
            out[t] = max(out.get(t, 0.0), 1.0 if i == 0 else 0.5)
    rng = info.get("range")
    if rng:
        out["melee" if rng <= MELEE_RANGE else "ranged"] = 1.0
    return out


def build_profile(static: StaticData, items: dict[str, float]) -> dict[str, float]:
    """items: item id -> weight (pick rate for a champion's usual items, 1 for items held)."""
    total = sum(items.values())
    out: dict[str, float] = {}
    if not total:
        return out
    for iid, w in items.items():
        for t in item_profile(static, iid):
            out[t] = out.get(t, 0.0) + w / total
    return out


BUILD_SLOTS = 5     # finished non-boots items in a full build


def planned_build(held: dict[str, float], usual: dict[str, float], slots: int = BUILD_SLOTS) -> dict[str, float]:
    """The items held so far, with the champion's usual items (pick-weighted) filling the empty slots. Without
    this, one held item would be compared with a full usual build and look like "less of everything else"."""
    out = {iid: 1.0 for iid in held}
    free = max(0, slots - len(out))
    total = sum(w for iid, w in usual.items() if iid not in out)
    if free and total:
        for iid, w in usual.items():
            if iid not in out:
                out[iid] = free * w / total
    return out


def centre(profiles: dict[str, dict[str, float]]) -> dict[str, float]:
    """Mean weight of each tag across champions."""
    n = len(profiles) or 1
    return {t: sum(p.get(t, 0.0) for p in profiles.values()) / n for t in TAGS}


def fit(aug: dict[str, float], profile: dict[str, float], mean: dict[str, float]) -> float:
    if not aug:
        return 0.0
    return sum(profile.get(t, 0.0) - mean.get(t, 0.0) for t in aug) / len(aug)


def matches(aug: dict[str, float], profile: dict[str, float], mean: dict[str, float], top: int = 3) -> list[str]:
    """The augment's tags this profile has more of than the average champion, strongest first."""
    gaps = sorted(((profile.get(t, 0.0) - mean.get(t, 0.0), t) for t in aug), reverse=True)
    return [t for g, t in gaps[:top] if g > 0.05]


def shared(a: dict[str, float], b: dict[str, float]) -> list[str]:
    return sorted(set(a) & set(b))
