"""Creating, renaming, folding, rebuilding and exporting decks."""

import pytest
from anki.collection import Collection
from starlette.testclient import TestClient

from server.app import create_app
from server.customstudy import start
from server.deckadmin import create, empty, export, fold, rebuild, rename
from server.decks import deck_list_html, other_decks
from server.manage import manage_page
from tests.test_server_app import _upload


def _add(col, deck, front="q"):
    n = col.new_note(col.models.by_name("Basic"))
    n["Front"], n["Back"] = front, "a"
    col.add_note(n, col.decks.id(deck))
    return n.card_ids()[0]


@pytest.fixture
def col(tmp_path):
    c = Collection(str(tmp_path / "c.anki2"))
    yield c
    c.close()


def _names(col):
    return [d.name for d in col.decks.all_names_and_ids()]


def test_create(col):
    assert create(col, "  French ::  Verbs  ") == "French::Verbs"
    assert _names(col) == ["Default", "French", "French::Verbs"]
    for taken in ("French", "french::verbs", "Default"):
        with pytest.raises(ValueError, match="already a deck"):
            create(col, taken)
    for blank in ("", "  ", "::", "French::", "::Verbs", "A:: ::B"):
        with pytest.raises(ValueError, match="Type a name"):
            create(col, blank)
    assert _names(col) == ["Default", "French", "French::Verbs"]


def test_rename_and_move(col):
    _add(col, "French::Verbs")
    french = col.decks.id_for_name("French")
    assert rename(col, french, "Languages::French") == "Languages::French"
    assert _names(col) == ["Default", "Languages", "Languages::French", "Languages::French::Verbs"]
    assert rename(col, french, "Languages::french") == "Languages::french"  # only the case
    rename(col, french, "Languages::french")  # no change
    with pytest.raises(ValueError, match="already a deck"):
        rename(col, french, "Default")
    with pytest.raises(ValueError, match="Type a name"):
        rename(col, french, " ")
    with pytest.raises(ValueError, match="gone"):
        rename(col, 12345, "X")
    assert col.decks.name(french) == "Languages::french"


def test_filtered_decks_cannot_have_subdecks(col):
    col.decks.new_filtered("Session")
    _add(col, "French")
    for act in (lambda: create(col, "Session::New"), lambda: rename(col, col.decks.id_for_name("French"), "Session::French")):
        with pytest.raises(ValueError, match="can't have subdecks"):
            act()


def test_rebuild_and_empty(col):
    cid = _add(col, "Spanish")
    spanish = col.decks.id_for_name("Spanish")
    session = start(col, spanish, "cram", 100, [])
    empty(col, session)
    assert col.get_card(cid).did == spanish
    assert rebuild(col, session) == 1
    assert col.get_card(cid).did == session
    empty(col, session)
    col.sched.suspend_cards([cid])
    assert rebuild(col, session) == 0
    for act in (rebuild, empty):
        with pytest.raises(ValueError, match="filtered deck"):
            act(col, spanish)
        with pytest.raises(ValueError, match="gone"):
            act(col, 12345)


def test_fold_hides_subdecks_on_the_deck_list(col):
    _add(col, "French::Verbs::Irregular")
    _add(col, "Spanish")
    french, verbs = col.decks.id_for_name("French"), col.decks.id_for_name("French::Verbs")
    for did in (french, verbs):
        fold(col, did, False)

    def shown():
        return [(d["name"], d["parent"], d["folded"], d["under_fold"]) for d in other_decks(col)]
    assert shown() == [("French", True, False, False), ("Verbs", True, False, False), ("Irregular", False, False, False),
                       ("Spanish", False, False, False)]
    fold(col, french, True)
    assert shown() == [("French", True, True, False), ("Verbs", True, False, True), ("Irregular", False, False, True),
                       ("Spanish", False, False, False)]
    page = deck_list_html(other_decks(col))
    assert page.count('class="line" hidden') == 2 and page.count('class="fold"') == 2
    assert 'aria-expanded="false"' in page and 'aria-expanded="true"' in page
    with pytest.raises(ValueError, match="gone"):
        fold(col, 12345, True)


def test_a_parent_whose_subdecks_are_all_empty_has_no_arrow(col):
    _add(col, "French")
    create(col, "French::Empty")
    assert [(d["name"], d["parent"]) for d in other_decks(col)] == [("French", False)]


