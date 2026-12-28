import pytest

from hexplan.diagnose import render, run_diagnose
from hexplan.lcu import parse_lockfile
from hexplan.riot import RiotAPIError


def test_parse_lockfile_hides_password():
    lock = parse_lockfile("LeagueClient:1234:54321:s3cret-pass:https\n")
    assert (lock.port, lock.password, lock.protocol) == (54321, "s3cret-pass", "https")
    assert "s3cret-pass" not in repr(lock)
    with pytest.raises(ValueError):
        parse_lockfile("garbage")


class FakeLCU:
    def __init__(self, games):
        self.games = games

    def current_summoner(self):
        return {"gameName": "Me", "tagLine": "NA1"}

    def recent_games(self, count):
        return self.games[:count]


class FakeRiot:
    def __init__(self, listed, served, refused):
        self.listed, self.served, self.refused = listed, served, refused

    def account_by_riot_id(self, name, tag, region):
        return {"puuid": "p"}

    def get(self, host, path, params=None):
        return self.listed

    def match(self, mid):
        if mid in self.refused:
            raise RiotAPIError(403, mid)
        return {"ok": True} if mid in self.served else None


def game(gid, queue, mode, augments=0):
    return {"gameId": gid, "platformId": "NA1", "queueId": queue, "gameMode": mode, "gameCreation": 0,
            "participants": [{"stats": {"playerAugment1": augments, "win": True}}]}


def test_verdict_when_api_hides_mayhem(tmp_path):
    lcu = FakeLCU([game(2, 2400, "KIWI", 1001), game(1, 450, "ARAM")])
    riot = FakeRiot(listed=["NA1_1"], served={"NA1_1"}, refused={"NA1_2"})
    rep = run_diagnose(lcu, riot, 20, tmp_path)
    assert rep["verdict"].startswith("the Riot API does NOT serve Mayhem: 0 of 1")
    mayhem = rep["games"][0]
    assert mayhem["api_match"] == "403 refused" and mayhem["in_api_list"] is False
    assert mayhem["client_augment_stats"] == ["playerAugment1"]
    assert (tmp_path / "NA1_2.json").is_file()          # own Mayhem game saved from the client
    assert not (tmp_path / "NA1_1.json").exists()
    assert "NOT serve" in render(rep)


def test_verdict_when_api_serves_mayhem(tmp_path):
    lcu = FakeLCU([game(2, 2400, "KIWI")])
    riot = FakeRiot(listed=["NA1_2"], served={"NA1_2"}, refused=set())
    assert run_diagnose(lcu, riot, 20, tmp_path)["verdict"].startswith("the Riot API serves")
