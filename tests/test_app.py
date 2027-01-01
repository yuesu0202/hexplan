"""The desktop app's pieces that don't need a screen: settings, version checks, paths, texts."""

import json

import pytest

from hexplan import paths, update
from hexplan.settings import Settings


def test_settings_round_trip_and_bad_values(tmp_path):
    p = tmp_path / "settings.json"
    s = Settings.load(p)                                  # no file: defaults
    assert s.language == "auto" and s.item_panel is True
    assert s.card_labels is True
    s.language, s.opacity, s.card_labels = "zh_my", 0.8, False
    s.save(p)
    assert Settings.load(p).card_labels is False
    assert Settings.load(p).language == "zh_my" and Settings.load(p).opacity == 0.8
    p.write_text(json.dumps({"language": "klingon", "opacity": 7, "unknown": 1}), encoding="utf-8")
    s = Settings.load(p)
    assert s.language == "auto" and s.opacity == 1.0      # unknown keys ignored, values clamped
    p.write_text("not json", encoding="utf-8")
    assert Settings.load(p) == Settings()
    for broken in ("null", "[1, 2]", '{"language": ["zh_my"], "opacity": null, "check_updates": "no"}'):
        p.write_text(broken, encoding="utf-8")
        assert Settings.load(p) == Settings()
    p.write_text('{"language": "zh_my", "opacity": "x", "save_frames": true}', encoding="utf-8")
    assert Settings.load(p) == Settings(language="zh_my", save_frames=True)        # the good values stay


def test_the_removed_win_rate_setting_in_an_old_file_and_an_old_shortcut(tmp_path, capsys):
    """Riot: "Products cannot display win rates for Augments"."""
    from hexplan import cli

    p = tmp_path / "settings.json"
    p.write_text('{"language": "zh_tw", "show_numbers": true, "opacity": 0.7, "save_frames": true, '
                 '"item_panel": false, "card_labels": false, "check_updates": false}', encoding="utf-8")
    s = Settings.load(p)
    assert s == Settings("zh_tw", 0.7, True, False, False, False) and not hasattr(s, "show_numbers")
    s.save(p)
    assert "show_numbers" not in json.loads(p.read_text(encoding="utf-8"))
    with pytest.raises(SystemExit) as stop:
        cli.main(["live", "--show-numbers"])
    assert stop.value.code == 2 and "unrecognized arguments: --show-numbers" in capsys.readouterr().err


def test_broken_statistics_are_downloaded_again(tmp_path):
    from hexplan.live.app import has_statistics
    from hexplan.live.runner import update_reason
    from hexplan.show import latest_dir
    from hexplan.sources import write_json

    static, am = tmp_path / "static" / "static.json", tmp_path / "processed" / "arammeta"
    write_json(static, {"version": "16.24.1"})
    write_json(am / "16.24" / "manifest.json", {"patch": "16.24"})
    assert has_statistics(tmp_path) and update_reason(tmp_path, "16.24.1") is None
    good = static.read_text(encoding="utf-8")
    for broken in (good[:8], "", "[]"):
        static.write_text(broken, encoding="utf-8")
        assert not has_statistics(tmp_path) and "no statistics" in update_reason(tmp_path, "16.24.1")
    static.write_text(good, encoding="utf-8")
    (am / "16.24" / "manifest.json").write_text('{"patch": "16', encoding="utf-8")
    assert not has_statistics(tmp_path) and "no statistics" in update_reason(tmp_path, "16.24.1")
    write_json(am / "16.23" / "manifest.json", {"patch": "16.23"})                # offline: the last good patch
    assert latest_dir(am).name == "16.23" and "16.24 is out" in update_reason(tmp_path, "16.24.1")


def test_a_write_that_fails_keeps_the_old_file(tmp_path, monkeypatch):
    from hexplan import sources

    table = tmp_path / "t.csv"
    sources.write_csv(table, [{"a": "é"}, {"a": "1\n2"}], ["a"])
    before = table.read_bytes()
    assert sources.read_csv(table) == [{"a": "é"}, {"a": "1\n2"}] and before.startswith(b"a\r\n")

    def broken_rows():
        yield {"a": "x"}
        raise OSError("disk full")

    with pytest.raises(OSError):
        sources.write_csv(table, broken_rows(), ["a"])
    assert table.read_bytes() == before

    tries, real = [], type(table).replace

    def busy(self, target):                              # Windows: someone is reading the old file
        tries.append(target)
        if len(tries) < 3:
            raise PermissionError
        return real(self, target)

    monkeypatch.setattr(type(table), "replace", busy)
    monkeypatch.setattr(sources.time, "sleep", lambda s: None)
    sources.write_json(tmp_path / "x.json", {"a": 1})
    assert sources.read_json(tmp_path / "x.json") == {"a": 1} and len(tries) == 3


