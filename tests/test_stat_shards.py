"""Which stat shard suits a build (stat_shards.py): a rule on the wiki's gold values, silent when anything is unsure."""

import pytest

from hexplan import stat_shards as S
from hexplan.static import StaticData


def _it(desc, **stats):
    return {"name": desc, "total": 3000, "tags": [], "into": [], "from": [], "purchasable": True, "desc": desc,
            "stats": stats}


AD, AP = {"FlatPhysicalDamageMod": 60}, {"FlatMagicDamageMod": 90}
ST = StaticData(items={
    "1": _it("65 Attack Damage 25% Critical Strike Chance Passive", **AD),
    "2": _it("40% Attack Speed 25% Critical Strike Chance", PercentAttackSpeedMod=0.4),
    "3": _it("60 Attack Damage 18 Lethality 15 Ability Haste Death Kills champions below 5% Health", **AD),
    "4": _it("90 Ability Power 20 Ability Haste", **AP),
    "5": _it("120 Ability Power 40% Magic Penetration", **AP),
    "6": _it("400 Health 60 Armor", FlatHPPoolMod=400, FlatArmorMod=60),
    "7": _it("400 Health 60 Magic Resist", FlatHPPoolMod=400, FlatSpellBlockMod=60),
    "9": _it("45 Ability Power 10% Heal and Shield Power", **AP),
    "10": _it("50% Attack Speed 45 Magic Resist 20% Tenacity Fray", PercentAttackSpeedMod=0.5, FlatSpellBlockMod=45),
    "11": _it("25 Ability Power 200 Health 20 Ability Haste Starlit Grace Healing or shielding an ally chains", **AP),
    "12": _it("30 Attack Damage 30 Ability Power 25% Attack Speed", **AD, **AP),
    "13": _it("30 Attack Damage 30 Ability Power 25% Attack Speed", FlatPhysicalDamageMod=30, FlatMagicDamageMod=30),
    "14": _it("30 Attack Damage 70 Ability Power", FlatPhysicalDamageMod=30, FlatMagicDamageMod=70),
    "8": _it("35 Attack Damage 35% Armor Penetration", **AD),
})
MARKSMAN, ASSASSIN, MAGE, TANK = ["1", "2"], ["3"], ["4", "5"], ["6", "7"]
used = lambda items, share=None: S.used_stats(ST, items, share)


@pytest.mark.parametrize("shard,tier,gold", [
    ("Ability Haste", "silver", 550), ("Attack Speed", "silver", 275), ("Critical", "silver", 320),
    ("Health", "silver", 293.33), ("Lethality", "silver", 240), ("Magic Penetration", "silver", 369.2),
    ("Might", "silver", 520), ("Swiftness", "silver", 650), ("Unbreakable", "silver", 400),
    ("Ability Haste", "gold", 1750), ("Attack Damage", "gold", 1225), ("Health", "gold", 1000),
    ("Magic Penetration", "gold", 830.7), ("Might", "gold", 1375), ("Swiftness", "gold", 1625),
    ("Armor Penetration", "prismatic", 729.17), ("Move Speed", "prismatic", 1171.89),
    ("Omnivamp", "prismatic", 1120), ("Heal & Shield Power", "prismatic", 1250), ("Tenacity", "prismatic", 310)])
def test_values_add_up_to_the_wikis(shard, tier, gold):
    assert sum(n * S.WORTH[k] for k, n in S.SHARDS[shard][tier].items()) == pytest.approx(gold, abs=0.5)


def test_the_tables_are_complete():
    assert S.SHARDS.keys() == S.TITLES.keys()
    assert [sum(t in v for v in S.SHARDS.values()) for t in ("silver", "gold", "prismatic")] == [13, 13, 8]
    assert len(S._BY_TITLE) == sum(len({S._plain(x) for x in t}) for t in S.TITLES.values())     # no title twice


def test_titles_count_only_when_exact():
    assert S.shard_of("Magic Resistance  shard") == S.shard_of("魔法防禦碎片") == "Magic Resist"
    assert S.shard_of("攻擊碎片") == "Might" and S.shard_of("物理攻擊碎片") == "Attack Damage"
    assert S.shard_of("理攻擊碎片") is None and S.shard_of("Fortune Shard") is None


def test_what_a_build_uses():
    assert {"ad", "crit", "attack_speed", "crit_damage"} <= used(MARKSMAN)
    assert not {"ap", "health", "armor", "haste"} & used(MARKSMAN)
    assert "crit" not in used(ASSASSIN) and {"ad", "haste", "lethality"} <= used(ASSASSIN)
    assert {"ap", "haste", "magic_pen"} <= used(MAGE) and not {"ad", "lethality"} & used(MAGE)
    assert {"armor", "mr", "health"} <= used(TANK)
    assert {"armor", "mr"} <= used(["6"]) and "health" not in used(ASSASSIN)    # "below 5% Health" is no stat
    assert "crit" not in used(["1", "3", "8"])                                  # one item of three is no crit build
    assert "mr" not in used(TANK, 0.8) and "armor" not in used(TANK, 0.2)       # by the enemy team's damage
    assert not {"lethality", "armor_pen_pct"} & used(["6", "7", "8"])           # a tank with one damage item
    assert "magic_pen" not in used(["9"]) and {"ap", "heal_shield"} <= used(["9"])
    assert "armor" not in used(["8"]) and used([]) == set()                     # Armor Penetration is not Armor


