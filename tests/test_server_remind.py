import json
import threading
from dataclasses import replace
from datetime import datetime, time
from http.server import BaseHTTPRequestHandler, HTTPServer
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
    settings = replace(settings, notify_urls="json://unused", remind_users=("dev", "dev2"))
    app = create_app(settings)
    TestClient(app).post("/login", data={"username": "dev", "password": "pw"})
    _due_deck(app.state.store, "dev")
    remind.remind(app.state.store, settings)
    assert len(sent) == 1
    title, body = sent[0]
    assert title == "Anki: 1 card due" and body.startswith("Good ") and "Due Deck: 1 due" in body


def _receiver():
    """A web server that keeps the JSON bodies posted to it."""
    got = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            got.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *args):
            pass
    srv = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, got, f"127.0.0.1:{srv.server_port}"


def test_sends_to_every_address(settings):
    srv, got, host = _receiver()
    try:
        to = replace(settings, notify_urls=f"json://{host}/a, gotify://{host}/AbCdEfGhIjKlMnO", public_url="https://anki.example.com")
        remind.send(to, "Anki: 1 card due", "Hi\nA & B: 1 due")
    finally:
        srv.shutdown()
    by_path = {path.rstrip("/"): body for path, body in got}
    assert set(by_path) == {"/a", "/message"}
    for body in by_path.values():
        assert body["title"] == "Anki: 1 card due"
        assert body["message"] == "Hi\nA & B: 1 due\n\nhttps://anki.example.com"


def test_a_failed_send_is_logged_without_the_address(settings, monkeypatch, caplog):
    settings = replace(settings, notify_urls="json://me:hunter2@127.0.0.1:1/", remind_users=("dev",))
    store = create_app(settings).state.store
    monkeypatch.setattr(store, "exists", lambda user: True)
    monkeypatch.setattr(remind, "waiting", lambda *a: [remind.Deck("Spanish", 1, 0)])
    remind.remind(store, settings)
    assert "reminder failed for dev" in caplog.text and "hunter2" not in caplog.text


def test_reminders_need_users_and_an_address(settings):
    assert replace(settings, remind_users=("dev",), notify_urls="ntfy://topic").reminders
    assert not replace(settings, remind_users=("dev",)).reminders
    assert not replace(settings, notify_urls="ntfy://topic").reminders


def test_bad_apprise_address_is_noticed(settings):
    services, understood = remind._apprise(replace(settings, notify_urls="ntfy://topic, nope://x"))
    assert understood is False and len(services) == 1