def test_version_comparison():
    assert update.newer("0.6.0", "0.5.0") and update.newer("v1.0", "0.9.9")
    assert not update.newer("0.5.0", "0.5.0") and not update.newer("", "0.5.0") and not update.newer("0.4.9", "0.5.0")
    assert update.parse_version("v0.10.2") == (0, 10, 2)
    versions = ["0.5.9", "0.6.0-dev1", "0.6.0-alpha.3", "0.6.0b1", "v0.6.0-beta.2", "0.6.0-beta.10", "0.6.0-rc1",
                "0.6.0", "0.6.1"]
    assert sorted(reversed(versions), key=update.order) == versions
    assert not update.newer("1.0.0", "1.0") and not update.newer("1.0", "1.0.0")


def test_update_check_sees_betas_but_not_drafts():
    rels = [{"tag_name": "v0.5.0", "prerelease": True, "html_url": "u050"},
            {"tag_name": "v0.6.0", "draft": True, "html_url": "draft"},
            {"tag_name": "v0.5.1", "prerelease": True, "html_url": "u051"},
            {"tag_name": "notes"}]
    assert update.pick_latest(rels) == {"version": "0.5.1", "url": "u051"}
    assert update.pick_latest([]) is None and update.pick_latest(None) is None


def test_final_release_is_offered_to_beta_users():
    rels = [{"tag_name": "v0.6.0-beta.2"}, {"tag_name": "v0.6.0"}, {"tag_name": "v0.6.0-beta.10"}]
    assert update.pick_latest(rels)["version"] == "0.6.0" and update.newer("0.6.0", "0.6.0-beta.10")
    assert update.pick_latest(rels[::2])["version"] == "0.6.0-beta.10"


def test_update_check_that_fails_does_not_say_latest_version(tmp_path, monkeypatch):
    import requests

    from hexplan.live import app as A

    a, shown = _bare_app(tmp_path), []
    a.release = None
    a.ov = type("Ov", (), {"post": lambda self, kind, f: f()})()
    a.notify = lambda text: None
    a.set_state = lambda state: None

    def answer(status, body=b"[]"):
        r = requests.Response()
        r.status_code, r._content = status, body
        return lambda *x, **k: r

    def offline(*x, **k):
        raise requests.ConnectionError("offline")

    for get in (offline, answer(403), answer(200, b"<html>"), answer(200),
                answer(200, b'[{"tag_name": "v99.0"}]')):
        monkeypatch.setattr(requests, "get", get)
        a._check_updates(True, shown.append)
    log = a.log_path.read_text(encoding="utf-8")
    monkeypatch.setattr(requests, "get", offline)
    a._check_updates()                                      # the check at start says nothing
    assert a.log_path.read_text(encoding="utf-8") == log
    failed = A.tr("check_failed", A.EN)
    assert shown == [failed] * 3 + [A.tr("up_to_date", A.EN), A.tr("update_tip", A.EN, v="99.0")]
    assert a.release["version"] == "99.0" and "offline" in a.log_path.read_text(encoding="utf-8")
    assert len({A.tr("check_failed", lg) for lg in (A.EN, A.HANS, A.HANT)}) == 3


