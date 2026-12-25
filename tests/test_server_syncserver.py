import dataclasses
import os
import signal
import socket
import time

import httpx
import pytest
from anki.collection import Collection
from anki.errors import NetworkError, SyncError
from cryptography.fernet import Fernet
from starlette.testclient import TestClient

from server import syncserver
from server.app import create_app
from server.hashpw import hash_password
from server.settings import Settings
from tests.syncserver import free_port, live


def env(monkeypatch, **values):
    for name in list(os.environ):
        if name.startswith("ANKI_DASHBOARD_"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("ANKI_DASHBOARD_SECRET_KEY", Fernet.generate_key().decode())
    for name, value in values.items():
        monkeypatch.setenv(f"ANKI_DASHBOARD_{name}", value)
    return Settings.from_env()


@pytest.fixture
def built_in(tmp_path):
    return Settings(sync_endpoint=f"http://127.0.0.1:{free_port()}/", sync_users=("dev:pw", "dev2:p:w,2"),
                    data=tmp_path / "data", secret_key=Fernet.generate_key().decode(), secure_cookies=False)


def desktop(tmp_path, name="desktop"):
    return Collection(str(tmp_path / f"{name}.anki2"))


def add_note(col, front):
    note = col.new_note(col.models.by_name("Basic"))
    note["Front"], note["Back"] = front, "back"
    col.add_note(note, col.decks.id("Words"))


def upload(col, url, user="dev", password="pw"):
    auth = col.sync_login(user, password, url)
    col.close_for_full_sync()
    col.full_upload_or_download(auth=auth, server_usn=None, upload=True)
    col.reopen(after_full_sync=True)
    return auth


def sync_media(col, auth):
    col.sync_media(auth)
    while col.media_sync_status().active:  # raises if the sync failed
        time.sleep(0.05)


# Settings

def test_off_unless_users_are_set(monkeypatch):
    s = env(monkeypatch)
    assert s.sync_users == () and s.sync_endpoint == "http://127.0.0.1:27701/"
    s = env(monkeypatch, SYNC_USERS="  ", SYNC_ENDPOINT="https://sync.example.com/")
    assert s.sync_users == () and s.sync_endpoint == "https://sync.example.com/"


def test_users_turn_it_on(monkeypatch):
    s = env(monkeypatch, SYNC_USERS=" dave:pa:ss,word\n ann:x ", SYNC_ENDPOINT="")
    assert s.sync_users == ("dave:pa:ss,word", "ann:x")
    assert s.sync_endpoint.startswith("http://127.0.0.1:")


@pytest.mark.parametrize("users, says", [
    ("dave", "user:password"),
    ("dave:", "user:password"),
    (":pw", "user:password"),
    ("../x:secretpw", "user:password"),
    ("..:secretpw", "user:password"),
    ("dave:secretpw dave:b", "twice"),
    ("dave:$pbkdf2-sha256$i=1$zz ann:secretpw", "hash"),
    ("dave:$pbkdf2-sha256$oops", "hash"),
])
def test_bad_users_stop_the_app_without_showing_passwords(monkeypatch, users, says):
    with pytest.raises(SystemExit) as e:
        env(monkeypatch, SYNC_USERS=users)
    assert says in str(e.value) and "secretpw" not in str(e.value)


def test_plain_and_hashed_passwords_do_not_mix(monkeypatch):
    with pytest.raises(SystemExit, match="hash"):
        env(monkeypatch, SYNC_USERS=f"dave:{hash_password('pw')} ann:pw")


def test_an_endpoint_and_users_together_are_refused(monkeypatch):
    with pytest.raises(SystemExit, match="ANKI_DASHBOARD_SYNC_ENDPOINT"):
        env(monkeypatch, SYNC_USERS="dave:pw", SYNC_ENDPOINT="https://sync.example.com/")


def test_the_server_gets_only_what_it_needs(built_in, monkeypatch):
    monkeypatch.setenv("ANKI_DASHBOARD_SECRET_KEY", "secret")
    monkeypatch.setenv("PASSWORDS_HASHED", "")  # any value, even empty, turns hashing on
    monkeypatch.setenv("SYNC_USER7", "old:user")
    monkeypatch.setenv("MAX_SYNC_PAYLOAD_MEGS", "300")
    e = syncserver.server_env(built_in)
    assert {k: v for k, v in e.items() if k.startswith("SYNC_USER")} == {"SYNC_USER1": "dev:pw", "SYNC_USER2": "dev2:p:w,2"}
    assert e["SYNC_HOST"] == "127.0.0.1" and e["SYNC_BASE"] == str(built_in.data / "sync")
    assert "PASSWORDS_HASHED" not in e and e["MAX_SYNC_PAYLOAD_MEGS"] == "300"
    assert not [k for k in e if k.startswith("ANKI_DASHBOARD_")]


# The website and devices together

def test_website_and_devices_share_one_address(built_in, tmp_path):
    with live(built_in) as url:
        col = desktop(tmp_path)
        add_note(col, "from desktop")
        (tmp_path / "desktop.media" / "a.mp3").write_bytes(b"sound" * 1000)
        auth = upload(col, url + "/")
        sync_media(col, auth)
        with httpx.Client(base_url=url, follow_redirects=True) as c:
            assert "Words" in c.post("/login", data={"username": "dev", "password": "pw"}).text
            media = built_in.data / "profiles" / "dev" / "collection.media" / "a.mp3"
            deadline = time.time() + 10
            while not media.exists() and time.time() < deadline:
                time.sleep(0.05)
            assert media.read_bytes() == b"sound" * 1000
            c.post("/settings", data={"action": "create", "name": "From the web"})
        assert col.sync_collection(auth, False).required == 0
        assert "From the web" in [d.name for d in col.decks.all_names_and_ids()]
        with pytest.raises(SyncError):
            col.sync_login("dev2", "pw", url + "/")
        assert col.sync_login("dev2", "p:w,2", url + "/").hkey
        col.close()
    assert (built_in.data / "sync" / "dev").is_dir()


def test_a_large_media_folder_syncs_both_ways(built_in, tmp_path):
    # Big enough that each batch overflows the socket buffers: 4 KB files hide a connection cut short.
    files = {f"{n}.mp3": os.urandom(30_000) for n in range(1500)}
    with live(built_in) as url:
        col = desktop(tmp_path)
        for name, data in files.items():
            (tmp_path / "desktop.media" / name).write_bytes(data)
        sync_media(col, upload(col, url + "/"))
        col.close()
        new = desktop(tmp_path, "new")
        sync_media(new, new.sync_login("dev", "pw", url + "/"))
        new.close()
    assert {f.name: f.read_bytes() for f in (tmp_path / "new.media").iterdir()} == files


def test_hashed_passwords(built_in, tmp_path):
    settings = dataclasses.replace(built_in, sync_users=(f"dev:{hash_password('pw')}",))
    with live(settings) as url:
        col = desktop(tmp_path)
        assert col.sync_login("dev", "pw", url + "/").hkey
        with pytest.raises(SyncError):
            col.sync_login("dev", "nope", url + "/")
        col.close()


def test_guessing_on_the_sync_address_is_limited(built_in, tmp_path):
    with live(built_in) as url:
        col = desktop(tmp_path)
        auth = upload(col, url + "/")
        for _ in range(5):
            with pytest.raises(SyncError):
                col.sync_login("dev", "nope", url + "/")
        with pytest.raises(NetworkError):
            col.sync_login("dev", "pw", url + "/")
        assert col.sync_collection(auth, False).required == 0  # signed-in devices carry on
        col.close()


def test_uploads_over_the_limit_are_refused_by_the_app(built_in, monkeypatch):
    monkeypatch.setenv("MAX_SYNC_PAYLOAD_MEGS", "1")
    monkeypatch.setattr(syncserver, "RETRY", 0.01)
    monkeypatch.setattr(syncserver, "COMMAND", ("false",))  # so the answer can't be the sync server's
    with TestClient(create_app(built_in)) as c:
        assert c.post("/sync/upload", content=b"x" * 2**20).status_code == 502
        for _ in range(6):  # and never counts as a password guess
            assert c.post("/sync/hostKey", content=b"x" * (2**20 + 1)).status_code == 413


def test_a_dropped_sign_in_is_not_a_guess(built_in, tmp_path):
    with live(built_in) as url:
        for _ in range(6):
            with socket.create_connection(("127.0.0.1", int(url.rpartition(":")[2]))) as s:
                s.sendall(b"POST /sync/hostKey HTTP/1.1\r\nHost: x\r\nTransfer-Encoding: chunked\r\n\r\n3\r\nabc\r\n")
                time.sleep(0.05)
        time.sleep(0.2)
        col = desktop(tmp_path)
        assert col.sync_login("dev", "pw", url + "/").hkey
        col.close()


def test_only_sync_calls_get_through(built_in, sync_server, settings):
    with TestClient(create_app(built_in)) as c:
        assert c.get("/sync/a/b").status_code == 404
        assert c.get("/sync/%2e%2e%2fhealth").status_code == 404
        assert c.get("/healthz").text == "ok"
    with TestClient(create_app(settings)) as c:  # an external server: nothing is passed on
        assert c.post("/sync/hostKey").status_code == 404
        assert c.post("/msync/begin").status_code == 404


# Staying up

def test_a_crashed_server_comes_back(built_in, monkeypatch):
    monkeypatch.setattr(syncserver, "RETRY", 0.1)
    app = create_app(built_in)
    with TestClient(app) as c:
        first = app.state.sync_server.proc.pid
        os.kill(first, signal.SIGKILL)
        deadline = time.time() + 10
        while time.time() < deadline:
            r = c.post("/login", data={"username": "dev", "password": "pw"}, follow_redirects=False)
            if r.headers["location"] == "/":
                break
            time.sleep(0.05)
        assert r.headers["location"] == "/"
        assert app.state.sync_server.proc.pid != first
        assert c.get("/healthz").status_code == 200
        last = app.state.sync_server.proc
    assert last.returncode is not None  # stopped with the app


def test_health_reports_a_server_that_will_not_start(built_in, monkeypatch):
    monkeypatch.setattr(syncserver, "RETRY", 0.01)
    monkeypatch.setattr(syncserver, "COMMAND", ("false",))
    with TestClient(create_app(built_in)) as c:
        r = c.get("/healthz")
        assert r.status_code == 503 and "sync server" in r.text
        assert c.post("/sync/meta").status_code == 502
        assert c.get("/login").status_code == 200


# Changing servers

def test_moving_to_the_built_in_server_uploads_the_website_copy(settings, built_in, tmp_path):
    app = create_app(settings)
    with TestClient(app) as c:
        c.post("/login", data={"username": "dev", "password": "pw"})
        with app.state.store.open_col("dev") as col:
            add_note(col, "kept")
        c.post("/api/sync")  # nothing is left unsynced: the old server has it all
        cookies = dict(c.cookies)
    moved = dataclasses.replace(built_in, data=settings.data, secret_key=settings.secret_key)
    with live(moved) as url:
        r = httpx.get(url, cookies=cookies)  # still signed in: same user and password
        assert 'class="banner"' not in r.text
        col = desktop(tmp_path)
        auth = col.sync_login("dev", "pw", url + "/")
        col.close_for_full_sync()
        col.full_upload_or_download(auth=auth, server_usn=None, upload=False)
        col.reopen(after_full_sync=True)
        assert col.find_notes("front:kept")
        col.close()


def test_a_changed_password_asks_to_sign_in_again(built_in):
    with TestClient(create_app(built_in)) as c:
        c.post("/login", data={"username": "dev", "password": "pw"})
        cookies = dict(c.cookies)
    changed = dataclasses.replace(built_in, sync_users=("dev:new",))
    with TestClient(create_app(changed), cookies=cookies) as c:
        assert "sign in again" in c.get("/").text
        assert 'class="banner"' not in c.post("/login", data={"username": "dev", "password": "new"}).text


def test_footer_shows_the_anki_version(settings):
    from anki.buildinfo import version
    assert f"Anki {version}" in TestClient(create_app(settings)).get("/login").text
