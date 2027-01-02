# tests/test_server_importdeck.py
import asyncio
import shutil
import socket
import threading
import time
import zipfile

import pytest
from anki.collection import Collection

from server import importdeck
from server.decks import other_decks
from server.importdeck import (CHUNK, Busy, DeckImportError, Imported, Job, Jobs, add_deck,
                              check_url, clear_temp, download, import_apkg, receive, temp_path, validate)
from server.profiles import ProfileStore
from server.sync import login, sync
from tests.factory import make_apkg
from tests.webserver import serve


def fake_dns(monkeypatch, ip):
    family = socket.AF_INET6 if ":" in ip else socket.AF_INET
    monkeypatch.setattr(socket, "getaddrinfo",
                        lambda host, port, **kw: [(family, socket.SOCK_STREAM, 6, "", (ip, port))])


@pytest.fixture
def web():
    servers = []

    def start(routes):
        srv, base = serve(routes)
        servers.append(srv)
        return base
    yield start
    for srv in servers:
        srv.shutdown()


@pytest.fixture
def loopback_ok(monkeypatch):
    """The test server is on 127.0.0.1; let only that address through."""
    monkeypatch.setattr(importdeck, "is_public", lambda ip: ip == "127.0.0.1")


def test_check_url_allows_public(monkeypatch):
    fake_dns(monkeypatch, "140.82.112.3")
    assert check_url(" https://github.com/x/y.apkg ") == "https://github.com/x/y.apkg"


@pytest.mark.parametrize("url", ["ftp://example.com/a.apkg", "file:///etc/passwd", "not a url", "https://"])
def test_check_url_refuses_other_schemes(url):
    with pytest.raises(DeckImportError, match="That link isn't allowed."):
        check_url(url)


@pytest.mark.parametrize("ip", ["127.0.0.1", "10.0.0.5", "192.168.1.10", "169.254.169.254",
                                "100.64.0.1", "224.0.0.1", "0.0.0.0", "::1", "fd00::1"])
def test_check_url_refuses_internal_addresses(monkeypatch, ip):
    fake_dns(monkeypatch, ip)
    with pytest.raises(DeckImportError, match="That link isn't allowed."):
        check_url("https://deck.example/a.apkg")


def test_check_url_unknown_host(monkeypatch):
    def boom(*a, **k):
        raise socket.gaierror("nope")
    monkeypatch.setattr(socket, "getaddrinfo", boom)
    with pytest.raises(DeckImportError, match="Couldn't download: can't find deck.example."):
        check_url("https://deck.example/a.apkg")


def test_download_streams_with_progress(tmp_path, web, loopback_ok):
    body = b"x" * 200_000
    base = web({"/d.apkg": (200, {}, body)})
    seen = []
    download(f"{base}/d.apkg", tmp_path / "out", 10**6, lambda d, t: seen.append((d, t)))
    assert (tmp_path / "out").read_bytes() == body
    assert seen[-1] == (200_000, 200_000)


def test_download_follows_redirects(tmp_path, web, loopback_ok):
    base = web({"/a": (302, {"Location": "/d.apkg"}, b""), "/d.apkg": (200, {}, b"deck")})
    download(f"{base}/a", tmp_path / "out", 10**6, lambda d, t: None)
    assert (tmp_path / "out").read_bytes() == b"deck"


def test_download_checks_each_redirect(tmp_path, web, loopback_ok):
    base = web({"/a": (302, {"Location": "http://10.0.0.1/d.apkg"}, b"")})
    with pytest.raises(DeckImportError, match="That link isn't allowed."):
        download(f"{base}/a", tmp_path / "out", 10**6, lambda d, t: None)


def test_download_too_many_redirects(tmp_path, web, loopback_ok):
    base = web({"/a": (302, {"Location": "/a"}, b"")})
    with pytest.raises(DeckImportError, match="too many redirects"):
        download(f"{base}/a", tmp_path / "out", 10**6, lambda d, t: None)


def test_download_ignores_proxy_env(tmp_path, web, loopback_ok, monkeypatch):
    # A proxy would resolve the host itself, skipping check_url; env must not route us.
    for var in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        monkeypatch.setenv(var, "http://127.0.0.1:9")
    base = web({"/d.apkg": (200, {}, b"deck")})
    download(f"{base}/d.apkg", tmp_path / "out", 10**6, lambda d, t: None)
    assert (tmp_path / "out").read_bytes() == b"deck"


