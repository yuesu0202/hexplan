import pytest

from hexplan.riot import RateLimiter, RiotAPIError, RiotClient

KEY = "RGAPI-test-secret"


class FakeClock:
    def __init__(self):
        self.now = 0.0
        self.slept = []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds


class Resp:
    def __init__(self, status, body=None, headers=None):
        self.status_code = status
        self._body = body
        self.headers = headers or {}

    def json(self):
        return self._body


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append({"url": url, "params": params, "headers": headers})
        return self.responses.pop(0)


def client(responses, clock=None):
    clock = clock or FakeClock()
    session = FakeSession(responses)
    limiters = {}
    c = RiotClient(KEY, session=session, limiters=limiters, sleep=clock.sleep)
    # Each host's limiter uses the fake clock.
    c._limiter = lambda host: limiters.setdefault(host, RateLimiter(clock=clock, sleep=clock.sleep))
    return c, session, clock


def test_rate_limiter_waits_for_the_tightest_window():
    clock = FakeClock()
    limiter = RateLimiter(limits=((2, 1.0), (3, 10.0)), clock=clock, sleep=clock.sleep)
    for _ in range(3):
        limiter.acquire()
    # 2/1s forced one wait of 1 s before the 3rd call; the 4th must wait for the 10 s window.
    assert clock.slept == [1.0]
    limiter.acquire()
    assert clock.slept == [1.0, 9.0]
    assert clock.now == 10.0


def test_key_goes_in_header_only_and_riot_id_is_quoted():
    c, session, _ = client([Resp(200, {"puuid": "p1"})])
    assert c.account_by_riot_id("Some Name", "NA1", "sea") == {"puuid": "p1"}
    call = session.calls[0]
    assert call["headers"] == {"X-Riot-Token": KEY}
    assert KEY not in call["url"]
    # sea has no account-v1 host, so asia is used; the space is percent-encoded.
    assert call["url"] == "https://asia.api.riotgames.com/riot/account/v1/accounts/by-riot-id/Some%20Name/NA1"


def test_match_routing_from_match_id_and_queue_param():
    c, session, _ = client([Resp(200, ["EUW1_1"]), Resp(200, {"metadata": {}})])
    assert c.match_ids("p1", "euw1", count=3) == ["EUW1_1"]
    assert session.calls[0]["url"].startswith("https://europe.api.riotgames.com/lol/match/v5/matches/by-puuid/p1/ids")
    assert session.calls[0]["params"] == {"queue": 2400, "start": 0, "count": 3}
    c.match("EUW1_1")
    assert session.calls[1]["url"] == "https://europe.api.riotgames.com/lol/match/v5/matches/EUW1_1"


def test_429_honours_retry_after_then_succeeds():
    c, session, clock = client([Resp(429, headers={"Retry-After": "7"}), Resp(200, {"ok": True})])
    assert c.get("americas", "/x") == {"ok": True}
    assert 7.0 in clock.slept and len(session.calls) == 2


def test_5xx_backs_off_and_404_is_none():
    c, _, clock = client([Resp(503), Resp(404)])
    assert c.get("americas", "/x") is None
    assert clock.slept == [1.0]


def test_403_raises_with_hint_and_without_the_key():
    c, session, _ = client([Resp(403)])
    with pytest.raises(RiotAPIError) as err:
        c.get("americas", "/x")
    assert err.value.status == 403
    assert "expired" in str(err.value) and KEY not in str(err.value)
    assert len(session.calls) == 1   # not retried


def test_gives_up_after_max_retries():
    c, session, _ = client([Resp(500)] * 6)
    with pytest.raises(RiotAPIError, match="gave up"):
        c.get("americas", "/x")
    assert len(session.calls) == 6


def test_missing_key_is_rejected():
    with pytest.raises(ValueError):
        RiotClient("")