def test_packaged_app_keeps_files_in_local_app_data(monkeypatch, tmp_path):
    monkeypatch.delenv("HEXPLAN_DATA", raising=False)
    monkeypatch.delenv("HEXPLAN_HOME", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(paths, "frozen", lambda: True)
    assert paths.data_dir() == tmp_path / "hexplan" / "data"
    assert paths.settings_file() == tmp_path / "hexplan" / "settings.json"
    monkeypatch.setattr(paths, "frozen", lambda: False)
    assert str(paths.data_dir()) == "data"                 # from source: the project's data folder


def test_app_texts_exist_in_every_language():
    from hexplan.live import app, i18n

    for key, entry in app.T.items():
        assert {i18n.EN, i18n.HANS, i18n.HANT} <= set(entry), key


def test_icon_draws():
    from hexplan.live.icon import image

    img = image(32)
    assert img.size == (32, 32) and img.getpixel((16, 16))[3] == 255    # opaque centre


def test_helper_programs_run_without_a_window(monkeypatch):
    import subprocess
    import sys

    from hexplan import proc

    seen = {}
    monkeypatch.setattr(subprocess, "run", lambda args, **kw: seen.update(kw) or subprocess.CompletedProcess(args, 0))
    proc.run(["git", "--version"], capture_output=True)
    assert seen["stdin"] is subprocess.DEVNULL                # the windowed app has no stdin to hand on
    if sys.platform == "win32":
        assert seen["creationflags"] == subprocess.CREATE_NO_WINDOW


def _bare_app(tmp_path):
    """An App without Tk: only what _ensure_data uses."""
    from hexplan.live import app as A

    from collections import deque

    a = A.App.__new__(A.App)
    a.data_root, a.lg, a.tray, a.window, a.status = tmp_path, A.EN, None, None, ""
    a.enabled, a.state, a.champ, a.activity = True, "starting", "", deque(maxlen=10)
    a.log_path = tmp_path / "live" / "app.log"
    return a


def test_failed_first_download_retries_unless_part_of_it_arrived(tmp_path, monkeypatch):
    from hexplan import pipeline
    from hexplan.live import app as A

    a = _bare_app(tmp_path)
    monkeypatch.setattr(pipeline, "refresh", lambda *x, **k: (_ for _ in ()).throw(RuntimeError("git died")))
    assert a._ensure_data() is False                          # nothing at all: say so, and the caller retries
    assert a.status == A.tr("download_failed", A.EN) and a._download_failed
    (tmp_path / "static").mkdir()
    (tmp_path / "static" / "static.json").write_text("{}", encoding="utf-8")
    (tmp_path / "processed" / "arammeta" / "16.24").mkdir(parents=True)
    (tmp_path / "processed" / "arammeta" / "16.24" / "manifest.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr("hexplan.live.runner.update_reason", lambda root: "statistics are 9 days old")
    assert a._ensure_data() is True                           # the tables arrived before the failure: play
    assert "git died" in a.log_path.read_text(encoding="utf-8")


def test_a_missing_source_is_retried_without_holding_up_the_start(tmp_path, monkeypatch):
    import threading

    from hexplan import pipeline

    a, go, done = _bare_app(tmp_path), threading.Event(), threading.Event()
    monkeypatch.setattr("hexplan.live.runner.update_reason", lambda root: None)

    def retry(data, log):
        go.wait(5)
        done.set()
        raise RuntimeError("still down")

    monkeypatch.setattr(pipeline, "retry_missing", retry)
    assert a._ensure_data() is True and not done.is_set()
    go.set()
    assert done.wait(5)


def test_status_follows_games_and_stop(tmp_path):
    from hexplan.live import app as A

    a = _bare_app(tmp_path)
    a.ov = type("Ov", (), {"post": lambda self, *m: None})()
    a.mouse = None
    a.echo("Game found: Ashe (KIWI), client language zh_MY")
    assert a.status_view()[:2] == (A.tr("in_game", A.EN, champ="Ashe"), "green")
    a.toggle()                                                # Stop: grey, says how to turn it back on
    assert not a.enabled and a.status_view()[:2] == (A.tr("stopped", A.EN), "grey")
    a.toggle()
    a.echo("Game over: Win. Held: ...")
    assert a.enabled and a.status_view()[0] == A.tr("waiting", A.EN)
    assert [t for _, t in a.activity][-1].startswith("Game over")


def test_a_changed_setting_is_saved_and_reaches_the_running_helper(tmp_path):
    a = _bare_app(tmp_path)
    a.ov = type("Ov", (), {"post": lambda self, *m: None})()
    rec = type("Rec", (), {"locale": "en_us", "set_forced_locale": lambda self, code: None})()
    a.loop, a.settings, a.settings_path = type("Loop", (), {"rec": rec})(), Settings(), tmp_path / "settings.json"
    for on in (False, True):
        a.settings.card_labels = on
        a.save()
        assert a.loop.card_labels is on and Settings.load(a.settings_path).card_labels is on


def test_paused_loop_does_not_tick():
    import threading

    from hexplan.live.runner import run_loop

    ticks, stop = [], threading.Event()
    loop = type("L", (), {"tick": lambda self: ticks.append(1) or 0.01, "pause": lambda self: None,
                         "on_error": None})()
    t = threading.Thread(target=run_loop, args=(loop, stop), kwargs={"paused": lambda: True})
    t.start()
    stop.wait(0.3)
    stop.set()
    t.join(2)
    assert ticks == []


def test_exe_version_file_accepts_a_beta_version():
    import ast
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parent.parent / "packaging" / "build.py"
    spec = importlib.util.spec_from_file_location("packaging_build", path)
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    for version, numbers in (("0.5.0", (0, 5, 0, 0)), ("0.6.0-beta.1", (0, 6, 0, 0)), ("0.6.0rc1", (0, 6, 0, 0)),
                             ("0.6.0b1", (0, 6, 0, 0)), ("1.2.3.4", (1, 2, 3, 4))):
        info = ast.parse(build.version_info(version), mode="eval").body                # what PyInstaller evaluates
        fixed = {k.arg: k.value for k in info.keywords[0].value.keywords}
        assert ast.literal_eval(fixed["filevers"]) == ast.literal_eval(fixed["prodvers"]) == numbers
        assert f"'{version}'" in build.version_info(version)


def test_release_notes_stop_when_the_tag_is_not_the_codes_version(monkeypatch):
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parent.parent / "packaging" / "release_notes.py"
    spec = importlib.util.spec_from_file_location("packaging_release_notes", path)
    rn = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rn)
    log = "## 0.6.0-beta.1 (2027-01-05)\n\n- **New**: a thing.\n\n## 0.6.0\n\n- Final.\n"
    monkeypatch.setattr(rn, "__version__", "0.6.0-beta.1", raising=False)
    assert "hexplan-0.6.0-beta.1-win64.zip" in rn.notes("0.6.0-beta.1", log)
    for tag, code in (("0.6.0-beta.1", "0.5.0"), ("0.6.0", "0.6.0-beta.1")):
        monkeypatch.setattr(rn, "__version__", code)
        with pytest.raises(SystemExit, match=f"says {tag}, but .* says {code}"):
            rn.notes(tag, log)
