# tests/test_server_app.py
import dataclasses
import threading
import time

from starlette.testclient import TestClient

from server.app import create_app
from tests.factory import make_apkg
from tests.webserver import serve


def test_sign_in_and_deck_list(settings):
    c = TestClient(create_app(settings))
    assert c.get("/", follow_redirects=False).headers["location"] == "/login"
    r = c.post("/login", data={"username": "dev", "password": "nope"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login?error=1"  # no form resubmission
    assert "Wrong username or password" in c.get("/login?error=1").text
    r = c.post("/login", data={"username": "dev", "password": "pw"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/"
    assert c.get("/login", follow_redirects=False).headers["location"] == "/"  # Back skips the form
    r = c.post("/login", data={"username": "dev", "password": "pw"})
    assert r.status_code == 200 and "No decks in this account yet." in r.text  # nothing is added for you
    assert 'action="/logout"' in r.text and "Sign out" in r.text and "👤 dev<" in r.text
    assert c.get("/course/school", follow_redirects=False).headers["location"] == "/"  # old dashboards
    assert c.get("/healthz").text == "ok"
    c.post("/logout")
    assert c.get("/", follow_redirects=False).status_code in (302, 307)


def test_deck_list_survives_sync_server_down(settings, sync_server, monkeypatch):
    c = TestClient(create_app(settings))
    c.post("/login", data={"username": "dev", "password": "pw"})
    import server.app as app_mod
    def boom(*a, **k):
        raise OSError("down")
    monkeypatch.setattr(app_mod, "sync", boom)
    r = c.get("/")
    assert r.status_code == 200 and "will sync later" in r.text


def _upload(settings, tmp_path, build):
    """Replace dev's server collection with one made by build(col)."""
    from anki.collection import Collection
    other = Collection(str(tmp_path / "other.anki2"))
    build(other)
    auth = other.sync_login("dev", "pw", settings.sync_endpoint)
    other.sync_collection(auth, False)
    other.close_for_full_sync()
    other.full_upload_or_download(auth=auth, server_usn=None, upload=True)
    other.close()


def _due_deck(store, user):
    """Add a "Due Deck" with one review card due today to user's local collection."""
    with store.open_col(user) as col:
        n = col.new_note(col.models.by_name("Basic"))
        n["Front"], n["Back"] = "q", "a"
        col.add_note(n, col.decks.id("Due Deck"))
        card = n.cards()[0]
        card.type = card.queue = 2
        card.ivl, card.due = 3, col.sched.today
        col.update_card(card)


def test_home_sync_does_not_clear_undo_while_review_is_open(settings):
    app = create_app(settings)
    reviewer = TestClient(app)
    reviewer.post("/login", data={"username": "dev", "password": "pw"})
    _due_deck(app.state.store, "dev")
    with app.state.store.open_col("dev") as col:
        did = col.decks.id_for_name("Due Deck")

    assert reviewer.post("/api/decks/review/active", json={"id": "review-tab"}).status_code == 200
    card = reviewer.get(f"/api/decks/{did}/next").json()["card"]
    assert reviewer.post("/api/decks/answer", json={"cid": card["cid"], "rating": 3, "ms": 1000}).status_code == 200

    another_tab = TestClient(app)
    another_tab.cookies.update(reviewer.cookies)
    home = another_tab.get("/")
    assert "Sync paused while review is open." in home.text
    with app.state.store.open_col("dev") as col:
        assert col.undo_status().undo == col.tr.actions_answer_card()

    closed = reviewer.post("/api/decks/review/end", json={"id": "review-tab"})
    assert closed.status_code == 200
    another_tab.get("/")
    with app.state.store.open_col("dev") as col:
        assert not col.undo_status().undo


def test_review_answer_protects_undo_without_a_heartbeat(settings):
    app = create_app(settings)
    with TestClient(app) as client:
        client.post("/login", data={"username": "dev", "password": "pw"})
        _due_deck(app.state.store, "dev")
        with app.state.store.open_col("dev") as col:
            did = col.decks.id_for_name("Due Deck")
        card = client.get(f"/api/decks/{did}/next").json()["card"]

        answer = client.post("/api/decks/answer", headers={"X-Review-Id": "review-tab"}, json={
            "cid": card["cid"], "rating": 3, "ms": 1000,
        })
        assert answer.is_success
        assert client.post("/api/sync").json()["status"] == "deferred"
        with app.state.store.open_col("dev") as col:
            assert col.undo_status().undo == col.tr.actions_answer_card()


def test_late_review_heartbeat_does_not_pause_sync_again(settings):
    app = create_app(settings)
    with TestClient(app) as client:
        client.post("/login", data={"username": "dev", "password": "pw"})
        tab = {"id": "review-tab"}
        client.post("/api/decks/review/active", json=tab).raise_for_status()
        client.post("/api/decks/review/end", json=tab).raise_for_status()
        client.post("/api/decks/review/active", json=tab).raise_for_status()

        assert client.post("/api/sync").json()["status"] == "none"


def test_subdecks_with_their_own_note_type(settings, tmp_path):
    def japanese(col):
        mm = col.models
        m = mm.new("Kanji")
        for f in ("Kanji", "Meaning"):
            mm.add_field(m, mm.new_field(f))
        t = mm.new_template("Card 1")
        t["qfmt"], t["afmt"] = "{{Kanji}}", "{{FrontSide}}<hr>{{Meaning}}"
        mm.add_template(m, t)
        mm.add(m)
        n = col.new_note(mm.by_name("Kanji"))
        n["Kanji"], n["Meaning"] = "一", "one"
        col.add_note(n, col.decks.id("Japanese::Kanji"))
    _upload(settings, tmp_path, japanese)
    c = TestClient(create_app(settings))
    r = c.post("/login", data={"username": "dev", "password": "pw"})
    assert "Japanese" in r.text and "Kanji" in r.text
    did = int(r.text.split("/study/deck/")[1].split('"')[0])
    nxt = c.get(f"/api/decks/{did}/next").json()
    assert nxt["counts"]["new"] == 1 and "一" in nxt["card"]["question"]
    assert [ch["name"] for ch in nxt["card"]["choices"]] == ["Again", "Hard", "Good", "Easy"]


def test_empty_decks_are_left_out(settings, tmp_path):
    def empty_deck(col):  # a deck with no cards: nothing to show
        n = col.new_note(col.models.by_name("Basic"))
        n["Front"] = "x"
        col.add_note(n, col.decks.id("Spanish"))
        col.remove_notes([n.id])
    _upload(settings, tmp_path, empty_deck)
    r = TestClient(create_app(settings)).post("/login", data={"username": "dev", "password": "pw"})
    assert r.status_code == 200 and "Spanish" not in r.text and "No decks in this account yet." in r.text


def test_media_files_are_served_safely(settings, tmp_path):
    import dataclasses
    media = tmp_path / "media"
    media.mkdir()
    (media / "大人_b.mp3").write_bytes(b"ID3")
    (media / "notes.txt").write_text("secret")
    c = TestClient(create_app(dataclasses.replace(settings, media_dir=media)))
    assert c.get("/media/大人_b.mp3").status_code == 401
    c.post("/login", data={"username": "dev", "password": "pw"})
    assert c.get("/media/大人_b.mp3").content == b"ID3"
    assert c.get("/media/notes.txt").status_code == 404
    assert c.get("/media/..%2Fsecret.mp3").status_code == 404


def test_signed_media_works_without_the_cookie(settings, sync_server, tmp_path):
    # The card frame runs deck scripts in an isolated origin, which doesn't send the sign-in cookie.
    import dataclasses
    _upload(settings, tmp_path, _french)
    media = tmp_path / "media"
    media.mkdir()
    (media / "font.woff2").write_bytes(b"wOF2")
    (media / "_deck.js").write_text("1")
    c = TestClient(create_app(dataclasses.replace(settings, media_dir=media)))
    r = c.post("/login", data={"username": "dev", "password": "pw"})
    did = int(r.text.split("/study/deck/")[1].split('"')[0])
    base = c.get(f"/api/decks/{did}/next").json()["media"]
    assert base.startswith("/media/t/") and base.endswith("/")
    c.post("/logout")
    r = c.get(base + "font.woff2")
    assert r.content == b"wOF2" and r.headers["access-control-allow-origin"] == "*"
    assert c.get(base + "_deck.js").status_code == 200
    assert c.get("/media/t/forged/font.woff2").status_code == 401
    assert c.get(base + "notes.txt").status_code == 404


def _french(col):
    basic = col.models.by_name("Basic")
    did = col.decks.id("French")
    n = col.new_note(basic)
    n["Front"], n["Back"] = "chat", "cat"
    col.add_note(n, did)


def test_other_decks_tab_and_review(settings, sync_server, tmp_path):
    _upload(settings, tmp_path, _french)
    c = TestClient(create_app(settings))
    r = c.post("/login", data={"username": "dev", "password": "pw"})
    assert "/study/deck/" in r.text and "French" in r.text
    did = int(r.text.split("/study/deck/")[1].split('"')[0])
    page = c.get(f"/study/deck/{did}")
    assert page.status_code == 200 and f'data-did="{did}"' in page.text and "French" in page.text
    nxt = c.get(f"/api/decks/{did}/next").json()
    assert nxt["counts"]["new"] == 1 and "chat" in nxt["card"]["question"]
    assert c.post("/api/decks/typed", json={"cid": nxt["card"]["cid"], "typed": "x"}).json() == {"html": ""}
    assert c.post("/api/decks/typed", json={"cid": "1", "typed": "x"}).status_code == 400
    ok = c.post("/api/decks/answer", json={"cid": nxt["card"]["cid"], "rating": 3, "ms": 2000})
    assert ok.json() == {"ok": True}
    assert c.get(f"/api/decks/{did}/next").json()["counts"]["new"] == 0
    assert c.post("/api/decks/undo", json={}).json() == {"undone": True}
    assert c.get(f"/api/decks/{did}/next").json()["card"]["cid"] == nxt["card"]["cid"]
    assert c.post("/api/decks/undo", json={}).json() == {"undone": False}
    cid = nxt["card"]["cid"]
    for bad in ({"cid": "1", "action": "bury"}, {"cid": cid, "action": "delete"}, {"cid": cid, "action": "flag", "flag": 8}):
        assert c.post("/api/cards/action", json=bad).status_code == 400
    assert c.post("/api/cards/action", json={"cid": 1, "action": "bury"}).status_code == 404
    assert c.post("/api/cards/action", json={"cid": cid, "action": "flag", "flag": 1}).json() == {"ok": True, "status": "New"}
    assert c.get(f"/api/decks/{did}/next").json()["card"]["flag"] == 1
    assert c.post("/api/cards/action", json={"cid": cid, "action": "suspend"}).json() == {"ok": True, "status": "Suspended"}
    assert c.get(f"/api/decks/{did}/next").json()["card"] is None
    assert c.post("/api/decks/answer", json={"cid": 1, "rating": 9, "ms": 0}).status_code == 400


def test_card_actions(settings, sync_server, tmp_path):
    _upload(settings, tmp_path, _french)
    c = TestClient(create_app(settings))
    assert c.post("/api/cards/action", json={"cid": 1, "action": "reset"}).status_code == 401
    r = c.post("/login", data={"username": "dev", "password": "pw"})
    did = int(r.text.split("/study/deck/")[1].split('"')[0])
    cid = c.get(f"/api/decks/{did}/next").json()["card"]["cid"]

    def act(action, card=cid, **extra):
        return c.post("/api/cards/action", json={"cid": card, "action": action, **extra})
    for bad in ({"action": "due"}, {"action": "due", "days": 5}, {"action": "mark"}, {"action": "mark", "on": 1}):
        assert act(**bad).status_code == 400, bad
    r = act("due", days="soon")
    assert r.status_code == 400 and r.json() == {"error": "Enter days as 5 or 5-7."}
    for action, extra in {"bury-note": {}, "suspend-note": {}, "due": {"days": "5"}, "reset": {}, "mark": {"on": True}}.items():
        assert act(action, card=1, **extra).status_code == 404, action
        assert act(action, **extra).json()["ok"] is True, action
        assert c.post("/api/decks/undo", json={}).json() == {"undone": True}, action
    assert act("mark", on=True).json()["ok"] and c.get(f"/api/decks/{did}/next").json()["card"]["marked"] is True
    assert act("mark", on=False).json()["ok"] and c.get(f"/api/decks/{did}/next").json()["card"]["marked"] is False


def test_card_info(settings, sync_server, tmp_path):
    _upload(settings, tmp_path, _french)
    c = TestClient(create_app(settings))
    assert c.get("/api/cards/1/info").status_code == 401
    r = c.post("/login", data={"username": "dev", "password": "pw"})
    did = int(r.text.split("/study/deck/")[1].split('"')[0])
    cid = c.get(f"/api/decks/{did}/next").json()["card"]["cid"]
    info = c.get(f"/api/cards/{cid}/info").json()
    assert ["Deck", "French"] in info["rows"] and info["history"] == []
    assert c.get("/api/cards/1/info").status_code == 404


def test_custom_study(settings, sync_server, tmp_path):
    _upload(settings, tmp_path, _french)
    c = TestClient(create_app(settings))
    assert c.get("/api/decks/1/study").status_code == c.post("/api/decks/1/study", json={}).status_code == 401
    r = c.post("/login", data={"username": "dev", "password": "pw"})
    did = int(r.text.split("/study/deck/")[1].split('"')[0])
    url, good = f"/api/decks/{did}/study", {"kind": "cram", "amount": 100, "tags": []}
    assert c.get(url).json() == {"tags": []}
    for bad in ({"kind": 1}, {"amount": "5"}, {"amount": True}, {"amount": 1.5}, {"tags": "verb"}, {"tags": [1]}, {"tags": None}):
        assert c.post(url, json={**good, **bad}).status_code == 400, bad
    r = c.post(url, json={**good, "amount": 0})
    assert r.status_code == 400 and r.json() == {"error": "Enter a number from 1 to 9999."}
    r = c.post(url, json={**good, "tags": ["nope"]})
    assert r.status_code == 400 and r.json() == {"error": "No cards matched the criteria you provided."}
    assert c.get("/api/decks/5/study").status_code == c.post("/api/decks/5/study", json=good).status_code == 404
    session = c.post(url, json=good).json()["did"]
    assert "Custom Study Session" in c.get(f"/study/deck/{session}").text
    assert c.get(f"/api/decks/{session}/next").json()["card"]


def test_media_gets_csp(settings, sync_server, tmp_path):
    import dataclasses
    media = tmp_path / "media"
    media.mkdir()
    (media / "pic.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>")
    c = TestClient(create_app(dataclasses.replace(settings, media_dir=media)))
    c.post("/login", data={"username": "dev", "password": "pw"})
    r = c.get("/media/pic.svg")
    assert r.status_code == 200
    assert "default-src 'none'" in r.headers["content-security-policy"]
    assert r.headers["x-content-type-options"] == "nosniff"


def test_decks_page_hide_show_delete(settings, sync_server, tmp_path):
    _upload(settings, tmp_path, _french)
    c = TestClient(create_app(settings))
    r = c.post("/login", data={"username": "dev", "password": "pw"})
    did = int(r.text.split("/study/deck/")[1].split('"')[0])
    c.post("/settings", data={"action": "hide", "did": str(did)})
    assert "/study/deck/" not in c.get("/").text
    assert "French" in c.get("/settings").text  # still listed for showing again
    c.post("/settings", data={"action": "show", "did": str(did)})
    assert f"/study/deck/{did}" in c.get("/").text
    r = c.post("/settings", data={"action": "delete", "did": str(did)}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/settings?msg=Deleted."
    assert "French" not in c.get("/settings").text


def test_media_comes_from_profile(settings, sync_server):
    app = create_app(settings)
    with TestClient(app) as c:
        c.post("/login", data={"username": "dev", "password": "pw"})
        media = app.state.store.media_dir("dev")
        media.mkdir(exist_ok=True)
        (media / "own.mp3").write_bytes(b"ID3")
        assert c.get("/media/own.mp3").status_code == 200
        c.post("/logout")
        assert c.get("/media/own.mp3").status_code == 401


def test_login_page_is_plain_english(settings):
    r = TestClient(create_app(settings)).get("/login", headers={"Accept-Language": "ja-JP,ja;q=0.9"})
    assert '<html lang="en">' in r.text and "Anki Dashboard" in r.text and "Ed" not in r.text and "サインイン" not in r.text
    assert "setTheme" in r.text  # the shared theme


def test_pages_show_the_build_version(settings):
    import dataclasses
    c = TestClient(create_app(dataclasses.replace(settings, version="a3eb2a0")))
    assert "a3eb2a0 · Anki " in c.get("/login").text
    assert "a3eb2a0 · Anki " in c.post("/login", data={"username": "dev", "password": "pw"}).text


RAW = {"Content-Type": "application/octet-stream"}


def _dev(settings):
    c = TestClient(create_app(settings))
    c.post("/login", data={"username": "dev", "password": "pw"})
    return c


def _finish(c, timeout=60):
    end = time.time() + timeout
    while time.time() < end:
        s = c.get("/settings/import").json()
        if s.get("finished"):
            return s
        time.sleep(0.1)
    raise AssertionError("import did not finish")


def test_add_deck_by_upload(settings, tmp_path):
    c = _dev(settings)
    assert c.get("/settings/import").json() == {"stage": None}
    r = c.post("/settings/import", content=make_apkg(tmp_path).read_bytes(), headers=RAW)
    assert r.status_code == 202 and r.json() == {"ok": True}
    s = _finish(c)
    assert (s["stage"], s["message"]) == ("done", "Added Kaishi Test (2 cards).")
    assert "Kaishi Test" in c.get("/settings").text
    assert not list((settings.data / "imports" / "dev").iterdir())


def test_add_deck_refuses_bad_uploads(settings):
    c = _dev(settings)
    r = c.post("/settings/import", content=b"hello", headers=RAW)
    assert r.status_code == 400 and r.json()["error"] == "That isn't an Anki deck (.apkg)."
    assert c.get("/settings/import").json() == {"stage": None}


def test_add_deck_refuses_big_uploads(settings):
    c = _dev(dataclasses.replace(settings, import_max_mb=0))
    r = c.post("/settings/import", content=b"x" * 10, headers=RAW)
    assert r.status_code == 400 and r.json()["error"] == "That file is over 0 MB."


def test_add_deck_by_link(settings, tmp_path, monkeypatch):
    import server.importdeck as importdeck
    monkeypatch.setattr(importdeck, "is_public", lambda ip: True)
    srv, base = serve({"/k.apkg": (200, {}, make_apkg(tmp_path).read_bytes())})
    try:
        c = _dev(settings)
        assert c.post("/settings/import", data={"url": f"{base}/k.apkg"}).status_code == 202
        assert _finish(c)["message"] == "Added Kaishi Test (2 cards)."
    finally:
        srv.shutdown()


def test_add_deck_refuses_bad_links(settings):
    c = _dev(settings)
    r = c.post("/settings/import", data={"url": "http://127.0.0.1:1/x.apkg"})
    assert r.status_code == 400 and r.json()["error"] == "That link isn't allowed."
    r = c.post("/settings/import", data={"url": " "})
    assert r.status_code == 400 and r.json()["error"] == "Paste a link or pick a file."


def test_one_deck_import_at_a_time(settings, tmp_path, monkeypatch):
    import server.app as app_mod
    gate = threading.Event()
    monkeypatch.setattr(app_mod, "add_deck", lambda *a, **k: gate.wait(10) and "Added nothing.")
    c = _dev(settings)
    body = make_apkg(tmp_path).read_bytes()
    assert c.post("/settings/import", content=body, headers=RAW).status_code == 202
    r = c.post("/settings/import", content=body, headers=RAW)
    assert r.status_code == 409 and r.json()["error"] == "An import is already running."
    gate.set()
    assert _finish(c)["message"] == "Added nothing."
    assert len(list((settings.data / "imports" / "dev").iterdir())) == 1  # the refused upload was never saved


def test_deck_import_needs_sign_in(settings):
    c = TestClient(create_app(settings))
    assert c.get("/settings/import").status_code == 401
    assert c.post("/settings/import", data={"url": "https://example.com/a.apkg"}).status_code == 401


def test_start_up_clears_leftover_imports(settings):
    left = settings.data / "imports" / "dev" / "old.apkg"
    left.parent.mkdir(parents=True)
    left.write_text("x")
    create_app(settings)
    assert not left.exists()


RAW = {"Content-Type": "application/octet-stream"}


def _dev(settings):
    c = TestClient(create_app(settings))
    c.post("/login", data={"username": "dev", "password": "pw"})
    return c


def _finish(c, timeout=60):
    end = time.time() + timeout
    while time.time() < end:
        s = c.get("/settings/import").json()
        if s.get("finished"):
            return s
        time.sleep(0.1)
    raise AssertionError("import did not finish")


def test_add_deck_by_upload(settings, tmp_path):
    c = _dev(settings)
    assert c.get("/settings/import").json() == {"stage": None}
    r = c.post("/settings/import", content=make_apkg(tmp_path).read_bytes(), headers=RAW)
    assert r.status_code == 202 and r.json() == {"ok": True}
    s = _finish(c)
    assert (s["stage"], s["message"]) == ("done", "Added Kaishi Test (2 cards).")
    assert "Kaishi Test" in c.get("/settings").text
    assert not list((settings.data / "imports" / "dev").iterdir())


def test_add_deck_refuses_bad_uploads(settings):
    c = _dev(settings)
    r = c.post("/settings/import", content=b"hello", headers=RAW)
    assert r.status_code == 400 and r.json()["error"] == "That isn't an Anki deck (.apkg)."
    assert c.get("/settings/import").json() == {"stage": None}


def test_add_deck_refuses_big_uploads(settings):
    c = _dev(dataclasses.replace(settings, import_max_mb=0))
    r = c.post("/settings/import", content=b"x" * 10, headers=RAW)
    assert r.status_code == 400 and r.json()["error"] == "That file is over 0 MB."


def test_add_deck_by_link(settings, tmp_path, monkeypatch):
    import server.importdeck as importdeck
    monkeypatch.setattr(importdeck, "is_public", lambda ip: True)
    srv, base = serve({"/k.apkg": (200, {}, make_apkg(tmp_path).read_bytes())})
    try:
        c = _dev(settings)
        assert c.post("/settings/import", data={"url": f"{base}/k.apkg"}).status_code == 202
        assert _finish(c)["message"] == "Added Kaishi Test (2 cards)."
    finally:
        srv.shutdown()


def test_add_deck_refuses_bad_links(settings):
    c = _dev(settings)
    r = c.post("/settings/import", data={"url": "http://127.0.0.1:1/x.apkg"})
    assert r.status_code == 400 and r.json()["error"] == "That link isn't allowed."
    r = c.post("/settings/import", data={"url": " "})
    assert r.status_code == 400 and r.json()["error"] == "Paste a link or pick a file."


def test_one_deck_import_at_a_time(settings, tmp_path, monkeypatch):
    import server.app as app_mod
    gate = threading.Event()
    monkeypatch.setattr(app_mod, "add_deck", lambda *a, **k: gate.wait(10) and "Added nothing.")
    c = _dev(settings)
    body = make_apkg(tmp_path).read_bytes()
    assert c.post("/settings/import", content=body, headers=RAW).status_code == 202
    r = c.post("/settings/import", content=body, headers=RAW)
    assert r.status_code == 409 and r.json()["error"] == "An import is already running."
    gate.set()
    assert _finish(c)["message"] == "Added nothing."
    assert len(list((settings.data / "imports" / "dev").iterdir())) == 1  # the refused upload was never saved


def test_deck_import_needs_sign_in(settings):
    c = TestClient(create_app(settings))
    assert c.get("/settings/import").status_code == 401
    assert c.post("/settings/import", data={"url": "https://example.com/a.apkg"}).status_code == 401


def test_start_up_clears_leftover_imports(settings):
    left = settings.data / "imports" / "dev" / "old.apkg"
    left.parent.mkdir(parents=True)
    left.write_text("x")
    create_app(settings)
    assert not left.exists()


def test_decks_page_has_add_a_deck(settings):
    text = _dev(settings).get("/settings").text
    assert "Add a deck" in text and 'id="impf"' in text and 'accept=".apkg"' in text
    assert text.index("Add a deck") < text.index("<h2>Decks</h2>") and "Courses" not in text


def test_deck_list_and_limits(settings, sync_server, tmp_path):
    _upload(settings, tmp_path, _french)
    c = TestClient(create_app(settings))
    r = c.post("/login", data={"username": "dev", "password": "pw"})
    did = int(r.text.split("/study/deck/")[1].split('"')[0])
    assert f'href="/settings/deck/{did}">Options</a>' in c.get("/settings").text
    url = f"/settings/deck/{did}"
    assert "Daily Limits" in c.get(url).text
    form = {"new_tab": "deck", "new_deck": "0", "review_tab": "preset"}
    r = c.post(url, data=form, follow_redirects=False)
    assert r.headers["location"] == f"{url}?msg=Saved."
    assert c.get(f"/api/decks/{did}/next").json()["more"] is True
    assert c.post("/api/decks/more", json={"did": did}).json() == {"limit": 10}
    assert c.get(f"/api/decks/{did}/next").json()["card"] is not None
    r = c.post(url, data={**form, "new_deck": "lots"})
    assert r.status_code == 400 and "Enter a whole number from 0 to 9999." in r.text
    assert c.get("/settings/deck/424242").status_code == 404 and c.post("/settings/deck/424242", data=form).status_code == 404
    assert c.get(url + "?preset=424242").status_code == 404
    assert TestClient(create_app(settings)).get(url, follow_redirects=False).headers["location"] == "/login"
    assert c.post("/api/decks/more", json={"did": 424242}).status_code == 404


def test_studied_today(settings, sync_server, tmp_path):
    _upload(settings, tmp_path, _french)
    c = TestClient(create_app(settings))
    r = c.post("/login", data={"username": "dev", "password": "pw"})
    did = int(r.text.split("/study/deck/")[1].split('"')[0])
    assert 'class="studied">Studied 0 cards' in r.text
    cid = c.get(f"/api/decks/{did}/next").json()["card"]["cid"]
    assert c.post("/api/decks/answer", json={"cid": cid, "rating": 3, "ms": 2000}).status_code == 200
    assert "Studied 1 card in 2 seconds today" in c.get("/").text


def test_settings_button(settings, sync_server):
    c = TestClient(create_app(settings))
    r = c.post("/login", data={"username": "dev", "password": "pw"})
    assert '<a href="/settings" class="tab">⚙️<span class="lbl"> Settings</span></a>' in r.text
    page = c.get("/settings").text
    assert "<h1>⚙️ Settings</h1>" in page and 'class="topbar"' in page and "setTheme" in page  # shared shell
    assert c.get("/decks", follow_redirects=False).headers["location"] == "/settings"  # its old address
    assert 'class="topbar"' in c.get("/").text




def test_mathjax_loads_in_the_card_frame(settings):
    c = TestClient(create_app(settings))
    fonts = "/static/mathjax/output/chtml/fonts/woff-v2/MathJax_Main-Regular.woff"
    for path in ("/static/mathjax/tex-chtml-full.js", fonts):
        r = c.get(path)
        assert r.status_code == 200 and r.headers["access-control-allow-origin"] == "*"


def test_static_files_are_checked_for_updates(settings):
    c = TestClient(create_app(settings))
    r = c.get("/static/review.css")
    assert r.headers["cache-control"] == "no-cache"
    r = c.get("/static/review.css", headers={"If-None-Match": r.headers["etag"]})
    assert r.status_code == 304 and r.headers["cache-control"] == "no-cache"


def test_installs_as_an_app(settings):
    c = TestClient(create_app(settings))
    assert 'rel="manifest" href="/static/manifest.webmanifest"' in c.get("/login").text
    r = c.get("/static/manifest.webmanifest")
    assert r.headers["content-type"].startswith("application/manifest+json")
    for icon in r.json()["icons"]:
        assert c.get(icon["src"]).headers["content-type"] == "image/png"
