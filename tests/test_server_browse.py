# tests/test_server_browse.py
import pytest
from anki.collection import Collection
from anki.errors import SearchError
from starlette.testclient import TestClient

from server.app import create_app
from server.browse import PER_PAGE, browse_page, find, preview, row, unsuspend
from server.decks import suspend
from tests.test_server_app import _french, _upload


def _add(col, deck, front, back, model="Basic"):
    n = col.new_note(col.models.by_name(model))
    n["Front"], n["Back"] = front, back
    col.add_note(n, col.decks.id(deck))
    return n.cards()[0].id


@pytest.fixture
def col(tmp_path):
    col = Collection(str(tmp_path / "c.anki2"))
    yield col
    col.close()


def test_find_with_anki_search_and_deck(col):
    b = _add(col, "French::Verbs", "boire", "to drink")
    a = _add(col, "French", "aller", "to go")
    s = _add(col, "Spanish", "beber", "to drink")
    assert find(col, "", None) == [a, s, b]  # sort field order
    assert find(col, "drink", None) == [s, b]
    assert find(col, "drink", col.decks.id("French")) == [b]  # subdecks too
    assert find(col, "drink or go", col.decks.id("French")) == [a, b]  # "or" stays inside the deck
    suspend(col, s)
    assert find(col, "is:suspended", None) == [s]
    with pytest.raises(SearchError):
        find(col, "(", None)


def test_row_is_plain_text_with_a_status(col):
    cid = _add(col, "French::Verbs", "<b>boire</b> [sound:x.mp3]", "to <i>drink</i>")
    r = row(col, cid)
    assert (r["question"], r["answer"], r["deck"], r["status"]) == ("boire", "to drink", "French::Verbs", "New")
    suspend(col, cid)
    assert row(col, cid)["status"] == "Suspended"
    unsuspend(col, cid)
    card = col.get_card(cid)
    card.type = card.queue = 2
    card.ivl, card.due = 9, col.sched.today
    col.update_card(card)
    assert row(col, cid)["status"] == "Due"
    card.due += 400
    col.update_card(card)
    assert row(col, cid)["status"][-4:].isdigit()


def test_preview_fills_in_typed_answers(col):
    p = preview(col, _add(col, "Typing", "sol", "sun", "Basic (type in the answer)"))
    assert "sun" in p["answer"] and "<!--typeans-->" not in p["answer"] and p["suspended"] is False


def test_page_escapes_and_pages(col):
    for i in range(PER_PAGE + 1):
        _add(col, "<i>D</i>", f"&lt;script&gt;{i:03}", "x")
    page = browse_page(col, "<b>", None, 1)
    assert "<b>" not in page and "0 cards" in page
    page = browse_page(col, "", None, 1)
    assert "<script>0" not in page and "&lt;script&gt;000" in page and "<i>D" not in page
    assert "Page 1 of 2" in page and "&amp;page=2" in page and page.count("data-cid") == PER_PAGE
    assert browse_page(col, "", None, 99).count("data-cid") == 1
    assert 'class="err"' in browse_page(col, "(", None, 1)


def test_browse_page_and_card(settings, sync_server, tmp_path):
    _upload(settings, tmp_path, _french)
    c = TestClient(create_app(settings))
    assert c.get("/browse", follow_redirects=False).headers["location"] == "/login"
    assert c.get("/api/cards/1").status_code == 401
    assert 'href="/browse"' in c.post("/login", data={"username": "dev", "password": "pw"}).text
    page = c.get("/browse?q=chat&deck=&page=x").text
    cid = int(page.split('data-cid="')[1].split('"')[0])
    card = c.get(f"/api/cards/{cid}").json()
    assert "chat" in card["question"] and "cat" in card["answer"] and card["media"].startswith("/media/t/")
    assert c.get("/api/cards/1").status_code == 404
    assert c.post("/api/cards/action", json={"cid": cid, "action": "suspend"}).json()["status"] == "Suspended"
    assert c.get(f"/api/cards/{cid}").json()["suspended"] is True
    assert c.post("/api/cards/action", json={"cid": cid, "action": "unsuspend"}).json()["status"] == "New"
