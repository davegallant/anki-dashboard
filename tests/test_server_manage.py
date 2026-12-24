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


def test_deleting_a_session_only_sends_its_cards_home(tmp_path):
    from server.customstudy import start
    from server.manage import manage_page
    col = Collection(str(tmp_path / "c.anki2"))
    nid = _basic(col, "Spanish")
    spanish = col.decks.id_for_name("Spanish")
    session = start(col, spanish, "cram", 100, [])
    page = manage_page(col)
    assert "Delete Custom Study Session? Its cards go back to their decks." in page
    assert "Erase Custom Study Session" not in page and "Erase Spanish and its progress?" in page
    delete_deck(col, session)
    assert [c.did for c in col.get_note(nid).cards()] == [spanish]
    col.close()


def test_more_today(tmp_path):
    from server.manage import more_today, new_limit
    col = Collection(str(tmp_path / "c.anki2"))
    _basic(col, "Spanish")
    did = col.decks.id_for_name("Spanish")
    preset = new_limit(col, did)
    assert more_today(col, did) == preset + 10 and more_today(col, did) == preset + 20
    with pytest.raises(ValueError, match="That deck is gone."):
        more_today(col, 424242)
    col.close()
