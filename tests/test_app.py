"""The desktop app's pieces that don't need a screen: settings, version checks, paths, texts."""

import json

from hexplan import paths, update
from hexplan.settings import Settings


def test_settings_round_trip_and_bad_values(tmp_path):
    p = tmp_path / "settings.json"
    s = Settings.load(p)                                  # no file: defaults
    assert s.language == "auto" and s.show_numbers is False and s.item_panel is True
    s.language, s.opacity = "zh_my", 0.8
    s.save(p)
    assert Settings.load(p).language == "zh_my" and Settings.load(p).opacity == 0.8
    p.write_text(json.dumps({"language": "klingon", "opacity": 7, "unknown": 1}), encoding="utf-8")
    s = Settings.load(p)
    assert s.language == "auto" and s.opacity == 1.0      # unknown keys ignored, values clamped
    p.write_text("not json", encoding="utf-8")
    assert Settings.load(p) == Settings()


def test_version_comparison():
    assert update.newer("0.6.0", "0.5.0") and update.newer("v1.0", "0.9.9")
    assert not update.newer("0.5.0", "0.5.0") and not update.newer("", "0.5.0") and not update.newer("0.4.9", "0.5.0")
    assert update.parse_version("v0.10.2") == (0, 10, 2)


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
