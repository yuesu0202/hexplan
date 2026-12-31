"""Loaders for public Mayhem statistics. Inputs are small synthetic copies of each source's format."""

import json
import shutil

from hexplan import pipeline
from hexplan.show import find_champion, latest_dir, render
from hexplan.sources import read_csv, read_json
from hexplan.sources import arammeta, tencent

FETCH_ALL = tencent.fetch_all


def _slot(g, wr):
    return {"g": g, "wr": wr, "rawWr": wr, "lift": round(wr - 0.52, 4), "show": 1}


def write_arammeta(api):
    (api / "champions").mkdir(parents=True)
    tier = {"patch_prefix": "16.24", "detailVersion": "v1", "patchChanges": {"currentGames": 4272208},
            "champs": {"103": {"name_en": "Ahri", "g": 297242, "wr": 0.522, "rawWr": 0.521,
                               "destinyItem": {"id": 3153, "lift": 0.02}},
                       "17": {"name_en": "Teemo", "g": 1000, "wr": 0.5, "rawWr": 0.5}}}
    stats = {"103": {"kPrismatic": [{"id": 1156, "g": 16699, "wr": 0.5778, "lift": 0.0558, "lcb": 0.051, "pick": 0.05,
                                     "slots": [_slot(7741, 0.575), _slot(8182, 0.581), None, _slot(83, 0.56)]},
                                    {"id": 9, "wr": 0.5}],  # no games: skipped
                     "kGold": [{"id": 3081, "g": 5000, "wr": 0.55, "lift": 0.03, "lcb": 0.02, "pick": 0.1}]}}
    detail = {"singleItems": {"top": [{"slug": "3089", "g": 193657, "wr": 0.5276, "lift": 0.0056, "pick": 0.65,
                                       "items": [{"id": 3089, "ic": 1}]}], "popularBad": []},
              "items": {"top": [{"slug": "4646+6655", "g": 31118, "wr": 0.5389, "lift": 0.0169, "pick": 0.1,
                                 "items": [{"id": 6655}, {"id": 4646}]}]},
              "boots": {"top": [{"slug": "3020", "g": 164131, "wr": 0.5186, "items": [{"id": 3020}]}]},
              "spells": {"top": [{"slug": "4+6", "g": 83814, "wr": 0.53, "items": [{"id": 4}, {"id": 6}]}]},
              "itemClusters": {"groups": [{"slug": "coregroup:6655+4645", "name_en": "AP burst",
                                           "core": [{"id": 6655}, {"id": 4645}], "g": 113710, "wr": 0.5204,
                                           "lift": -0.0016,
                                           "options": [{"id": 3089, "g": 79011, "wr": 0.5278, "lift": 0.0058,
                                                        "lcb": 0.0029, "pick": 0.2658}]}]}}
    (api / "tier-list.json").write_text(json.dumps(tier), encoding="utf-8")
    (api / "champions" / "augment-stats.json").write_text(json.dumps(stats), encoding="utf-8")
    (api / "champions" / "103.json").write_text(json.dumps(detail), encoding="utf-8")


def test_arammeta_tables(tmp_path):
    api = tmp_path / "api"
    write_arammeta(api)
    man = arammeta.build_tables(api, tmp_path / "out", commit="abc")
    assert man["patch"] == "16.24" and man["games"] == 4272208 and man["server"] == "TW"
    assert man["rows"] == {"champions": 2, "champion_augments": 2, "champion_items": 4, "item_groups": 1}
    assert man["skipped_augment_rows"] == 1 and man["champions_without_detail"] == ["17"]
    assert "AramMeta" in man["attribution"]
    out = tmp_path / "out" / "16.24"
    [prism] = [r for r in read_csv(out / "champion_augments.csv") if r["augment_id"] == "1156"]
    assert prism["rarity"] == "prismatic" and prism["games"] == "16699"
    assert prism["r1_games"] == "7741" and prism["r2_wr"] == "0.581"
    assert prism["r3_games"] == "" and prism["r4_games"] == "83"   # a missing round stays empty
    items = read_csv(out / "champion_items.csv")
    assert {(r["kind"], r["items"]) for r in items} == {("item", "3089"), ("pair", "6655+4646"),
                                                       ("boots", "3020"), ("spells", "4+6")}
    [g] = read_csv(out / "item_groups.csv")
    assert g["core"] == "6655+4645" and g["option_item"] == "3089" and g["group_name"] == "AP burst"
    assert read_json(out / "manifest.json")["commit"] == "abc"


