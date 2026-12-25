"""Changing many cards at once from Browse."""

import pytest
from anki.collection import Collection
from starlette.testclient import TestClient

from server.app import create_app
from server.browse import browse_page
from server.bulk import count, run, undo
from tests.test_server_app import _upload


def _build(col, n=3, tags=("verb",)):
    """n notes with two cards each; the cards of each note, in order."""
    out = []
    for i in range(n):
        note = col.new_note(col.models.by_name("Basic (and reversed card)"))
        note.fields = [f"front{i}", f"back{i}"]
        note.tags = list(tags)
        col.add_note(note, col.decks.id("Deck"))
        out.append(list(note.card_ids()))
    return out


@pytest.fixture
def col(tmp_path):
    c = Collection(str(tmp_path / "c.anki2"))
    yield c
    c.close()


def _queues(col):
    return col.db.list("select queue from cards order by id")


def test_suspend_and_unsuspend(col):
    (a, b), (c, d), _ = _build(col)
    assert run(col, [a, c], "suspend", None)["message"] == "Suspended 2 cards."
    assert col.find_cards("is:suspended") == [a, c]
    assert run(col, [a, b, c, d], "suspend", None)["message"] == "Suspended 2 cards."  # the rest already were
    assert run(col, [a], "unsuspend", None)["message"] == "Unsuspended 1 card."
    assert col.find_cards("is:suspended") == [b, c, d]


def test_unsuspend_leaves_buried_cards_buried(col):
    (a, b), *_ = _build(col, 1)
    col.sched.bury_cards([b])
    col.sched.suspend_cards([a])
    run(col, [a, b], "unsuspend", None)
    assert col.get_card(a).queue == 0 and col.get_card(b).queue == -3


def test_flag(col):
    (a, b), *_ = _build(col, 1)
    assert run(col, [a, b], "flag", 3)["message"] == "Flagged 2 cards."
    assert [col.get_card(c).user_flag() for c in (a, b)] == [3, 3]
    assert run(col, [b], "flag", 0)["message"] == "Took the flag off 1 card."
    assert [col.get_card(c).user_flag() for c in (a, b)] == [3, 0]


def test_tags_go_on_notes_once(col):
    (a, b), (c, _), _ = _build(col)
    assert run(col, [a, b, c], "tag", " n5  past::simple ")["message"] == "Tagged 2 notes."
    assert sorted(col.get_card(a).note().tags) == ["n5", "past::simple", "verb"]
    assert run(col, [a, c], "untag", "verb nope")["message"] == "Removed tags from 2 notes."
    assert sorted(col.get_card(a).note().tags) == ["n5", "past::simple"]
    assert len(col.find_notes("tag:verb")) == 1
    for blank in ("", "  "):
        with pytest.raises(ValueError, match="Type at least one tag"):
            run(col, [a], "tag", blank)


def test_move(col):
    (a, b), *_ = _build(col, 1)
    other = col.decks.id("Other")
    assert run(col, [a], "move", other)["message"] == "Moved 1 card to Other."
    assert [col.decks.name(col.get_card(c).did) for c in (a, b)] == ["Other", "Deck"]
    filtered = col.decks.new_filtered("Filtered")
    for did in (filtered, 12345):
        with pytest.raises(ValueError, match="Pick a deck"):
            run(col, [a], "move", did)


def test_delete_takes_whole_notes(col):
    (a, _), (c, d), _ = _build(col)
    assert count(col, [a, c, d]) == {"notes": 2, "cards": 4}
    assert run(col, [a, c, d], "delete", None)["message"] == "Deleted 2 notes and their 4 cards."
    assert (col.note_count(), col.card_count()) == (1, 2)


def test_undo_takes_back_the_whole_action(col):
    cards = [c for pair in _build(col) for c in pair]
    before = _queues(col)
    token = run(col, cards, "suspend", None)["undo"]
    undo(col, token)
    assert _queues(col) == before
    token = run(col, cards[:1], "delete", None)["undo"]
    undo(col, token)
    assert col.note_count() == 3


