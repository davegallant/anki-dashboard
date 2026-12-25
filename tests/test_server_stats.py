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


def _chart(page, title):
    """One chart's HTML, or None when it isn't there."""
    return next((s for s in page.split("<section") if f"<h2>{title}</h2>" in s), None)


def test_graphs_without_data_are_left_out(col):
    page = stats_page(col, None, "month")
    for title in ("Calendar", "Answer buttons", "Hourly breakdown", "Intervals", "Ease", "Difficulty", "Stability", "Retrievability"):
        assert _chart(page, title) is None, title
    assert "4 added" in _chart(page, "Added")


def test_calendar_has_every_day_of_the_past_year(col):
    a = col.find_cards("deck:French")[0]
    for days in (0, 0, 3, 200):
        _review(col, a, days, 3)
    days = collect(col, None, "month")["calendar"]
    assert len(days) == 365 and days[-1][1] == 2 and days[-4][1] == 1 and sum(n for _, n in days) == 4
    assert (days[-1][0] - days[0][0]).days == 364
    page = _chart(stats_page(col, None, "month"), "Calendar")
    assert page.count("<i ") >= 365 and "2 reviews" in page and "reviewed on 3 days" in page.lower()


def test_answer_buttons_and_hours(col):
    a = col.find_cards("deck:French")[0]
    for days, ease in ((1, 3), (2, 1), (3, 3), (4, 4), (90, 2)):
        _review(col, a, days, ease)
    s = collect(col, None, "month")
    assert dict(s["buttons"]) == {"Learning": [0, 0, 0, 0], "Young": [0, 0, 0, 0], "Mature": [1, 0, 2, 1]}
    assert dict(collect(col, None, "year")["buttons"])["Mature"] == [1, 1, 2, 1]
    assert len(s["hours"]) == 24 and sum(t for t, _ in s["hours"]) == 4 and sum(c for _, c in s["hours"]) == 3
    page = stats_page(col, None, "month")
    buttons = _chart(page, "Answer buttons")
    assert "Mature" in buttons and "75% correct" in buttons and "Young" not in buttons.split("<details")[0]
    assert "% correct" in _chart(page, "Hourly breakdown")


def test_card_histograms(col):
    for cid, ivl, ease in zip(col.find_cards(""), (1, 5, 40, 800), (2500, 2500, 1300, 2700)):
        card = col.get_card(cid)
        card.type = card.queue = 2
        card.ivl, card.due, card.factor = ivl, col.sched.today + 1, ease
        col.update_card(card)
    s = collect(col, None, "month")
    assert [(b.label, b.value) for b in s["intervals"] if b.value] == [("1d", 1), ("4–7d", 1), ("1–2mo", 1), ("2y+", 1)]
    assert [(b.label, b.value) for b in s["ease"]] == [("130%", 1), *((f"{p}%", 0) for p in range(140, 250, 10)),
                                                      ("250%", 2), ("260%", 0), ("270%", 1)]
    assert s["difficulty"] is s["stability"] is s["retrievability"] is None


def test_fsrs_histograms_replace_ease(col):
    from tests.test_server_options import history
    did = col.decks.id("French::Verbs")
    history(col, did)
    from server.options import save
    save(col, did, {"new_tab": "preset", "review_tab": "preset", "fsrs": "on"})
    s = collect(col, did, "month")
    assert s["ease"] is None
    cards = len(col.find_cards("deck:French::Verbs"))
    for name in ("difficulty", "stability", "retrievability"):
        assert sum(b.value for b in s[name]) > 0 and sum(b.value for b in s[name]) <= cards, name
    assert len(s["difficulty"]) == len(s["retrievability"]) == 10 and s["difficulty"][0].label == "0–9%"
    page = stats_page(col, did, "month")
    assert _chart(page, "Ease") is None and all(_chart(page, t) for t in ("Difficulty", "Stability", "Retrievability"))


def test_every_interval_has_one_bucket():
    from server.stats import DAY_BUCKETS, _day_bars
    assert [b.value for b in _day_bars({d: 1 for d in range(0, 1000)})] == [
        2, 2, 4, 7, 16, 30, 122, 183, 365, 269]
    assert len(DAY_BUCKETS) == 10


def test_one_huge_day_does_not_wash_out_the_calendar():
    from datetime import timedelta
    from server.stats import _calendar
    days = [(date(2026, 1, 1) + timedelta(days=i), n) for i, n in enumerate([0, 10, 20, 30, 40] * 10 + [1000])]
    page = _calendar(days).split('<div class="ends">')[0]
    assert [page.count(f'class="l{i}"') for i in range(5)] == [10, 10, 10, 10, 11]
