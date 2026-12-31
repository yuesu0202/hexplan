"""Matchup rules: armor vs magic resist, items against tanks and healing, from the enemy team."""

from hexplan import matchup as M
from hexplan.live import i18n
from hexplan.static import StaticData


def _item(name, total=3000, tags=(), stats=None, desc="", into=(), from_=()):
    return {"name": name, "total": total, "purchasable": True, "tags": list(tags), "into": list(into),
            "from": list(from_), "stats": stats or {}, "desc": desc}


ITEMS = {
    "3036": _item("Lord Dominik's Regards", stats={"FlatPhysicalDamageMod": 35},
                  desc="35 Attack Damage 35% Armor Penetration Giant Slayer"),
    "3153": _item("Blade of The Ruined King", stats={"FlatPhysicalDamageMod": 40, "PercentLifeStealMod": 0.1},
                  tags=["LifeSteal"], desc="Attacks deal a percentage of enemy's current Health as bonus physical damage"),
    "3031": _item("Infinity Edge", stats={"FlatPhysicalDamageMod": 65}, desc="Critical Strike damage"),
    "3033": _item("Mortal Reminder", stats={"FlatPhysicalDamageMod": 35},
                  desc="30% Armor Penetration Grievous Wounds Dealing physical damage applies 40% Wounds"),
    "6333": _item("Death's Dance", stats={"FlatPhysicalDamageMod": 55, "FlatArmorMod": 45}, desc="Ignore Pain"),
    "6653": _item("Liandry's Torment", stats={"FlatMagicDamageMod": 60, "FlatHPPoolMod": 300},
                  desc="burn enemies for 2% max Health magic damage per second"),
    "3089": _item("Rabadon's Deathcap", stats={"FlatMagicDamageMod": 130}, desc="Ability Power"),
    "3075": _item("Thornmail", stats={"FlatHPPoolMod": 150, "FlatArmorMod": 75}, desc="apply 40% Wounds"),
    "3143": _item("Randuin's Omen", stats={"FlatHPPoolMod": 350, "FlatArmorMod": 75}, desc="Reduce critical damage"),
    "4401": _item("Force of Nature", stats={"FlatHPPoolMod": 400, "FlatSpellBlockMod": 55}, desc="Magic Resist"),
    "2504": _item("Kaenic Rookern", stats={"FlatHPPoolMod": 400, "FlatSpellBlockMod": 80}, desc="Magic Resist"),
    "3047": _item("Plated Steelcaps", total=1200, tags=["Boots"], stats={"FlatArmorMod": 25}, from_=["1001"]),
    "3111": _item("Mercury's Treads", total=1250, tags=["Boots"], stats={"FlatSpellBlockMod": 20}, from_=["1001"]),
    "9999": _item("The Golden Spatula", stats={"FlatPhysicalDamageMod": 90, "FlatArmorMod": 60}, desc="Arena"),
}


def _champ(name, tags, phys=0, magic=0, heal=0):
    spells = {k: "" for k in "QWER"}
    for i, key in enumerate("QWER"):
        parts = []
        if i < phys:
            parts.append("deals physical damage")
        if i < magic:
            parts.append("deals magic damage")
        if i < heal:
            parts.append("heals herself")
        spells[key] = " and ".join(parts)
    return {"ddragon_id": name, "tags": tags, "passive": "", "spells": spells}


CHAMPS = {"1": _champ("Darius", ["Fighter", "Tank"], phys=3), "2": _champ("Garen", ["Fighter", "Tank"], phys=3),
          "3": _champ("Jinx", ["Marksman"], phys=3), "4": _champ("Zed", ["Assassin"], phys=3),
          "5": _champ("Talon", ["Assassin"], phys=3), "6": _champ("Malphite", ["Tank", "Mage"], magic=3),
          "7": _champ("Sion", ["Tank", "Fighter"], phys=2), "8": _champ("Soraka", ["Support", "Mage"], magic=1, heal=1),
          "9": _champ("Aatrox", ["Fighter"], phys=3, heal=2), "10": _champ("Lux", ["Mage"], magic=3),
          "22": _champ("Ashe", ["Marksman", "Support"], phys=2)}