def test_undo_never_takes_back_something_else(col):
    (a, b), *_ = _build(col, 1)
    token = run(col, [a], "suspend", None)["undo"]
    run(col, [b], "flag", 1)
    with pytest.raises(ValueError, match="can't be undone"):
        undo(col, token)
    assert col.get_card(b).user_flag() == 1 and col.get_card(a).queue == -1
    token = run(col, [b], "flag", 2)["undo"]
    undo(col, token)
    with pytest.raises(ValueError, match="can't be undone"):
        undo(col, token)  # twice
    assert col.get_card(a).queue == -1


def test_nothing_to_change_offers_no_undo(col):
    (a, _), *_ = _build(col, 1)
    out = run(col, [a], "unsuspend", None)
    assert out == {"message": "Nothing to change.", "undo": None}
    run(col, [a], "flag", 1)
    assert run(col, [a], "flag", 1)["undo"] is None


def test_cards_deleted_meanwhile_are_skipped(col):
    (a, _), *_ = _build(col, 1)
    assert run(col, [a, 1, 2], "suspend", None)["message"] == "Suspended 1 card."
    assert count(col, [1]) == {"notes": 0, "cards": 0}
    with pytest.raises(ValueError, match="gone"):
        run(col, [1], "delete", None)


def test_many_cards(col):
    cards = [c for pair in _build(col, 1500) for c in pair]
    assert run(col, cards, "suspend", None)["message"] == "Suspended 3,000 cards."


def test_page_offers_every_normal_deck_to_move_to(col):
    _build(col, 1)
    col.decks.id("Empty <b>")
    col.decks.new_filtered("Filtered")
    page = browse_page(col, "", None, 1)
    move = page.split('<select name="target">')[1].split("</select>")[0]
    assert "Empty &lt;b&gt;" in move and "Deck" in move and "Filtered" not in move


def test_bulk_endpoints(settings, sync_server, tmp_path):
    cards = []
    _upload(settings, tmp_path, lambda col: cards.extend(_build(col)))
    (a, b), (c, d), (e, f) = cards
    client = TestClient(create_app(settings))
    assert client.get("/api/browse/cards").status_code == 401
    assert client.post("/api/cards/bulk", json={}).status_code == 401
    assert client.post("/api/cards/bulk/undo", json={}).status_code == 401
    client.post("/login", data={"username": "dev", "password": "pw"})

    def ids(**args):
        return client.get("/api/browse/cards", params=args)
    assert sorted(ids().json()["cids"]) == sorted([a, b, c, d, e, f])
    assert sorted(ids(q="front1").json()["cids"]) == [c, d]
    assert len(ids(deck="123").json()["cids"]) == 6  # as the page does for a deck that's gone
    assert ids(q="(").status_code == 400

    def bulk(**body):
        return client.post("/api/cards/bulk", json=body)
    assert bulk(cids=[a], action="count").json() == {"notes": 1, "cards": 2}
    assert client.get("/api/browse/cards").json() == ids().json()
    out = bulk(cids=[a, c], action="suspend").json()
    assert out["message"] == "Suspended 2 cards." and len(ids(q="is:suspended").json()["cids"]) == 2
    r = client.post("/api/cards/bulk/undo", json={"undo": out["undo"]})
    assert r.status_code == 200 and ids(q="is:suspended").json()["cids"] == []
    assert client.post("/api/cards/bulk/undo", json={"undo": out["undo"]}).status_code == 409
    assert "Type at least" in bulk(cids=[a], action="tag", value=" ").json()["error"]
    for bad in ({}, {"cids": [], "action": "suspend"}, {"cids": ["1"], "action": "suspend"}, {"cids": [True], "action": "suspend"},
                {"cids": [a], "action": "nope"}, {"cids": [a], "action": ["x"]}, {"cids": [a], "action": "flag", "value": 8},
                {"cids": [a], "action": "flag", "value": True}, {"cids": [a], "action": "tag", "value": 1},
                {"cids": [a], "action": "move", "value": "1"}):
        assert bulk(**bad).status_code == 400, bad
    assert client.post("/api/cards/bulk/undo", json={}).status_code == 400
