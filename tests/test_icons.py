from types import SimpleNamespace

from hexplan.live import icons


def _static():
    item = lambda name, total=3000, purchasable=True: {"name": name, "total": total, "purchasable": purchasable}
    return SimpleNamespace(version="16.24.1", items={
        "1036": item("Long Sword", 350), "771036": item("Long Sword", 350),
        "3078": item("Trinity Force"), "223078": item("Trinity Force"),
        "3031": item("Infinity Edge"), "3035": item("Last Whisper"),
        "3036": item("Lord Dominik's Regards"), "2003": item("Health Potion", 0),
        "9999": item("Infinity Edge", purchasable=False),
    })


def test_items_by_name_keeps_the_plain_shop_id():
    by_name = icons.items_by_name(_static())
    assert by_name["Long Sword"] == "1036" and by_name["Trinity Force"] == "3078"
    assert by_name["Infinity Edge"] == "3031"
    assert "Health Potion" not in by_name                    # free / not a shop item


def test_find_items_in_order_longest_name_first_and_next_to_chinese():
    by_name = icons.items_by_name(_static())
    line = "Items (Crit): Infinity Edge + Lord Dominik's Regards, then Trinity Force or Infinity Edge"
    assert icons.find_items(line, by_name) == ["3031", "3036", "3078"]
    assert icons.find_items("出装（暴击）：Trinity Force，然后 Infinity Edge 或 Long Sword", by_name) == \
        ["3078", "3031", "1036"]
    assert icons.find_items("Skills: max Q, order QWEQ", by_name) == []
    assert icons.find_items("Long Swords", by_name) == []     # whole names only


def test_panel_plan_gives_each_line_its_items(tmp_path):
    from hexplan.live.engine import Recommender

    r = Recommender.__new__(Recommender)
    r.static = _static()
    r.static.augments, r.static.champions, r.static.item_names = {}, {}, {"zh_my": {"3031": "无尽之刃"}}
    r.client_locale, r.forced_locale, r.locale = "zh_my", None, "zh_my"
    r.item_ids = icons.items_by_name(r.static)
    r.icon_dir = icons.icon_dir(tmp_path, "16.24.1")
    out = r._panel_plan(["Next item (Crit, you have Long Sword): Infinity Edge", "Skills: max Q, usual order QWE"])
    assert out["panel_icons"] == [["1036", "3031"], []]
    assert "无尽之刃" in out["panel_plan"][0]                   # the text is localized, the match was on English
    assert out["icon_dir"].endswith("16.24.1")


def test_prefetch_downloads_missing_icons_once_and_drops_old_versions(tmp_path):
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 20
    calls = []

    class Session:
        headers: dict = {}

        def get(self, url, timeout):
            calls.append(url)
            return SimpleNamespace(status_code=200, content=png)

    old = icons.icon_dir(tmp_path, "16.23.1")
    old.mkdir(parents=True)
    st = _static()
    n = icons.prefetch(tmp_path, st, session=Session())
    assert n == 5 and not old.exists()
    assert (icons.icon_dir(tmp_path, "16.24.1") / "3031.png").read_bytes() == png
    assert all("/cdn/16.24.1/img/item/" in u for u in calls)
    assert icons.prefetch(tmp_path, st, session=Session()) == 0 and len(calls) == 5