def test_download_error_status(tmp_path, web, loopback_ok):
    base = web({})
    with pytest.raises(DeckImportError, match="Couldn't download: the server answered 404."):
        download(f"{base}/gone.apkg", tmp_path / "out", 10**6, lambda d, t: None)


def test_download_over_cap(tmp_path, web, loopback_ok):
    base = web({"/d.apkg": (200, {}, b"x" * 5000)})
    with pytest.raises(DeckImportError, match="That file is over"):
        download(f"{base}/d.apkg", tmp_path / "out", 1000, lambda d, t: None)


def test_download_streaming_cap_without_content_length(tmp_path, web, loopback_ok):
    # No Content-Length, so the cap is only enforced while streaming (_save).
    base = web({"/d.apkg": (200, {"Content-Length": ""}, b"x" * (CHUNK * 3))})
    seen = []
    with pytest.raises(DeckImportError, match="That file is over"):
        download(f"{base}/d.apkg", tmp_path / "out", CHUNK * 2, lambda d, t: seen.append((d, t)))
    assert seen and all(t is None for _, t in seen)


def test_receive_writes_and_enforces_cap(tmp_path):
    async def chunks(n):
        for _ in range(n):
            yield b"x" * 100
    asyncio.run(receive(chunks(3), tmp_path / "ok", 1000))
    assert (tmp_path / "ok").read_bytes() == b"x" * 300
    with pytest.raises(DeckImportError, match="That file is over"):
        asyncio.run(receive(chunks(20), tmp_path / "big", 1000))


def test_validate(tmp_path):
    validate(make_apkg(tmp_path))
    (tmp_path / "text.apkg").write_text("hello")
    with zipfile.ZipFile(tmp_path / "empty.apkg", "w") as z:
        z.writestr("readme.txt", "hi")
    for name in ("text.apkg", "empty.apkg", "missing.apkg"):
        with pytest.raises(DeckImportError, match=r"That isn't an Anki deck \(.apkg\)."):
            validate(tmp_path / name)


def test_import_apkg_and_again(tmp_path):
    col = Collection(str(tmp_path / "c.anki2"))
    apkg = make_apkg(tmp_path)
    added = import_apkg(col, apkg)
    assert added == Imported(["Kaishi Test"], 2)
    assert added.message() == "Added Kaishi Test (2 cards)."
    assert added.message(later=True) == "Added Kaishi Test (2 cards); it will sync later."
    assert [d["name"] for d in other_decks(col)] == ["Kaishi Test"]
    assert import_apkg(col, apkg) == Imported(["Kaishi Test"], 2)  # an update, not a copy
    assert col.note_count() == 2
    col.close()


def test_imported_message_one_card():
    assert Imported(["A", "B"], 1).message() == "Added A, B (1 card)."


def test_failed_import_leaves_collection_alone(tmp_path):
    col = Collection(str(tmp_path / "c.anki2"))
    bad = tmp_path / "bad.apkg"
    with zipfile.ZipFile(bad, "w") as z:
        z.writestr("collection.anki21b", b"garbage")
        z.writestr("meta", b"\x08\x03")
    validate(bad)  # looks like a deck
    before = [d.name for d in col.decks.all_names_and_ids()]
    with pytest.raises(DeckImportError, match="Import failed: "):
        import_apkg(col, bad)
    assert [d.name for d in col.decks.all_names_and_ids()] == before
    assert col.note_count() == 0
    col.close()


def wait(job, timeout=60):
    end = time.time() + timeout
    while not job.finished and time.time() < end:
        time.sleep(0.05)
    assert job.finished


def test_jobs_run_one_at_a_time():
    jobs = Jobs()
    gate = threading.Event()
    job = jobs.start("dev", lambda j: gate.wait(10) and "Added it.")
    assert jobs.running("dev") and jobs.get("dev") is job
    with pytest.raises(Busy, match="An import is already running."):
        jobs.start("dev", lambda j: "again")
    wait(jobs.start("dev2", lambda j: "other user"))  # other users are not blocked
    gate.set()
    wait(job)
    assert job.as_dict() == {"stage": "done", "done": 0, "total": None,
                             "message": "Added it.", "finished": True}
    assert not jobs.running("dev")
    assert jobs.get("nobody") is None