def test_settings_lists_empty_decks_but_not_an_empty_default(col):
    create(col, "New <deck>")
    page = manage_page(col)
    assert "New &lt;deck&gt;" in page and "New <deck>" not in page and ">Default<" not in page
    _add(col, "Default")
    assert ">Default<" in manage_page(col)


def _import(path, tmp_path):
    from anki.collection import ImportAnkiPackageRequest
    other = Collection(str(tmp_path / "other.anki2"))
    from anki.collection import ImportAnkiPackageOptions
    other.import_anki_package(ImportAnkiPackageRequest(
        package_path=str(path), options=ImportAnkiPackageOptions(with_scheduling=True, with_deck_configs=True)))
    return other


@pytest.mark.parametrize("progress", [False, True])
def test_export(col, tmp_path, progress):
    cid = _add(col, "French::Verbs", "boire [sound:a.mp3] [sound:missing.mp3]")
    _add(col, "Spanish")
    col.media.write_data("a.mp3", b"ID3" + bytes(50))
    col.sched.set_due_date([cid], "5")
    out = tmp_path / "out.apkg"
    export(col, col.decks.id_for_name("French"), out, progress)
    other = _import(out, tmp_path)
    try:
        assert other.note_count() == 1 and other.decks.id_for_name("French::Verbs") and not other.decks.id_for_name("Spanish")
        assert other.media.have("a.mp3")
        assert (other.get_card(other.find_cards("")[0]).type == 2) is progress
    finally:
        other.close()


def test_export_needs_cards(col, tmp_path):
    create(col, "Empty")
    with pytest.raises(ValueError, match="no cards"):
        export(col, col.decks.id_for_name("Empty"), tmp_path / "x.apkg", True)
    with pytest.raises(ValueError, match="gone"):
        export(col, 12345, tmp_path / "x.apkg", True)


def test_deck_admin_pages(settings, sync_server, tmp_path):
    ids = {}

    def build(col):
        _add(col, "日本語::N/5 \"x\"")
        ids["parent"], ids["did"] = col.decks.id_for_name("日本語"), col.decks.id_for_name('日本語::N/5 "x"')
    _upload(settings, tmp_path, build)
    c = TestClient(create_app(settings))
    export_url = f"/settings/deck/{ids['did']}/export"
    assert c.get(export_url, follow_redirects=False).headers["location"] == "/login"
    assert c.post("/api/decks/fold", json={}).status_code == 401
    c.post("/login", data={"username": "dev", "password": "pw"})

    def act(**data):
        return c.post("/settings", data=data)
    assert "Made French::Verbs." in act(action="create", name="French::Verbs").text
    r = act(action="create", name="French")
    assert r.status_code == 400 and "already a deck" in r.text
    r = act(action="rename", did=str(ids["did"]), name="日本語::N5")
    assert "Renamed to 日本語::N5." in r.text and 'value="日本語::N5"' in r.text
    assert act(action="rebuild", did=str(ids["did"])).status_code == 400

    r = c.get(export_url)
    assert r.status_code == 200 and r.content[:2] == b"PK" and "N5.apkg" in r.headers["content-disposition"]
    assert c.get(export_url + "?progress=1").status_code == 200
    assert not list((settings.data / "imports").rglob("*.apkg"))  # nothing left behind
    r = c.get("/settings/deck/12345/export")
    assert r.status_code == 404 and "That deck is gone." in r.text

    assert c.post("/api/decks/fold", json={"did": ids["parent"], "folded": True}).json() == {"ok": True}
    assert 'class="line" hidden' in c.get("/").text
    for bad in ({}, {"did": "1", "folded": True}, {"did": ids["parent"], "folded": 1}):
        assert c.post("/api/decks/fold", json=bad).status_code == 400
    assert c.post("/api/decks/fold", json={"did": 12345, "folded": True}).status_code == 404


def test_session_buttons(settings, sync_server, tmp_path):
    ids = {}

    def build(col):
        _add(col, "Spanish")
        ids["did"] = start(col, col.decks.id_for_name("Spanish"), "cram", 100, [])
    _upload(settings, tmp_path, build)
    c = TestClient(create_app(settings))
    c.post("/login", data={"username": "dev", "password": "pw"})
    did = str(ids["did"])
    assert "Emptied." in c.post("/settings", data={"action": "empty", "did": did}).text
    page = c.get("/settings").text
    assert 'value="rebuild"' in page  # still there to rebuild, though it has no cards now
    assert "Rebuilt with 1 card." in c.post("/settings", data={"action": "rebuild", "did": did}).text