def tencent_raw():
    inner = {
        "dtstatdate": "20261227",
        "skill_json": json.dumps({
            "2": {"qwe": "1&2&3", "qwe_s": "2913", "qwe_w": "5252", "sks": {}},
            "1": {"qwe": "1&3&2", "qwe_s": "3720", "qwe_w": "5215",
                  "sks": {"2": {"sk": "3&2&1", "sk_s": "152", "sk_w": "5203"},
                          "1": {"sk": "1&2&3&1&1&4", "sk_s": "1271", "sk_w": "5221"}}}}),
        "itemcore_json": json.dumps({"1": {"itemcore": "6655&4645&3089", "winrate": 5287, "showrate": 1543}}),
        "itemone_json": json.dumps({"1": {"itemone": "4645", "winrate": 5186, "showrate": 7750}}),
        "itemshoes": "3008$0.1602$0.5314#3020$0.3824$0.51",
        "augment_json_irank": "255:1|103|1030|255|0.1405|S#2|103|3150|255|0.1325|S&kGold:1|103|3150|kGold|0.1325|A",
    }
    return {"code": 0, "data": {"_fieldValues": {"R1": json.dumps(inner)}}}


def test_tencent_parse():
    p = tencent.parse_champion("103", tencent_raw())
    assert [o["max_order"] for o in p["skill_orders"]] == ["Q>E>W", "Q>W>E"]   # sorted by rank key
    assert p["skill_orders"][0] == {"champion_id": "103", "max_order": "Q>E>W", "games": 3720, "win": 0.5215}
    assert [s["sequence"] for s in p["skill_sequences"]] == ["QWEQQR", "EWQ"]
    assert p["core_builds"][0]["items"] == "6655+4645+3089" and p["core_builds"][0]["win"] == 0.5287
    assert {(i["kind"], i["items"]) for i in p["items"]} == {("item", "4645"), ("boots", "3008"), ("boots", "3020")}
    by_id = {a["augment_id"]: a for a in p["augments"]}
    assert by_id["3150"]["rarity"] == "gold" and by_id["3150"]["tier"] == "A" and by_id["3150"]["overall_rank"] == 2
    assert by_id["1030"]["overall_tier"] == "S" and "rarity" not in by_id["1030"]


def test_tencent_tables_and_bad_response(tmp_path):
    man = tencent.build_tables({"103": tencent_raw(), "17": {"code": 1}}, tmp_path, failed=["99"])
    assert man["stat_date"] == "20261227" and man["champions"] == 1 and man["failed"] == ["17", "99"]
    assert man["rows"]["skill_sequences"] == 2
    assert read_csv(tmp_path / "20261227" / "skill_orders.csv")[0]["max_order"] == "Q>E>W"


class FakeResp:
    def __init__(self, data, status=200):
        self.data, self.status_code = data, status

    def raise_for_status(self):
        if self.status_code != 200:
            import requests
            raise requests.HTTPError(str(self.status_code))

    def json(self):
        return self.data


class FakeSession:
    def __init__(self):
        self.calls = []

    def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append(params["championid"])
        return FakeResp(tencent_raw()) if params["championid"] == "103" else FakeResp({}, 500)


def test_tencent_fetch_caches_and_reports_failures(tmp_path):
    s = FakeSession()
    got, failed = tencent.fetch_all(["103", "5"], tmp_path, session=s, sleep=lambda _: None)
    assert list(got) == ["103"] and failed == ["5"] and s.calls == ["103", "5", "5"]
    got, _ = tencent.fetch_all(["103"], tmp_path, session=s, sleep=lambda _: None)
    assert "103" in got and s.calls == ["103", "5", "5"]   # second run reads the saved file


def test_show_renders_both_sources(tmp_path, static):
    write_arammeta(tmp_path / "api")
    arammeta.build_tables(tmp_path / "api", tmp_path / "processed" / "arammeta")
    tencent.build_tables({"103": tencent_raw()}, tmp_path / "processed" / "tencent")
    assert find_champion(static, "ahri") == "103" and find_champion(static, "103") == "103"
    assert find_champion(static, "nobody") is None
    text = render("103", static, tmp_path)
    assert "Data: AramMeta" in text and "TW server" in text and "CN server" in text
    assert "R1 57.5%" in text and "R3 -" in text
    assert "max Q>E>W:" in text and "over 3720 games   most common: QWEQQR" in text
    assert "AP burst: unknown item 6655 + Shadowflame" in text


class Down(FakeSession):
    """Tencent answers for the champions in `up` only."""

    def __init__(self, up=(), date="20261227"):
        super().__init__()
        self.up, self.date = up, date

    def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append(params["championid"])
        if params["championid"] not in self.up:
            return FakeResp({}, 500)
        raw = json.loads(json.dumps(tencent_raw()).replace("20261227", self.date))
        return FakeResp(raw)


def _orders(data):
    return {r["champion_id"] for r in read_csv(latest_dir(data / "processed" / "tencent") / "skill_orders.csv")}


