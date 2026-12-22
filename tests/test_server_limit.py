# tests/test_server_limit.py
import dataclasses

from starlette.testclient import TestClient

from server import limit
from server.app import create_app
from server.limit import LoginLimit


def sign_in(c, password, user="dev"):
    r = c.post("/login", data={"username": user, "password": password}, follow_redirects=False)
    return r.headers["location"]


def test_blocks_after_five_and_for_five_minutes_from_the_last(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(limit.time, "monotonic", lambda: now[0])
    lim = LoginLimit()
    for _ in range(5):
        assert lim.start("dev") is not None
        now[0] += 50
    assert lim.start("dev") is None
    assert lim.start("other") is not None  # counted per username
    now[0] += 249  # 299 s after the fifth
    assert lim.start("dev") is None
    now[0] += 1
    assert lim.start("dev") is not None


def test_old_attempts_expire_and_are_forgotten(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(limit.time, "monotonic", lambda: now[0])
    lim = LoginLimit()
    for _ in range(4):
        lim.start("dev")
    now[0] += 301
    for _ in range(5):
        assert lim.start("other") is not None
    assert "dev" not in lim._tries
    assert lim.start("dev") is not None


def test_wrong_passwords_block_even_the_right_one(settings, sync_server):
    c = TestClient(create_app(settings))
    for _ in range(5):
        assert sign_in(c, "nope") == "/login?error=1"
    assert sign_in(c, "pw") == "/login?error=wait"
    assert "Too many attempts" in c.get("/login?error=wait").text
    assert c.get("/", follow_redirects=False).headers["location"] == "/login"


def test_signing_in_clears_the_count(settings, sync_server):
    c = TestClient(create_app(settings))
    for _ in range(2):
        for _ in range(4):
            assert sign_in(c, "nope") == "/login?error=1"
        assert sign_in(c, "pw") == "/"


def test_unreachable_sync_server_does_not_count(settings):
    c = TestClient(create_app(dataclasses.replace(settings, sync_endpoint="http://127.0.0.1:1/")))
    for _ in range(6):
        assert sign_in(c, "pw") == "/login?error=1"
