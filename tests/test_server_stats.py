# tests/test_server_stats.py
import time
from datetime import date

import pytest
from anki.collection import Collection
from starlette.testclient import TestClient

from server.app import create_app
from server.decks import answer, next_card, suspend
from server.stats import Bar, _bars, _streak, _top, collect, stats_page


@pytest.fixture
def col(tmp_path):
    col = Collection(str(tmp_path / "c.anki2"))
    for deck, n in (("French::Verbs", 3), ("Spanish", 1)):
        for i in range(n):
            note = col.new_note(col.models.by_name("Basic"))
            note["Front"] = f"{deck}{i}"
            col.add_note(note, col.decks.id(deck))
    yield col
    col.close()


def _review(col, cid, days_ago, ease, ivl=30):
    """A past review of a mature card in Anki's log."""
    ms = int((time.time() - days_ago * 86400) * 1000)
    while col.db.scalar("select 1 from revlog where id = ?", ms):
        ms += 1
    col.db.execute("insert into revlog values (?, ?, 0, ?, ?, ?, 2500, 6000, 1)", ms, cid, ease, ivl, ivl)


def test_collect(col):
    verbs, spanish = col.decks.id("French::Verbs"), col.decks.id("Spanish")
    a, b, _ = col.find_cards("deck:French")
    for days, ease in ((1, 3), (2, 3), (2, 1), (3, 4), (5, 3)):
        _review(col, a, days, ease)
    card = col.get_card(b)  # overdue since yesterday
    card.type = card.queue = 2
    card.ivl, card.due = 30, col.sched.today - 1
    col.update_card(card)
    suspend(col, col.find_cards("deck:Spanish")[0])
    s = collect(col, None, "month")
    assert len(s["reviews"]) == len(s["due"]) == 30
    assert [b.value for b in s["reviews"][-6:]] == [1, 0, 1, 2, 1, 0]  # today is the last bar
    assert s["due"][0].value == 1 and sum(b.value for b in s["due"]) == 1  # overdue counts as today
    assert s["streak"] == 3 and s["retention"] == 80 and s["today"] == 0
    assert dict(s["cards"]) == {"New": 2, "Learning": 0, "Young": 0, "Mature": 1, "Suspended or buried": 1}
    assert dict(collect(col, spanish, "month")["cards"])["Suspended or buried"] == 1
    assert sum(b.value for b in collect(col, spanish, "month")["reviews"]) == 0
    assert sum(b.value for b in collect(col, col.decks.id("French"), "year")["reviews"]) == 5  # subdecks too
    answer(col, next_card(col, verbs)["card"]["cid"], 3, 60000)
    s = collect(col, None, "month")
    assert s["today"] == 1 and s["minutes"] == 1 and s["streak"] == 4


def test_bars_are_in_date_order():
    today = date(2026, 12, 21)
    back = _bars({0: 5, -1: 2, -7: 4}, today, 14, 7, ahead=False)
    assert back == [Bar("Dec 8 – Dec 14", 4), Bar("Dec 15 – Dec 21", 7)]
    assert _bars({0: 5, 1: 2}, today, 2, 1, ahead=True) == [Bar("Dec 21", 5), Bar("Dec 22", 2)]


def test_streak():
    assert _streak({}) == 0 and _streak({-2: 1}) == 0
    assert _streak({-1: 1, -2: 1, -4: 1}) == 2 and _streak({0: 1, -1: 1}) == 2


def test_axis_tops_are_round():
    assert [_top(n) for n in (0, 1, 3, 7, 11, 45, 99, 100, 101, 850)] == [2, 2, 4, 8, 20, 60, 100, 100, 200, 1000]


def test_page_falls_back_and_escapes(col):
    note = col.new_note(col.models.by_name("Basic"))
    note["Front"] = "x"
    did = col.decks.id("<b>Odd</b>")
    col.add_note(note, did)
    page = stats_page(col, 424242, "decade")
    assert "&lt;b&gt;Odd" in page and "<b>Odd" not in page and " selected" not in page and "past month" in page
    assert f'value="{did}" selected' in stats_page(col, did, "year")


def test_stats_page_needs_sign_in(settings):
    c = TestClient(create_app(settings))
    assert c.get("/stats", follow_redirects=False).headers["location"] == "/login"
    assert 'href="/stats"' in c.post("/login", data={"username": "dev", "password": "pw"}).text
    assert c.get("/stats").status_code == 200  # no cards yet
    assert c.get("/stats?deck=abc&range=year").status_code == 200
