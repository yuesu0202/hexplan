from hexplan.extract import (augment_slots, core_build, match_summary, max_order, patch_of, player_records,
                             purchase_sequence, skill_sequence)
from hexplan.static import is_core_item


def test_patch_of():
    assert patch_of("16.24.845.8005") == "16.24"
    assert patch_of("") == ""


def test_augment_slots_keep_field_order_and_drop_empty():
    p = {"playerAugment3": 7, "playerAugment1": 5, "playerAugment2": 0, "playerAugment10": 9, "augmentOther": 1}
    assert augment_slots(p) == [(1, 5), (3, 7), (10, 9)]


def test_match_summary(match):
    s = match_summary(match)
    assert s == {"match_id": "NA1_1", "queue_id": 2400, "game_version": "16.24.845.8005", "patch": "16.24",
                 "duration_s": 1100, "game_start_ms": 1, "early_surrender": False}
    match["info"]["participants"][1]["gameEndedInEarlySurrender"] = True
    assert match_summary(match)["early_surrender"] is True


def test_undo_removes_the_purchase_but_a_sale_does_not():
    events = [
        {"type": "ITEM_PURCHASED", "timestamp": 1, "itemId": 10},
        {"type": "ITEM_PURCHASED", "timestamp": 2, "itemId": 20},
        {"type": "ITEM_PURCHASED", "timestamp": 3, "itemId": 10},
        {"type": "ITEM_UNDO", "timestamp": 4, "beforeId": 10, "afterId": 0},   # undoes the 2nd buy of 10
        {"type": "ITEM_SOLD", "timestamp": 5, "itemId": 20},
        {"type": "ITEM_UNDO", "timestamp": 6, "beforeId": 0, "afterId": 20},   # undo of the sale: no change
    ]
    assert purchase_sequence(events) == [(1, 10), (2, 20)]


def test_skill_sequence_skips_evolve():
    events = [{"type": "SKILL_LEVEL_UP", "skillSlot": 1, "levelUpType": "NORMAL"},
              {"type": "SKILL_LEVEL_UP", "skillSlot": 4, "levelUpType": "EVOLVE"},
              {"type": "SKILL_LEVEL_UP", "skillSlot": 2}]
    assert skill_sequence(events) == [1, 2]


def test_max_order():
    q_then_e = [1, 2, 3, 1, 1, 4, 1, 1, 3, 3, 4, 3, 3, 2, 2, 4, 2, 2]
    assert max_order(q_then_e) == "Q>E>W"
    # Nothing maxed yet (short game): most points first.
    assert max_order([3, 1, 3, 2, 3]) == "E>Q>W"
    # Tie on points: the one that got its last point earlier comes first.
    assert max_order([1, 2]) == "Q>W"
    assert max_order([4]) == ""
    assert max_order([]) == ""


def test_core_build_first_three_distinct_core_items():
    core = {3118, 4645, 6653, 3116}.__contains__
    purchases = [(1, 1056), (2, 3118), (3, 3020), (4, 3118), (5, 4645), (6, 6653), (7, 3116)]
    assert core_build(purchases, core) == [3118, 4645, 6653]


def test_is_core_item(static):
    assert is_core_item(static.items["3118"])
    assert not is_core_item(static.items["3020"])   # boots
    assert not is_core_item(static.items["1056"])   # builds into something
    assert not is_core_item(None)


def test_player_records(match, timeline, static):
    rows = player_records(match, timeline, lambda i: is_core_item(static.items.get(str(i))))
    ahri, teemo = rows
    assert ahri["augments"] == [1001, 3081, 1028]
    assert ahri["purchases"] == [1056, 3118, 3020, 4645, 773006, 6653]   # the undone Rylai's is gone
    assert ahri["core_build"] == [3118, 4645, 6653]
    assert ahri["max_order"] == "Q>E>W"
    assert ahri["final_items"] == [3118, 3020, 4645]
    assert "riotIdGameName" not in ahri and "player1" not in ahri.values()
    assert teemo["purchases"] == [3116] and teemo["skills"] == [] and teemo["max_order"] == ""


def test_player_records_without_timeline(match):
    rows = player_records(match, None, lambda i: True)
    assert rows[0]["augments"] == [1001, 3081, 1028]
    assert rows[0]["purchases"] == [] and rows[0]["core_build"] == []
