"""Synthetic data shaped like match-v5 responses. Not real matches; values are made up."""

import pytest

from hexplan.static import StaticData


def _participant(pid, champ, win, augments, items, **extra):
    p = {"participantId": pid, "puuid": f"puuid-{pid}", "riotIdGameName": f"player{pid}", "teamId": 100 if pid <= 5 else 200,
         "championId": champ, "win": win, "champLevel": 18}
    for i, aid in enumerate(augments, 1):
        p[f"playerAugment{i}"] = aid
    for i in range(len(augments) + 1, 7):
        p[f"playerAugment{i}"] = 0
    for i in range(7):
        p[f"item{i}"] = items[i] if i < len(items) else 0
    p.update(extra)
    return p


@pytest.fixture
def match():
    return {
        "metadata": {"matchId": "NA1_1"},
        "info": {
            "queueId": 2400, "gameVersion": "16.24.845.8005", "gameDuration": 1100, "gameStartTimestamp": 1,
            "participants": [
                _participant(1, 103, True, [1001, 3081, 1028], [3118, 3020, 4645]),
                _participant(2, 17, False, [9999], [3116]),  # 9999: an augment id CommunityDragon doesn't know
            ],
        },
    }


@pytest.fixture
def timeline():
    def ev(t, kind, pid, **kw):
        return {"timestamp": t, "type": kind, "participantId": pid, **kw}

    return {
        "metadata": {"matchId": "NA1_1"},
        "info": {"frames": [
            {"events": [
                ev(10, "SKILL_LEVEL_UP", 1, skillSlot=1, levelUpType="NORMAL"),
                ev(20, "ITEM_PURCHASED", 1, itemId=1056),
                ev(25, "ITEM_PURCHASED", 1, itemId=3116),          # bought by mistake...
                ev(26, "ITEM_UNDO", 1, beforeId=3116, afterId=0),  # ...and undone
                ev(30, "ITEM_PURCHASED", 2, itemId=3116),
                ev(35, "AUGMENT_SELECTED_TEST", 1),                # unknown type the probe should flag
            ]},
            {"events": [
                ev(100, "ITEM_PURCHASED", 1, itemId=3118),
                ev(200, "ITEM_PURCHASED", 1, itemId=3020),
                ev(300, "ITEM_PURCHASED", 1, itemId=4645),
                ev(310, "ITEM_SOLD", 1, itemId=3118),
                ev(400, "ITEM_PURCHASED", 1, itemId=773006),
                ev(500, "ITEM_PURCHASED", 1, itemId=6653),
            ] + [ev(1000 + i, "SKILL_LEVEL_UP", 1, skillSlot=s, levelUpType="NORMAL")
                 for i, s in enumerate([3, 1, 2, 1, 4, 1, 3, 1, 3])]},
        ]},
    }


@pytest.fixture
def static():
    def item(name, total, tags=(), into=()):
        return {"name": name, "total": total, "purchasable": True, "tags": list(tags), "into": list(into), "from": []}

    return StaticData(
        version="16.24.1", mayhem_queue=2400,
        augments={"1001": {"name": "Titan's Resolve", "api_name": "ARAM_ImTheJuggernaut", "rarity": "prismatic"},
                  "3081": {"name": "Weapon of Destiny", "api_name": "WeaponOfDestiny", "rarity": "gold"},
                  "1028": {"name": "Erosion", "api_name": "ARAM_Erosion", "rarity": "silver"}},
        items={"1056": item("Doran's Ring", 400, into=["3118"]), "3020": item("Sorcerer's Shoes", 1100, ["Boots"]),
               "3116": item("Rylai's Crystal Scepter", 2600), "3118": item("Malignance", 2700),
               "4645": item("Shadowflame", 3200), "6653": item("Liandry's Torment", 3000)},
        champions={"103": "Ahri", "17": "Teemo"},
    )
