import json

from hexplan.probe import render_markdown, run_probe, summarize


def test_summarize_answers_the_open_questions(match, timeline, static):
    r = summarize([match], {"NA1_1": timeline}, static, me="puuid-1")
    assert r["queues"] == {2400: 1} and r["patches"] == {"16.24": 1}
    assert r["augment_fields_filled"] == {"playerAugment1": 2, "playerAugment2": 1, "playerAugment3": 1}
    assert r["augments_per_player"] == {1: 1, 3: 1}
    assert r["unknown_augment_ids"] == {9999: 1}
    assert r["augmentish_fields"]["playerAugment6"] == 0   # present but always empty
    assert r["unknown_event_types"] == ["AUGMENT_SELECTED_TEST"]
    assert r["players_with_skill_events"] == 1
    assert r["unknown_item_ids"] == {"773006": 1}
    assert r["prefixed_77_item_ids"] == {"773006": 1}
    [mine] = r["my_games"]
    assert mine["champion"] == "Ahri" and mine["win"] is True
    assert mine["augments_in_field_order"] == ["Titan's Resolve (prismatic)", "Weapon of Destiny (gold)",
                                               "Erosion (silver)"]
    assert mine["core_build"] == ["Malignance", "Shadowflame", "Liandry's Torment"]
    assert mine["max_order"] == "Q>E>W"
    md = render_markdown(r)
    assert "AUGMENT_SELECTED_TEST" in md and "Titan's Resolve" in md


def test_summarize_reports_missing_augments(match, static):
    for p in match["info"]["participants"]:
        for i in range(1, 7):
            p[f"playerAugment{i}"] = 0
    r = summarize([match], {}, static)
    assert r["augment_fields_filled"] == {}
    assert "NONE" in render_markdown(r)


class FakeClient:
    def __init__(self, match, timeline):
        self._match, self._timeline = match, timeline
        self.asked = []

    def account_by_riot_id(self, name, tag, region):
        self.asked.append((name, tag, region))
        return {"puuid": "puuid-1"}

    def match_ids(self, puuid, platform, count):
        return ["NA1_1"]

    def match(self, mid):
        return self._match

    def timeline(self, mid):
        return self._timeline


def test_run_probe_saves_raw_and_report(tmp_path, match, timeline, static):
    fake = FakeClient(match, timeline)
    report, run_dir = run_probe(fake, static, "Me#NA1", "na1", 1, tmp_path / "raw", tmp_path / "probe")
    assert fake.asked == [("Me", "NA1", "americas")]
    assert (tmp_path / "raw" / "NA1_1.json").is_file() and (tmp_path / "raw" / "NA1_1_timeline.json").is_file()
    assert json.loads((run_dir / "report.json").read_text(encoding="utf-8"))["matches"] == 1
    assert "Your games" in (run_dir / "report.md").read_text(encoding="utf-8")
