"""Editing a note's fields and tags."""

import pytest
from anki.collection import Collection
from starlette.testclient import TestClient

from server.app import create_app
from server.decks import next_card, undo
from server.note import Warn, draft, edit, read
from tests.test_server_app import _upload


def _add(col, front, back="back", model="Basic", tags=()):
    note = col.new_note(col.models.by_name(model))
    note.fields[0], note.fields[1] = front, back
    note.tags = list(tags)
    col.add_note(note, col.decks.id("Deck"))
    return note.card_ids()[0]


@pytest.fixture
def col(tmp_path):
    c = Collection(str(tmp_path / "c.anki2"))
    yield c
    c.close()


def _fields(col, cid):
    return col.get_card(cid).note().fields


def _change(col, cid, accept="", tags=None, **fields):
    """Edit like the page does: each field's old and new HTML."""
    note = col.get_card(cid).note()
    edit(col, cid, {name: [note[name], now] for name, now in fields.items()}, tags, accept)


def test_read(col):
    cid = _add(col, "<b>one</b><br>two", tags=["verb", "n5"])
    assert read(col, cid) == {"fields": [{"name": "Front", "html": "<b>one</b><br>two"}, {"name": "Back", "html": "back"}],
                              "tags": "n5 verb"}


def test_edit_changes_only_what_was_sent(col):
    cid = _add(col, "one", "<i>a</i>\n<br />", tags=["verb"])
    _change(col, cid, Front="uno")
    assert _fields(col, cid) == ["uno", "<i>a</i>\n<br />"]
    assert col.get_card(cid).note().tags == ["verb"]


def test_edit_tags(col):
    cid = _add(col, "one", tags=["verb"])
    edit(col, cid, {}, ["verb", "  n5   verb past::simple "], "")
    assert sorted(col.get_card(cid).note().tags) == ["n5", "past::simple", "verb"]
    edit(col, cid, {}, [read(col, cid)["tags"], ""], "")
    assert col.get_card(cid).note().tags == []


def test_undo_an_edit_brings_the_same_card_back(col):
    _add(col, "one")
    _add(col, "two")
    did = col.decks.id("Deck")
    cid = next_card(col, did)["card"]["cid"]
    before = _fields(col, cid)
    _change(col, cid, Front="changed")
    shown = next_card(col, did)
    assert shown["undo"] and shown["card"]["cid"] == cid and "changed" in shown["card"]["question"]
    assert undo(col) and _fields(col, cid) == before
    assert next_card(col, did)["card"]["cid"] == cid


def test_saving_nothing_new_leaves_undo_alone(col):
    cid = _add(col, "one")
    mod = col.get_card(cid).note().mod
    before = col.undo_status().undo
    _change(col, cid, Front="one")
    assert col.undo_status().undo == before and col.get_card(cid).note().mod == mod


def test_warns_when_the_same_field_changed_elsewhere(col):
    cid = _add(col, "one")
    note = col.get_card(cid).note()
    note["Front"], note["Back"] = "phone", "phone back"
    col.update_note(note)
    with pytest.raises(Warn, match="Front changed somewhere else") as e:
        edit(col, cid, {"Front": ["one", "web"]}, None, "")
    assert _fields(col, cid) == ["phone", "phone back"]
    edit(col, cid, {"Front": ["one", "web"]}, None, str(e.value))
    assert _fields(col, cid) == ["web", "phone back"]  # the other field's change stays


def test_changes_elsewhere_to_other_fields_are_kept_without_a_warning(col):
    cid = _add(col, "one", tags=["verb"])
    note = col.get_card(cid).note()
    note["Back"] = "phone back"
    col.update_note(note)
    edit(col, cid, {"Front": ["one", "web"]}, None, "")
    assert _fields(col, cid) == ["web", "phone back"]


def test_the_same_change_elsewhere_is_no_conflict(col):
    cid = _add(col, "same")
    edit(col, cid, {"Front": ["old", "same"]}, None, "")
    assert _fields(col, cid)[0] == "same"


def test_warns_when_tags_changed_elsewhere(col):
    cid = _add(col, "one", tags=["phone"])
    with pytest.raises(Warn, match="Tags changed somewhere else"):
        edit(col, cid, {}, ["", "web"], "")
    assert col.get_card(cid).note().tags == ["phone"]


@pytest.mark.parametrize("model, front, text", [
    ("Basic", " <br> ", "first field is empty"),
    ("Basic", "taken", "same first field"),
    ("Basic", "{{c1::x}}", "note type isn't Cloze"),
    ("Cloze", "no cloze", "no cloze"),
])
def test_ankis_own_checks_warn_first(col, model, front, text):
    _add(col, "taken")
    start = "a {{c1::b}}" if model == "Cloze" else "one"
    cid = _add(col, start, model=model)
    name = col.get_card(cid).note().keys()[0]
    with pytest.raises(Warn, match=text) as e:
        _change(col, cid, **{name: front})
    assert _fields(col, cid)[0] == start
    _change(col, cid, accept=str(e.value), **{name: front})
    assert _fields(col, cid)[0] == front


