from dataclasses import replace
from datetime import datetime, time
from zoneinfo import ZoneInfo

from starlette.testclient import TestClient

from server import remind
from server.app import create_app

TZ = ZoneInfo("Europe/Berlin")
EVENING = datetime(2026, 12, 19, 18, tzinfo=TZ)


def test_message_lists_decks_with_cards_due():
    decks = [remind.Deck("Kaishi 1.5k", 40, 10), remind.Deck("Spanish", 0, 20), remind.Deck("Japanese", 1, 0)]
    title, body = remind.message("alex", decks, EVENING)
    assert title == "Anki: 41 cards due"
    assert body.splitlines() == ["Good evening, Alex!", "Kaishi 1.5k: 40 due, 10 new", "Japanese: 1 due"]


def test_nothing_due_sends_nothing():
    assert remind.message("alex", [remind.Deck("Spanish", 0, 20)], EVENING) is None


def test_next_run_picks_the_next_time_today_or_tomorrow():
    times = (time(8), time(18))
    assert remind.next_run(datetime(2026, 12, 19, 7, 0, tzinfo=TZ), times) == datetime(2026, 12, 19, 8, tzinfo=TZ)
    assert remind.next_run(datetime(2026, 12, 19, 8, 0, tzinfo=TZ), times) == datetime(2026, 12, 19, 18, tzinfo=TZ)
    assert remind.next_run(datetime(2026, 12, 19, 19, 0, tzinfo=TZ), times) == datetime(2026, 12, 20, 8, tzinfo=TZ)


def test_reminds_signed_in_accounts_only(settings, monkeypatch, tmp_path):
    from tests.test_server_app import _due_deck
    sent = []
    monkeypatch.setattr(remind, "send", lambda s, title, body: sent.append((title, body)))
    settings = replace(settings, gotify_url="http://gotify", gotify_token="t", remind_users=("dev", "dev2"))
    app = create_app(settings)
    TestClient(app).post("/login", data={"username": "dev", "password": "pw"})
    _due_deck(app.state.store, "dev")
    remind.remind(app.state.store, settings)
    assert len(sent) == 1
    title, body = sent[0]
    assert title == "Anki: 1 card due" and body.startswith("Good ") and "Due Deck: 1 due" in body
