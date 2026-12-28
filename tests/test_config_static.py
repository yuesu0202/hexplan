import pytest

from hexplan import config
from hexplan.static import find_queue, load_static, parse_augments, parse_champions, parse_items, StaticData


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
    aug = parse_augments([{"id": 1001, "augmentNameId": "ARAM_ImTheJuggernaut", "nameTRA": "Titan's Resolve",
                           "rarity": "kPrismatic"}])
    assert aug == {"1001": {"name": "Titan's Resolve", "api_name": "ARAM_ImTheJuggernaut", "rarity": "prismatic"}}
    items = parse_items({"data": {"3118": {"name": "Malignance", "gold": {"total": 2700, "purchasable": True},
                                           "tags": ["SpellDamage"], "from": ["1052"]}}})
    assert items["3118"] == {"name": "Malignance", "total": 2700, "purchasable": True, "tags": ["SpellDamage"],
                             "into": [], "from": ["1052"]}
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