def test_accepting_one_warning_does_not_accept_another(col):
    _add(col, "taken")
    cid = _add(col, "one")
    with pytest.raises(Warn, match="same first field"):
        _change(col, cid, accept="The first field is empty.", Front="taken")


def test_a_problem_the_note_already_had_is_no_news(col):
    _add(col, "taken")
    cid = _add(col, "taken")
    _change(col, cid, Back="new back")
    assert _fields(col, cid) == ["taken", "new back"]


def test_new_cloze_makes_its_card(col):
    cid = _add(col, "{{c1::a}} b", model="Cloze")
    _change(col, cid, Text="{{c1::a}} {{c2::b}}")
    assert len(col.get_card(cid).note().card_ids()) == 2


def test_a_field_that_is_gone(col):
    cid = _add(col, "one")
    with pytest.raises(ValueError, match="note type changed"):
        edit(col, cid, {"Reading": ["", "x"]}, None, "")


def test_ankis_field_separator_cannot_shift_the_fields(col):
    cid = _add(col, "one")
    _change(col, cid, Front="a\x1fb")
    assert _fields(col, cid) == ["ab", "back"]


def test_draft_renders_without_saving(col):
    cid = _add(col, "one", "back [sound:a.mp3]")
    out = draft(col, cid, {"Front": "<b>new</b>", "Back": "x [sound:b.mp3]"})
    assert "<b>new</b>" in out["question"] and "<b>new</b>" in out["answer"]
    assert out["audio"]["a"] == ["b.mp3"]
    assert _fields(col, cid) == ["one", "back [sound:a.mp3]"]


def test_draft_uses_the_cards_own_side_and_cloze(col):
    cid = _add(col, "{{c1::a}} {{c2::b}}", model="Cloze")
    second = col.get_card(cid).note().card_ids()[1]
    out = draft(col, second, {"Text": "{{c1::a}} {{c2::new}}"})
    assert 'data-ordinal="2">[...]<' in out["question"] and ">new<" not in out["question"] and ">new<" in out["answer"]


def test_draft_of_a_typed_answer_shows_the_new_answer(col):
    cid = _add(col, "one", "word", model="Basic (type in the answer)")
    out = draft(col, cid, {"Back": "changed"})
    assert "typeans" in out["question"]
    assert "changed" in out["answer"] and "<!--typeans-->" not in out["answer"]


def test_note_endpoints(settings, sync_server, tmp_path):
    ids = {}

    def build(col):
        ids["cid"] = _add(col, "one", model="Basic (and reversed card)", tags=["verb"])
        _add(col, "taken", model="Basic (and reversed card)")
    _upload(settings, tmp_path, build)
    c = TestClient(create_app(settings))
    url = f"/api/cards/{ids['cid']}"
    for method, path in (("GET", "/note"), ("POST", "/note"), ("POST", "/draft")):
        assert c.request(method, url + path, json={} if method == "POST" else None).status_code == 401
    c.post("/login", data={"username": "dev", "password": "pw"})
    assert c.get(url + "/note").json() == {
        "fields": [{"name": "Front", "html": "one"}, {"name": "Back", "html": "back"}], "tags": "verb"}
    r = c.post(url + "/draft", json={"fields": {"Front": "draft"}}).json()
    assert "draft" in r["question"] and r["media"].startswith("/media/t/") and r["ord"] == 0

    r = c.post(url + "/note", json={"fields": {"Front": ["one", "taken"]}, "tags": None, "accept": ""})
    assert r.status_code == 409 and "same first field" in r.json()["warning"]
    r = c.post(url + "/note", json={"fields": {"Front": ["one", "uno <b>x</b>"]}, "tags": ["verb", "marked"], "accept": ""})
    out = r.json()
    assert r.status_code == 200 and "uno" in out["question"] and out["marked"] is True and out["cid"] == ids["cid"]
    assert [(w["question"], w["answer"]) for w in out["rows"]] == [("uno x", "back"), ("back", "uno x")]
    assert c.get(url + "/note").json()["tags"] == "marked"

    assert c.get("/api/cards/1/note").status_code == 404
    assert c.post("/api/cards/1/draft", json={"fields": {}}).status_code == 404
    assert c.post(url + "/note", json={"fields": {"Nope": ["", "x"]}, "tags": None, "accept": ""}).status_code == 400
    assert c.post(url + "/draft", json={"fields": {"Nope": "x"}}).status_code == 400
    for bad in ({}, {"fields": [], "tags": None, "accept": ""}, {"fields": {"Front": "x"}, "tags": None, "accept": ""},
                {"fields": {"Front": ["one", 1]}, "tags": None, "accept": ""}, {"fields": {}, "tags": "x", "accept": ""},
                {"fields": {}, "tags": None, "accept": None}):
        assert c.post(url + "/note", json=bad).status_code == 400, bad
    for bad in ({}, {"fields": ["x"]}, {"fields": {"Front": 1}}):
        assert c.post(url + "/draft", json=bad).status_code == 400, bad