def test_tencent_down_keeps_the_last_good_data(tmp_path):
    quiet = {"sleep": lambda _: None}
    ids = ["1", "2", "3", "4", "5", "6"]
    assert tencent.update(ids, tmp_path, session=Down(), **quiet) is None      # nothing yet: no empty tables
    assert latest_dir(tmp_path / "processed" / "tencent") is None

    tencent.update(ids, tmp_path, session=Down(up=ids), **quiet)
    today = next((tmp_path / "sources" / "tencent").iterdir())
    today.rename(today.with_name("20200101"))                                  # that was an earlier day
    s = Down()
    man = tencent.update(ids, tmp_path, session=s, **quiet)
    assert _orders(tmp_path) == set(ids) and man["failed"] == ids
    assert s.calls == ["1", "1", "2", "2", "3", "3"]                           # then it gives up

    man = tencent.update(ids, tmp_path, session=Down(up=["1", "2"], date="20261230"), **quiet)
    assert man["stat_date"] == "20261230" and _orders(tmp_path) == set(ids)    # 3-6 keep their older data

    shutil.rmtree(tmp_path / "sources")                                        # saved files gone: tables stay
    tencent.update(ids, tmp_path, session=Down(up=["1"], date="20261231"), **quiet)
    assert _orders(tmp_path) == set(ids)


def test_an_unknown_folder_never_wins(tmp_path):
    for name in ("20261227", "unknown"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "manifest.json").write_text("{}", encoding="utf-8")
    assert latest_dir(tmp_path).name == "20261227"


def _fake_sources(monkeypatch, tmp_path, static, tencent_session, arammayhem_up=False):
    """refresh() with every download replaced: arammeta over "HTTPS", no Git."""
    from hexplan.sources import arammayhem, arammeta_http

    def combos(cache_root):
        if not arammayhem_up:
            raise OSError("arammayhem.com is down")
        out = cache_root / "website_1"
        out.mkdir(parents=True, exist_ok=True)
        (out / "combos.json").write_text('{"rows": []}', encoding="utf-8")
        return out

    monkeypatch.setattr("hexplan.static.download_static", lambda out_dir: static)
    monkeypatch.setattr("shutil.which", lambda name: None)
    monkeypatch.setattr(arammeta_http, "fetch", lambda api: api.exists() or write_arammeta(api) or "c" * 40)
    monkeypatch.setattr(arammeta_http, "previous_patch_commit", lambda patch: None)
    monkeypatch.setattr(arammayhem, "fetch", combos)
    monkeypatch.setattr(tencent, "fetch_all", lambda ids, raw_dir: FETCH_ALL(ids, raw_dir, session=tencent_session,
                                                                             sleep=lambda _: None))
    monkeypatch.setattr(pipeline, "analyze", lambda *a, **k: {})


def test_refresh_goes_on_when_arammayhem_is_down(tmp_path, monkeypatch, static):
    ids = sorted(static.champions, key=int)
    _fake_sources(monkeypatch, tmp_path, static, Down(up=ids))
    lines = []
    res = pipeline.refresh(tmp_path, log=lines.append)
    assert _orders(tmp_path) == set(ids)
    assert res["log_entry"]["arammayhem_release"] is None
    assert any("arammayhem.com is down" in x for x in lines)


def test_only_the_missing_source_is_fetched_later(tmp_path, monkeypatch, static):
    ids = sorted(static.champions, key=int)
    s = Down(up=ids[1:])
    _fake_sources(monkeypatch, tmp_path, static, s)
    pipeline.refresh(tmp_path, log=lambda *_: None)
    monkeypatch.setattr("hexplan.static.load_static", lambda d: static)
    assert _orders(tmp_path) == set(ids[1:])

    up = Down(up=ids)
    _fake_sources(monkeypatch, tmp_path, static, up, arammayhem_up=True)
    pipeline.retry_missing(tmp_path, log=lambda *_: None)
    assert up.calls == ids[:1] and _orders(tmp_path) == set(ids)               # the failed champion, nothing else
    assert latest_dir(tmp_path / "processed" / "arammayhem").name == "website_1"

    up.calls.clear()
    monkeypatch.setattr(pipeline, "fetch_arammayhem", None)                    # would fail if called
    pipeline.retry_missing(tmp_path, log=lambda *_: None)
    assert up.calls == []


def test_the_app_retries_a_missing_source_without_holding_up_the_start(tmp_path, monkeypatch):
    import threading

    from test_app import _bare_app

    a, go, done = _bare_app(tmp_path), threading.Event(), threading.Event()
    monkeypatch.setattr("hexplan.live.runner.update_reason", lambda root: None)
    monkeypatch.setattr(pipeline, "retry_missing", lambda data, log: go.wait(5) and done.set())
    assert a._ensure_data() is True and not done.is_set()
    go.set()
    assert done.wait(5)