def test_jobs_report_errors():
    jobs = Jobs()
    def known(j):
        raise DeckImportError("That link isn't allowed.")
    def unknown(j):
        raise RuntimeError("boom")
    job = jobs.start("dev", known)
    wait(job)
    assert (job.stage, job.message) == ("error", "That link isn't allowed.")
    job = jobs.start("dev", unknown)
    wait(job)
    assert (job.stage, job.message) == ("error", "Import failed.")


def test_temp_paths(settings):
    a, b = temp_path(settings, "dev"), temp_path(settings, "dev")
    assert a != b and a.parent == settings.data / "imports" / "dev" and a.parent.is_dir()
    a.write_text("x")
    clear_temp(settings)
    assert not (settings.data / "imports").exists()
    clear_temp(settings)  # nothing there is fine


@pytest.fixture
def dev(settings):
    store = ProfileStore(settings)
    login(store, settings, "dev", "pw")
    sync(store, settings, "dev")
    yield store
    store.close_all()


def test_add_deck_from_upload_syncs(tmp_path, settings, dev):
    path = temp_path(settings, "dev")
    shutil.copy(make_apkg(tmp_path), path)
    job = Job()
    assert add_deck(dev, settings, "dev", job, path) == "Added Kaishi Test (2 cards)."
    assert job.stage == "syncing" and not path.exists()
    with dev.open_col("dev") as col:
        assert "Kaishi Test" in [d["name"] for d in other_decks(col)]
    assert sync(dev, settings, "dev") == "none"  # already on the sync server


def test_add_deck_from_link(tmp_path, settings, dev, web, monkeypatch):
    monkeypatch.setattr(importdeck, "is_public", lambda ip: True)
    base = web({"/k.apkg": (200, {}, make_apkg(tmp_path).read_bytes())})
    path = temp_path(settings, "dev")
    job = Job()
    assert add_deck(dev, settings, "dev", job, path, url=f"{base}/k.apkg") == "Added Kaishi Test (2 cards)."
    assert job.done == job.total and job.total > 0 and not path.exists()


def test_add_deck_sync_failure_still_adds(tmp_path, settings, dev, monkeypatch):
    def down(*a, **k):
        raise OSError("down")
    monkeypatch.setattr(importdeck, "sync", down)
    path = temp_path(settings, "dev")
    shutil.copy(make_apkg(tmp_path), path)
    assert add_deck(dev, settings, "dev", Job(), path) == "Added Kaishi Test (2 cards); it will sync later."


def test_add_deck_reports_deferred_sync(tmp_path, settings, dev):
    dev.review_heartbeat("dev", "review-tab")
    path = temp_path(settings, "dev")
    shutil.copy(make_apkg(tmp_path), path)

    assert add_deck(dev, settings, "dev", Job(), path) == "Added Kaishi Test (2 cards); it will sync later."


def test_add_deck_bad_file_cleans_up(settings, dev):
    path = temp_path(settings, "dev")
    path.write_text("hello")
    with pytest.raises(DeckImportError, match="That isn't an Anki deck"):
        add_deck(dev, settings, "dev", Job(), path)
    assert not path.exists()


def test_add_deck_stops_media_sync_before_sync(tmp_path, settings, dev, monkeypatch):
    calls = []
    monkeypatch.setattr(importdeck, "_stop_media", lambda col: calls.append("stop"))
    monkeypatch.setattr(importdeck, "sync", lambda *a, **k: calls.append("sync") or "none")
    path = temp_path(settings, "dev")
    shutil.copy(make_apkg(tmp_path), path)
    add_deck(dev, settings, "dev", Job(), path)
    assert calls == ["stop", "sync"]


def test_import_apkg_empty_deck_is_an_error(tmp_path, settings, dev):
    from anki.collection import ExportAnkiPackageOptions
    from anki.collection import DeckIdLimit
    src = Collection(str(tmp_path / "empty-src.anki2"))
    did = src.decks.id("Empty")
    out = tmp_path / "empty.apkg"
    src.export_anki_package(
        out_path=str(out),
        options=ExportAnkiPackageOptions(with_scheduling=False, with_deck_configs=True,
                                         with_media=True, legacy=False),
        limit=DeckIdLimit(did))
    src.close()
    with dev.open_col("dev") as col, pytest.raises(DeckImportError, match="no cards"):
        import_apkg(col, out)
