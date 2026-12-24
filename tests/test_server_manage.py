# tests/test_server_manage.py
import pytest
from anki.collection import Collection

from server.decks import other_decks
from server.manage import delete_deck, hidden_ids, set_hidden


def _basic(col, deck, front="q"):
    n = col.new_note(col.models.by_name("Basic"))
    n["Front"], n["Back"] = front, "a"
    col.add_note(n, col.decks.id(deck))
    return n.id


def test_hide_and_show(tmp_path):
    col = Collection(str(tmp_path / "c.anki2"))
    _basic(col, "French::Verbs")
    _basic(col, "Spanish")
    french = col.decks.id_for_name("French")
    set_hidden(col, french, True)
    assert hidden_ids(col) == {french}
    assert [d["name"] for d in other_decks(col)] == ["Spanish"]
    every = other_decks(col, include_hidden=True)
    assert [(d["name"], d["hidden"]) for d in every] == [("French", True), ("Verbs", True), ("Spanish", False)]
    set_hidden(col, french, False)
    assert [d["name"] for d in other_decks(col)] == ["French", "Verbs", "Spanish"]
    col.close()


def test_delete_deck(tmp_path):
    col = Collection(str(tmp_path / "c.anki2"))
    _basic(col, "Spanish")
    _basic(col, "Japanese::Kanji")
    delete_deck(col, col.decks.id_for_name("Spanish"))
    assert not col.decks.id_for_name("Spanish") and col.decks.id_for_name("Japanese")
    delete_deck(col, col.decks.id_for_name("Japanese"))  # subdecks go with it
    assert not col.decks.id_for_name("Japanese") and not col.decks.id_for_name("Japanese::Kanji")
    col.close()


def test_deck_limits(tmp_path):
    from server.manage import more_today, new_limit, set_limit
    col = Collection(str(tmp_path / "c.anki2"))
    _basic(col, "Spanish")
    did = col.decks.id_for_name("Spanish")
    preset = col.decks.config_dict_for_deck_id(did)["new"]["perDay"]
    set_limit(col, did, " 5 ")
    assert new_limit(col, did) == 5
    assert more_today(col, did) == 15 and more_today(col, did) == 25
    set_limit(col, did, "7")  # a new everyday limit replaces today's extra
    assert new_limit(col, did) == 7
    set_limit(col, did, "")
    assert new_limit(col, did) == preset
    for bad in ("-1", "abc", "10000", "2.5"):
        try:
            set_limit(col, did, bad)
        except ValueError as e:
            assert str(e) == "Enter a number from 0 to 9999."
        else:
            raise AssertionError(bad)
    try:
        more_today(col, 424242)
    except ValueError as e:
        assert str(e) == "That deck is gone."
    col.close()


def test_new_card_order(tmp_path):
    from server.decks import next_card
    from server.manage import order_presets, set_new_order
    col = Collection(str(tmp_path / "c.anki2"))
    # Added in turn, so positions run across the subdecks: Z's first card comes before A's.
    _basic(col, "WK::Z", "z1")
    _basic(col, "WK::A", "a1")
    did = col.decks.id_for_name("WK")
    [preset] = order_presets(col)
    assert preset["decks"] == ["WK"] and (preset["gather"], preset["sort"]) == (0, 0)
    assert "a1" in next_card(col, did)["card"]["question"]  # subdeck by subdeck
    set_new_order(col, preset["id"], "1", "1")
    [preset] = order_presets(col)
    assert (preset["gather"], preset["sort"]) == (1, 1)
    assert "z1" in next_card(col, did)["card"]["question"]
    for args in ((preset["id"], "9", "0"), (preset["id"], "0", "x"), (424242, "0", "0")):
        with pytest.raises(ValueError):
            set_new_order(col, *args)
    col.close()


def test_new_card_order_lists_each_preset_with_its_decks(tmp_path):
    from server.manage import order_presets
    col = Collection(str(tmp_path / "c.anki2"))
    for deck in ("Kaishi", "WK::A", "WK::B"):
        _basic(col, deck)
    assert [p["decks"] for p in order_presets(col)] == [["Kaishi", "WK"]]  # subdecks go without saying
    own = col.decks.add_config_returning_id("Own")
    deck = col.decks.get(col.decks.id_for_name("WK::B"))
    deck["conf"] = own
    col.decks.save(deck)
    assert [p["decks"] for p in order_presets(col)] == [["Kaishi", "WK"], ["WK::B"]]
    col.close()
