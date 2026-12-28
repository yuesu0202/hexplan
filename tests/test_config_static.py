import pytest

from hexplan import config
from hexplan.static import (augment_descriptions, find_queue, load_static, parse_augments, parse_champion_info,
                            parse_champions, parse_items, plain, StaticData)


def test_routing():
    assert config.region_for_platform("NA1") == "americas"
    assert config.region_for_platform("oc1") == "sea"
    assert config.account_region("sea") == "asia"
    assert config.account_region("europe") == "europe"
    assert config.platform_of_match("KR_123") == "kr"
    with pytest.raises(ValueError):
        config.region_for_platform("xx9")
    with pytest.raises(ValueError):
        config.platform_of_match("123")


def test_split_riot_id():
    assert config.split_riot_id("Some Name#NA1") == ("Some Name", "NA1")
    assert config.split_riot_id("a#b#TAG") == ("a#b", "TAG")
    for bad in ("NoTag", "#TAG", "Name#"):
        with pytest.raises(ValueError):
            config.split_riot_id(bad)


def test_load_api_key_from_env_file(tmp_path, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    env = tmp_path / ".env"
    assert config.load_api_key(env) is None
    env.write_text('# comment\nOTHER=1\nRIOT_API_KEY="RGAPI-abc"\n', encoding="utf-8")
    assert config.load_api_key(env) == "RGAPI-abc"
    monkeypatch.setenv("RIOT_API_KEY", "RGAPI-env")
    assert config.load_api_key(env) == "RGAPI-env"


def test_find_queue():
    queues = [{"queueId": 450, "description": "5v5 ARAM games"}, {"queueId": 2400, "description": "ARAM: Mayhem"}]
    assert find_queue(queues) == 2400
    assert find_queue(queues[:1]) is None


def test_parsers():
    raw = [{"id": 1001, "augmentNameId": "ARAM_ImTheJuggernaut", "nameTRA": "Titan's Resolve",
            "rarity": "kPrismatic", "augmentDisplayTags": ["kResilience"]},
           {"id": 1300, "augmentNameId": "ARAM_Eureka", "nameTRA": "Eureka", "rarity": "kPrismatic"}]
    strings = {"kiwi_aram_eureka_summary": "Gain <scaleAbilityHaste>Ability Haste</scaleAbilityHaste> equal to "
                                           "<scaleAP>@APToHasteConversion*100@% Ability Power</scaleAP>.",
               "kiwi_augment_imthejuggernaut_name": "Titan's Resolve",
               "kiwi_augment_imthejuggernaut_summary": "Gain stacks.<br>Gain Armor."}
    desc = augment_descriptions(raw, strings)
    assert desc == {"1300": "Gain Ability Haste equal to #% Ability Power.",     # by internal name
                    "1001": "Gain stacks. Gain Armor."}                         # by display name
    aug = parse_augments(raw[:1], desc)
    assert aug == {"1001": {"name": "Titan's Resolve", "api_name": "ARAM_ImTheJuggernaut", "rarity": "prismatic",
                            "display_tags": ["Resilience"], "desc": "Gain stacks. Gain Armor."}}
    items = parse_items({"data": {"3118": {"name": "Malignance", "gold": {"total": 2700, "purchasable": True},
                                           "tags": ["SpellDamage"], "from": ["1052"],
                                           "stats": {"FlatMagicDamageMod": 90, "FlatHPPoolMod": 0},
                                           "description": "<stats>90 Ability Power</stats>"}}})
    assert items["3118"] == {"name": "Malignance", "total": 2700, "purchasable": True, "tags": ["SpellDamage"],
                             "into": [], "from": ["1052"], "stats": {"FlatMagicDamageMod": 90},
                             "desc": "90 Ability Power"}
    info = parse_champion_info({"data": {"Ahri": {"key": "103", "id": "Ahri", "tags": ["Mage"], "partype": "Mana",
                                                  "stats": {"attackrange": 550}, "info": {"magic": 8},
                                                  "passive": {"description": "Ahri heals."},
                                                  "spells": [{"description": "Deals magic damage."}]}}})
    assert info["103"]["range"] == 550 and info["103"]["spells"] == {"Q": "Deals magic damage."}
    assert plain("a<br>b @X@ <i>c</i>") == "a b # c"
    assert parse_champions({"data": {"Ahri": {"key": "103", "name": "Ahri"}}}) == {"103": "Ahri"}


def test_static_round_trip(tmp_path, static):
    import json
    (tmp_path / "static.json").write_text(json.dumps(static.__dict__), encoding="utf-8")
    loaded = load_static(tmp_path)
    assert loaded == static
    assert loaded.augment_name(1001) == "Titan's Resolve (prismatic)"
    assert loaded.augment_name(5) == "unknown augment 5"
    assert load_static(tmp_path / "missing") is None
    assert StaticData().champion_name(1) == "champion 1"