def test_builds_at_the_border():
    pen = {"lethality", "armor_pen_pct", "magic_pen", "magic_pen_pct"}
    assert "lethality" in used(["3", "6"]) and "armor" not in used(["3", "6"])       # one damage, one tank item
    assert "armor_pen_pct" in used(["1", "10"]) and "mr" not in used(["10"])         # Wit's End is no tank item
    assert not pen & used(["11", "9"]) and not pen & used(["11"])                    # Moonstone Renewer: a healer
    assert "heal_shield" in used(["11"])
    assert {"ad", "ap", "magic_pen"} <= used(["12"])                                 # a real hybrid keeps both
    assert S.pick(["Might Shard", "Ability Power Shard", "Armor Shard"], used(["12"])).best == [0]
    assert {"ad", "ap"} <= used(["14"])                                              # 0.75, as Dusk and Dawn + Shiv
    assert "ad" not in used(["12", "4"])                                             # with a mage item: AP


def test_a_little_ap_or_ad_does_not_make_a_hybrid():
    assert "ap" not in used(["13", "1"]) and not {"magic_pen", "ap"} & used(["13", "3"])     # Guinsoo's next to AD
    assert not {"ad", "lethality"} & used(["13", "5"]) and "magic_pen" in used(["13", "5"])  # and next to AP


def test_crit_items_without_ad_still_make_an_ad_build():
    assert S.pick(["Attack Damage Shard", "Lethality Shard", "Health Shard"], used(["2"])).best == [0]
    assert "armor_pen_pct" in used(["2"]) and "magic_pen" not in used(["2"])
    assert "lethality" not in used(["2", "4"]) and "magic_pen" in used(["2", "4"])           # a mage with one


def test_the_best_shard_for_each_build():
    offer = ["Ability Power Shard", "Attack Damage Shard", "Armor Shard"]
    assert [S.pick(offer, used(b)).best for b in (MAGE, ASSASSIN, TANK)] == [[0], [1], [2]]
    assert S.pick(["Critical Shard", "Health Shard", "Ability Power Shard"], used(ASSASSIN)) is None   # none suits
    assert S.pick(["Might Shard", "Ability Power Shard"], used(MAGE)).best == [1]       # only its AP half counts


def test_caps():
    offer = ["Critical Strike Shard", "Attack Speed Shard"]
    m = used(MARKSMAN)
    assert S.pick(offer, m).best == [0]
    assert S.pick(offer, m, crit=100).best == [1]
    assert S.pick(offer, m, crit=100, attack_speed=3.0) is None


def test_silver_and_gold_share_titles_so_both_must_agree():
    offer = ["Health Shard", "Magic Resist Shard"]                      # silver: 293 > 280; gold: 1,000 > 900
    assert S.pick(offer, used(TANK)).best == [0]
    offer = ["Attack Speed Shard", "Magic Penetration Shard"]           # silver: 275 < 369; gold: 875 > 831
    both = {"attack_speed", "magic_pen", "magic_pen_pct"}
    assert S.pick(offer, both) is None
    assert S.pick(["Magic Penetration Shard", "Tenacity Shard"], both).best == [0]      # Tenacity: only prismatic


def test_unreadable_or_impossible_choices_get_no_answer():
    assert S.pick(["Ability Power Shard", "?"], used(MAGE)) is None
    assert S.pick(["Ability Power Shard", None], used(MAGE)) is None
    assert S.pick(["Ability Power Shard"], used(MAGE)) is None
    assert S.pick(["Ability Power Shard", "Tenacity Shard"], used(MAGE)) is None        # no tier has both


def test_shards_without_a_gold_value_are_named_not_ranked():
    offer = ["Critical Damage Shard", "Armor Penetration Shard", "Tenacity Shard"]
    assert S.pick(offer, used(MARKSMAN)) == S.Pick([1], [0])
    assert S.pick(offer, used(ASSASSIN)) == S.Pick([1], [])             # no crit build: not worth a word
    offer = ["Health and Size Shard", "Tenacity Shard"]
    assert S.pick(offer, used(TANK)) == S.Pick([], [0])
    assert S.pick(offer, used(TANK), max_health=5000) == S.Pick([0], [])


def test_omnivamp_is_worth_half_for_ranged_champions():
    offer = ["Omnivamp Shard", "Armor Penetration Shard"]
    use = {"omnivamp", "armor_pen_pct"}
    assert S.pick(offer, use).best == [0] and S.pick(offer, use, ranged=True).best == [1]
