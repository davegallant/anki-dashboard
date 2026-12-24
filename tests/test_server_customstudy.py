# tests/test_server_customstudy.py
import pytest
from anki.collection import Collection

from server.customstudy import start, study_tags
from server.decks import answer, next_card, other_decks

SESSION = "Custom Study Session"


@pytest.fixture
def col(tmp_path):
    """French::Verbs: "soon" due in 2 days, "later" in 10, "new" and "other" never studied."""
    col = Collection(str(tmp_path / "c.anki2"))
    did = col.decks.id("French::Verbs")
    for front, tags in (("soon", ["verb"]), ("later", ["noun"]), ("new", ["verb"]), ("other", [])):
        n = col.new_note(col.models.by_name("Basic"))
        n["Front"], n["Back"], n.tags = front, "a", tags
        col.add_note(n, did)
    col.sched.set_due_date(col.find_cards("soon"), "2")
    col.sched.set_due_date(col.find_cards("later"), "10")
    yield col
    col.close()


def _did(col, name="French"):
    return col.decks.id_for_name(name)


def _cid(col, front):
    return col.find_cards(f"front:{front}")[0]


def _fronts(col, did):
    return sorted(col.get_card(c).note()["Front"] for c in col.decks.cids(did))


def test_review_ahead_takes_cards_due_within_the_days(col):
    session = start(col, _did(col), "ahead", 3, [])  # from the parent deck, so subdecks count
    assert col.decks.name(session) == SESSION and _fronts(col, session) == ["soon"]


def test_reviewing_ahead_reschedules(col):
    card = col.get_card(_cid(col, "soon"))
    card.ivl = 10  # last seen 8 days ago
    col.update_card(card)
    session = start(col, _did(col), "ahead", 3, [])
    answer(col, _cid(col, "soon"), 4, 1000)
    card = col.get_card(_cid(col, "soon"))
    assert card.did == _did(col, "French::Verbs") and card.due - col.sched.today > 10
    assert next_card(col, session)["card"] is None


def test_forgotten_takes_cards_answered_again(col):
    col.decks.select(_did(col))
    answer(col, _cid(col, "new"), 1, 1000)
    answer(col, _cid(col, "other"), 3, 1000)
    assert _fronts(col, start(col, _did(col), "forgot", 1, [])) == ["new"]


@pytest.mark.parametrize("tags, fronts", [
    (["verb"], ["new", "soon"]), (["verb", "noun"], ["later", "new", "soon"]), ([], ["later", "new", "other", "soon"])])
def test_cram_by_tag(col, tags, fronts):
    assert _fronts(col, start(col, _did(col), "cram", 100, tags)) == fronts


def test_cram_stops_at_the_limit(col):
    assert len(_fronts(col, start(col, _did(col), "cram", 1, []))) == 1


def test_cramming_leaves_the_schedule_alone(col):
    cid, home = _cid(col, "soon"), _did(col, "French::Verbs")
    before = col.get_card(cid)
    start(col, _did(col), "cram", 100, ["verb"])
    answer(col, cid, 3, 1000)
    after = col.get_card(cid)
    assert (after.did, after.due, after.ivl) == (home, before.due, before.ivl)


def test_a_new_session_replaces_the_last(col):
    first = start(col, _did(col), "cram", 100, ["verb"])
    second = start(col, _did(col), "cram", 100, ["noun"])
    assert _fronts(col, second) == ["later"] and col.get_card(_cid(col, "new")).did == _did(col, "French::Verbs")
    assert [d.name for d in col.decks.all_names_and_ids()].count(SESSION) == 1 and first == second


def test_a_finished_session_leaves_the_deck_list(col):
    session = start(col, _did(col), "ahead", 3, [])
    assert session in [d["id"] for d in other_decks(col)]
    answer(col, _cid(col, "soon"), 4, 1000)
    assert session not in [d["id"] for d in other_decks(col)]


@pytest.mark.parametrize("kind, low, high", [("ahead", 1, 365), ("forgot", 1, 30), ("cram", 1, 9999)])
def test_amounts_out_of_range(col, kind, low, high):
    for amount in (low - 1, high + 1):
        with pytest.raises(ValueError, match=f"^Enter a number from {low} to {high}.$"):
            start(col, _did(col), kind, amount, [])
    for amount in (low, high):  # allowed, whether or not anything matches
        try:
            start(col, _did(col), kind, amount, [])
        except ValueError as e:
            assert "No cards matched" in str(e)


def test_nothing_to_study_says_so_and_changes_nothing(col):
    before = _fronts(col, _did(col, "French::Verbs"))
    for args in (("ahead", 1, []), ("forgot", 30, []), ("cram", 100, ["nope"])):
        with pytest.raises(ValueError, match="No cards matched the criteria you provided."):
            start(col, _did(col), *args)
    assert _did(col, SESSION) is None and _fronts(col, _did(col, "French::Verbs")) == before


def test_unknown_kind(col):
    with pytest.raises(ValueError, match="Unknown kind"):
        start(col, _did(col), "preview", 1, [])


def test_not_from_a_filtered_deck(col):
    session = start(col, _did(col), "cram", 100, [])
    with pytest.raises(ValueError, match="filtered deck"):
        start(col, session, "cram", 100, [])


def test_a_deck_of_yours_with_the_same_name_is_left_alone(col):
    own = col.decks.id(SESSION)
    with pytest.raises(ValueError, match="Please rename the existing Custom Study deck first."):
        start(col, _did(col), "cram", 100, [])
    assert not col.decks.is_filtered(own)


def test_study_tags(col):
    assert study_tags(col, _did(col)) == ["noun", "verb"]


def test_the_done_screen_offers_custom_study_except_in_a_session(col):
    session = start(col, _did(col), "ahead", 3, [])
    answer(col, _cid(col, "soon"), 4, 1000)
    assert next_card(col, session)["custom"] is False
    col.sched.suspend_cards(col.find_cards(""))
    assert next_card(col, _did(col))["custom"] is True