ST = StaticData(items=ITEMS, champions={c: v["ddragon_id"] for c, v in CHAMPS.items()}, champion_info=CHAMPS)
USUAL = {"1": {"3153": 0.5}, "2": {"3153": 0.5}, "3": {"3031": 0.6}, "4": {"3036": 0.5}, "5": {"3036": 0.5},
         "6": {"3075": 0.5, "3143": 0.4}, "7": {"3075": 0.5, "3143": 0.4}, "8": {"6653": 0.3},
         "9": {"3153": 0.5}, "10": {"3089": 0.6},
         "22": {"3031": 0.5, "3036": 0.4, "3153": 0.4, "3033": 0.2}}       # the champion's own usual items
CRIT = {"3031": 1.0, "3036": 0.5}                                         # its best build
SEEN = set(ITEMS) - {"9999"}


def _lines(enemies, owned=None):
    m = M.matchup(ST, [(c, items) for c, items in enemies], USUAL)
    return M.lines(ST, "22", m, USUAL["22"], owned, CRIT, SEEN), M.avoid_items(ST, m)


def test_five_physical_enemies_mean_armor_not_magic_resist():
    lines, avoid = _lines([("1", []), ("2", []), ("3", []), ("4", []), ("5", [])])
    assert lines == ["Enemy damage mostly physical (5 of 5): armor, not magic resist "
                     "(Death's Dance or Plated Steelcaps)"]                  # not Arena's Golden Spatula
    assert {"4401", "2504", "3111"} <= avoid and "6333" not in avoid
    assert i18n.plan_line(lines[0], i18n.HANS) == \
        "对面多为物理伤害（5/5）：出护甲，不出魔抗（Death's Dance 或 Plated Steelcaps）"


def test_tanks_call_for_penetration_or_health_damage():
    lines, _ = _lines([("6", []), ("7", []), ("3", []), ("10", []), ("4", [])])
    assert "Enemy tanks (Malphite, Sion): Lord Dominik's Regards or Blade of The Ruined King " \
           "(penetration / damage from their health)" in lines
    zh = i18n.plan_line(lines[-1], i18n.HANS, champ_name={"Malphite": "墨菲特", "Sion": "赛恩"}.get)
    assert zh == "对面坦克多（墨菲特、赛恩）：Lord Dominik's Regards 或 Blade of The Ruined King（穿透/按生命值伤害）"


def test_healing_calls_for_grievous_wounds_unless_you_have_it():
    lines, _ = _lines([("8", []), ("9", []), ("3", []), ("10", []), ("6", [])])
    assert lines[-1] == "Enemy healing (Soraka, Aatrox): Mortal Reminder (Grievous Wounds)"
    lines, _ = _lines([("8", []), ("9", []), ("3", []), ("10", []), ("6", [])], owned=["3033"])
    assert not any(ln.startswith("Enemy healing") for ln in lines)


def test_what_an_enemy_built_overrides_its_usual_build():
    # Darius holding two finished magic items deals magic damage in this game
    e = M.enemy(ST, "1", ["6653", "3089"], USUAL["1"])
    assert e.physical == 0.0
    e = M.enemy(ST, "1", ["6653"], USUAL["1"])                            # one item: still its usual build
    assert e.physical > 0.9


def test_mixed_team_gives_no_resist_line():
    lines, avoid = _lines([("1", []), ("3", []), ("10", []), ("8", []), ("6", [])])
    assert not any(ln.startswith("Enemy damage") for ln in lines) and not avoid


def test_matchup_items_can_be_held_together():
    tanks = [("6", []), ("7", []), ("1", []), ("2", [])]
    line = lambda owned=None: next((ln for ln in _lines(tanks, owned)[0] if ln.startswith("Enemy tanks")), "")
    assert "Lord Dominik's Regards" in line() and "Mortal Reminder" not in line()
    m = M.matchup(ST, tanks, USUAL)                              # its only usual one is excluded: no other item instead
    only = M.lines(ST, "22", m, {"3036": 0.4, "3031": 0.5}, ["3033"], CRIT, SEEN)
    assert not any(ln.startswith("Enemy tanks") for ln in only)
    assert "Lord Dominik's Regards" not in line(["3033"]) and "Blade of The Ruined King" in line(["3033"])
