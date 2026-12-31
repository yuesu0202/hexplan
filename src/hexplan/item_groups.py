"""Items that cannot be held together: a champion can own only one item of each group.

Source: https://wiki.leagueoflegends.com/en-us/Item_group (page of 9 Dec 2026). These are the normal game's rules and
have not been checked in a Mayhem game (the 16.24 Mayhem statistics have no build that breaks them). An item missing
here is suggested without a check. Left out on purpose: boots (the advice may be to swap them) and groups without
finished items that the advice names (potions, trinkets, starter items ...).
"""

from __future__ import annotations

from .static import StaticData, is_core_item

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


# The reward of its quest takes the place of the two items it asks for (its price is the two together).
MADE_OF = {"Wooglet's Witchcap": ("Rabadon's Deathcap", "Zhonya's Hourglass")}
SLOTS = 6
_TURNS_INTO = {a: b for b, a in BOUGHT_AS.items()}


def _name(static: StaticData, iid: str) -> str:
    return (static.items.get(iid) or {}).get("name", "")


def _key(name: str) -> str:
    """Data Dragon lists one item under several ids, one per game mode (Infinity Edge: 3031, 223031, 773031), and Mayhem
    uses more than one set of them (Hubris: 126697), so items are compared by name. The copies differ a little: "Rite
    of Ruin" / "Rite Of Ruin", "The Golden Spatula" / "Golden Spatula"."""
    return name.casefold().removeprefix("the ")


def _same(static: StaticData, a: str, b: str) -> bool:
    return a == b or _key(_name(static, a)) == _key(_name(static, b)) != ""


def held_names(static: StaticData, held, spent: bool = True) -> set[str]:
    """The names (see _key) of everything that must not be bought again: the held items, what they turn into or came
    from (Archangel's Staff and Seraph's Embrace), and what they were built from (Sorcerer's Shoes). spent=False:
    without the items that a quest took (MADE_OF)."""
    out: set[str] = set()
    todo = [str(h) for h in held]
    while todo:
        iid = todo.pop()
        name = _name(static, iid)
        if name and _key(name) not in out:
            gone = MADE_OF.get(name, ()) if spent else ()
            out |= {_key(n) for n in (name, BOUGHT_AS.get(name), _TURNS_INTO.get(name), *gone) if n}
            todo += (static.items.get(iid) or {}).get("from") or []
    return out


def is_held(static: StaticData, iid: str, names: set[str]) -> bool:
    return _key(_name(static, iid)) in names


def with_finished(static: StaticData, held: set[str], items: set[str]) -> set[str]:
    """`held`, plus those of `items` that are held under another id or name (see held_names)."""
    names = held_names(static, held)
    return held | {i for i in items if is_held(static, i, names)}


def slots_full(static: StaticData, held: list[str]) -> bool:
    """Six finished items or boots: another one fits only after selling. (A component makes room when it is used.)
    Finished is anything of 1,000 gold or more that builds into nothing: Mejai's Soulstealer and Gunmetal Greaves,
    which Data Dragon does not tag as boots, take a slot too."""
    def stays(iid: str) -> bool:
        it = {"into": [], "total": 0, "tags": [], **(static.items.get(iid) or {})}
        return "Boots" in it["tags"] or it.get("name") in _TURNS_INTO or \
            not it["into"] and it["total"] >= 1000 and "Consumable" not in it["tags"]

    return sum(stays(i) for i in held) >= SLOTS


def _groups(name: str) -> set[str]:
    return {g for g, names in GROUPS.items() if name in names}


def _component(static: StaticData, part: str, iid: str) -> bool:
    """Is `part` used up when `iid` is built (or turned into)?"""
    base = BOUGHT_AS.get(_name(static, iid))
    made_from = [i for i, it in static.items.items() if it["name"] == base] if base else \
        (static.items.get(iid) or {}).get("from") or []
    return any(_same(static, part, f) or _component(static, part, f) for f in made_from)


def can_add(static: StaticData, items: list[str], held) -> bool:
    """Can all of `items` be bought, in this order, next to `held`? A held component doesn't stop its own upgrade."""
    turned = {BOUGHT_AS.get(_name(static, h)) for h in held}        # Archangel's Staff counts as Seraph's Embrace once
    have = [h for h in held if _name(static, h) not in turned]      # both are in the list (a planned core)
    for iid in items:
        have = [h for h in have if not _same(static, h, iid) and not _component(static, h, iid)]
        name = _name(static, iid)
        if any((_groups(name) | _groups(BOUGHT_AS.get(name, ""))) & _groups(_name(static, h)) for h in have):
            return False
        have.append(iid)
    return True
