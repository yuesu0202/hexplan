"""Items that cannot be held together: a champion can own only one item of each group.

Source: https://wiki.leagueoflegends.com/en-us/Item_group (page of 9 Dec 2026). These are the normal game's rules and
have not been checked in a Mayhem game (the 16.24 Mayhem statistics have no build that breaks them). An item missing
here is suggested without a check. Left out on purpose: boots (the advice may be to swap them) and groups without
finished items that the advice names (potions, trinkets, starter items ...).
"""

from __future__ import annotations

from .static import StaticData

GROUPS = {
    "Annul": ("Verdant Barrier", "Banshee's Veil", "Edge of Night"),
    "Blight": ("Blighting Jewel", "Bloodletter's Curse", "Cryptbloom", "Terminus", "Void Staff"),
    "Fatality": ("Last Whisper", "Black Cleaver", "Lord Dominik's Regards", "Mortal Reminder", "Serylda's Grudge",
                 "Terminus"),
    "Hydra": ("Tiamat", "Profane Hydra", "Ravenous Hydra", "Stridebreaker", "Titanic Hydra"),
    "Immolate": ("Bami's Cinder", "Sunfire Aegis", "Hollow Radiance"),
    "Lifeline": ("Archangel's Staff", "Hexdrinker", "Immortal Shieldbow", "Maw of Malmortius", "Protoplasm Harness",
                 "Seraph's Embrace", "Sterak's Gage"),
    "Manaflow": ("Archangel's Staff", "Manamune", "Tear of the Goddess", "Whispering Circlet", "Winter's Approach"),
    "Quicksilver": ("Mercurial Scimitar", "Quicksilver Sash"),
    "Spellblade": ("Sheen", "Bloodsong", "Dusk and Dawn", "Essence Reaver", "Iceborn Gauntlet", "Lich Bane",
                   "Trinity Force"),
}


# Items that another one turns into. The statistics name only these; what you buy is the item on the right. Data Dragon
# does not link the two.
BOUGHT_AS = {"Seraph's Embrace": "Archangel's Staff", "Muramana": "Manamune", "Fimbulwinter": "Winter's Approach",
             "Diadem of Songs": "Whispering Circlet"}


def with_finished(static: StaticData, held: set[str], items: set[str]) -> set[str]:
    """`held`, plus those of `items` that a held one turns into (Archangel's Staff -> Seraph's Embrace)."""
    names = {_name(static, h) for h in held}
    return held | {i for i in items if BOUGHT_AS.get(_name(static, i)) in names}


def _name(static: StaticData, iid: str) -> str:
    return (static.items.get(iid) or {}).get("name", "")


def _groups(name: str) -> set[str]:
    return {g for g, names in GROUPS.items() if name in names}


def _component(static: StaticData, part: str, iid: str) -> bool:
    """Is `part` used up when `iid` is built (or turned into)?"""
    base = BOUGHT_AS.get(_name(static, iid))
    made_from = [i for i, it in static.items.items() if it["name"] == base] if base else \
        (static.items.get(iid) or {}).get("from") or []
    return part in made_from or any(_component(static, part, f) for f in made_from)


def can_add(static: StaticData, items: list[str], held) -> bool:
    """Can all of `items` be bought, in this order, next to `held`? A held component doesn't stop its own upgrade."""
    turned = {BOUGHT_AS.get(_name(static, h)) for h in held}        # Archangel's Staff counts as Seraph's Embrace once
    have = [h for h in held if _name(static, h) not in turned]      # both are in the list (a planned core)
    for iid in items:
        have = [h for h in have if h != iid and not _component(static, h, iid)]
        name = _name(static, iid)
        if any((_groups(name) | _groups(BOUGHT_AS.get(name, ""))) & _groups(_name(static, h)) for h in have):
            return False
        have.append(iid)
    return True
