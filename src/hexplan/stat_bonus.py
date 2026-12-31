"""Stat Bonus, the item that opens a Stat Anvil: 750 gold for one of a few stat shards, as often as you like.

When to buy it is a rule, not a measured result (public data has no win rates for it): only when no item is left to
buy. By the LoL wiki's gold values, an average silver shard is worth about 370 gold and a gold one about 1,100, and how
often each tier comes is not known, so an item is the safer buy while there is one.

Source: https://wiki.leagueoflegends.com/en-us/Stat_Bonus_(ARAM:_Mayhem), read 31 Dec 2026. Buyable from level 9
(since patch 26.06; it was 16 for a while). Name and price come from Data Dragon.
"""

from __future__ import annotations

from .static import StaticData

ITEM, LEVEL = "220000", 9
MODE = "KIWI"          # ARAM: Mayhem in Riot's local API; other modes don't sell it


def can_buy(static: StaticData, game_mode: str, level: int, gold: float) -> bool:
    price = (static.items.get(ITEM) or {}).get("total") or 0
    return price > 0 and game_mode == MODE and level >= LEVEL and gold >= price


def line(static: StaticData, full: bool) -> str:
    """The panel's line, when no item is left to buy: because the slots are full, or hexplan knows none."""
    return (f"{'Slots full' if full else 'No other item to suggest'}: buy {static.item_name(ITEM)} "
            f"({static.items[ITEM]['total']} gold)")
