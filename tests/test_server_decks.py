# tests/test_server_decks.py
import html
import json

import pytest
from anki.collection import Collection

from server.decks import (TYPEANS_SLOT, answer, bury, bury_note, compare_typed, deck_list_html, next_card, other_decks,
                          reset, set_due, set_flag, set_marked, suspend, suspend_note, undo)


def _col(tmp_path):
    col = Collection(str(tmp_path / "c.anki2"))
    basic = col.models.by_name("Basic")
    verbs = col.decks.id("French::Verbs")
    for i in range(2):
        n = col.new_note(basic)
        n["Front"], n["Back"] = f"q{i} <img src='a.jpg'> [sound:x.mp3]", f"a{i}"
        col.add_note(n, verbs)
    spanish = col.decks.id("Spanish")
    n = col.new_note(basic)
    n["Front"], n["Back"] = "sol", "sun"
    col.add_note(n, spanish)
    return col, verbs


def test_other_decks_lists_every_deck_with_cards(tmp_path):
    col, verbs = _col(tmp_path)
    decks = other_decks(col)  # the empty Default deck is left out
    assert [(d["name"], d["depth"]) for d in decks] == [("French", 0), ("Verbs", 1), ("Spanish", 0)]
    assert decks[1]["id"] == verbs and decks[1]["new"] == 2
    page = deck_list_html(decks)
    assert f'href="/study/deck/{verbs}"' in page and "French" in page
    col.close()


def test_next_card_renders_and_answers(tmp_path):
    col, verbs = _col(tmp_path)
    r = next_card(col, verbs)
    assert r["counts"]["new"] == 2
    card = r["card"]
    assert card["question"].startswith("<style>")
    assert 'class="anki-play"' in card["question"] and 'data-src="x.mp3"' in card["question"]
    assert "[anki:play" not in card["answer"] and 'data-src="x.mp3"' in card["answer"]
    assert card["audio"] == {"q": ["x.mp3"], "a": []}  # the back's own sounds only
    assert [c["name"] for c in card["choices"]] == ["Again", "Hard", "Good", "Easy"]
    answer(col, card["cid"], 3, 3000)
    assert next_card(col, verbs)["counts"]["new"] == 1
    col.close()


def test_answer_when_a_sync_reorders_the_queue(tmp_path):
    """Anki mixes new and due cards afresh when it rebuilds the queue, so the
    card on screen may no longer be the first one."""
    col = Collection(str(tmp_path / "c.anki2"))
    did = col.decks.id("Mixed")
    for i in range(16):
        n = col.new_note(col.models.by_name("Basic"))
        n["Front"], n["Back"] = f"q{i}", "a"
        col.add_note(n, did)
    col.sched.set_due_date(col.find_cards("deck:Mixed")[:4], "0")
    for _ in range(2):
        answer(col, next_card(col, did)["card"]["cid"], 4, 0)
    cid = next_card(col, did)["card"]["cid"]
    col.close()
    col = Collection(str(tmp_path / "c.anki2"))  # drops the queue, like a sync
    assert col.sched.get_queued_cards(fetch_limit=1).cards[0].card.id != cid
    reviews = "select count() from revlog where cid = ? and ease = 3"
    answer(col, cid, 3, 3000)
    assert col.db.scalar(reviews, cid) == 1
    assert undo(col) is True
    assert col.db.scalar(reviews, cid) == 0
    col.close()


def test_undo_takes_back_the_last_answer(tmp_path):
    col, verbs = _col(tmp_path)
    r = next_card(col, verbs)
    assert r["undo"] is False and undo(col) is False  # opening a deck isn't undone
    cid = r["card"]["cid"]
    answer(col, cid, 3, 3000)
    assert next_card(col, verbs)["undo"] is True
    assert undo(col) is True
    r = next_card(col, verbs)
    assert r["card"]["cid"] == cid and r["counts"]["new"] == 2 and r["undo"] is False
    assert col.db.scalar("select count() from revlog") == 0
    col.close()


def test_undo_works_when_the_study_queue_was_dropped(tmp_path):
    col, verbs = _col(tmp_path)  # a sync drops the queue; so does reopening
    cid = next_card(col, verbs)["card"]["cid"]
    col.close()
    col.reopen()
    answer(col, cid, 3, 3000)
    next_card(col, verbs)
    assert undo(col) is True
    r = next_card(col, verbs)
    assert r["card"]["cid"] == cid and r["counts"]["new"] == 2
    col.close()


@pytest.mark.parametrize("set_aside, queue", [(bury, -3), (suspend, -1)])
def test_bury_and_suspend_can_be_undone(tmp_path, set_aside, queue):
    col, verbs = _col(tmp_path)
    cid = next_card(col, verbs)["card"]["cid"]
    col.close()
    col.reopen()  # no study queue, as after a sync
    set_aside(col, cid)
    assert col.get_card(cid).queue == queue
    assert next_card(col, verbs)["card"]["cid"] != cid
    assert undo(col) is True
    assert next_card(col, verbs)["card"]["cid"] == cid
    col.close()


def test_flag(tmp_path):
    col, verbs = _col(tmp_path)
    cid = next_card(col, verbs)["card"]["cid"]
    set_flag(col, cid, 4)
    r = next_card(col, verbs)
    assert r["card"]["cid"] == cid and r["card"]["flag"] == 4 and r["undo"] is True
    assert undo(col) is True and next_card(col, verbs)["card"]["flag"] == 0
    col.close()


def test_next_card_says_which_count_it_belongs_to(tmp_path):
    col, verbs = _col(tmp_path)
    col.sched.suspend_cards(col.find_cards("q1"))
    cid = next_card(col, verbs)["card"]["cid"]
    assert next_card(col, verbs)["card"]["queue"] == "new"
    answer(col, cid, 1, 1000)
    assert next_card(col, verbs)["card"]["queue"] == "learn"
    card = col.get_card(cid)
    card.type = card.queue = 2
    card.ivl, card.due = 3, col.sched.today
    col.update_card(card)
    assert next_card(col, verbs)["card"]["queue"] == "review"
    col.close()


def test_undo_stays_within_the_deck_being_reviewed(tmp_path):
    col, verbs = _col(tmp_path)
    answer(col, next_card(col, verbs)["card"]["cid"], 3, 3000)
    assert next_card(col, col.decks.id("Spanish"))["undo"] is False
    assert undo(col) is False
    assert col.db.scalar("select count() from revlog") == 1
    col.close()


def test_text_to_speech_and_sounds_keep_their_order(tmp_path):
    col = Collection(str(tmp_path / "s.anki2"))
    model = col.models.by_name("Basic")
    model["tmpls"][0]["qfmt"] = "{{tts en_US voices=Any speed=0.8:Front}} {{Front}}"
    col.models.update_dict(model)
    note = col.new_note(model)
    note["Front"] = 'a <b>"dog"</b> [sound:x.mp3]'
    did = col.decks.id("Speech")
    col.add_note(note, did)
    card = next_card(col, did)["card"]
    said = {"text": 'a "dog"', "lang": "en_US", "speed": 0.8}
    assert card["audio"]["q"] == [said, "x.mp3"]
    say, src = card["question"].index("data-say="), card["question"].index('data-src="x.mp3"')
    assert say < src and html.escape(json.dumps(said), quote=True) in card["question"]
    col.close()


def test_next_card_empty_deck(tmp_path):
    col = Collection(str(tmp_path / "e.anki2"))
    did = col.decks.id("Empty")
    assert next_card(col, did) == {"counts": {"new": 0, "learn": 0, "review": 0}, "card": None, "more": False, "undo": False, "custom": True}
    col.close()


def test_next_card_offers_more_when_the_limit_holds_new_cards_back(tmp_path):
    col = Collection(str(tmp_path / "m.anki2"))
    note = col.new_note(col.models.by_name("Basic"))
    note["Front"], note["Back"] = "q", "a"
    did = col.decks.id("Spanish")
    col.add_note(note, did)
    deck = col.decks.get(did)
    deck["newLimit"] = 0
    col.decks.save(deck)
    r = next_card(col, did)
    assert r["card"] is None and r["more"] is True
    col.close()


def test_deck_list_header_only_with_decks():
    page = deck_list_html([{"id": 5, "name": "Kaishi", "depth": 0, "new": 20, "learn": 0, "review": 0}])
    assert 'href="/study/deck/5"' in page and page.count('class="head"') == 1
    assert deck_list_html([]).count('class="head"') == 0


def _typing_col(tmp_path, back="<b>sun</b>"):
    col = Collection(str(tmp_path / "t.anki2"))
    model = col.models.by_name("Basic (type in the answer)")
    model["tmpls"][0]["qfmt"] = "{{Front}}\n\n{{type:Back}}"
    col.models.update_dict(model)
    did = col.decks.id("Typing")
    n = col.new_note(model)
    n["Front"], n["Back"] = "sol", back
    col.add_note(n, did)
    return col, did


def test_type_in_the_answer_shows_an_input_and_a_comparison(tmp_path):
    col, did = _typing_col(tmp_path)
    card = next_card(col, did)["card"]
    assert card["typing"] is True
    assert '<input type="text" id="typeans"' in card["question"] and "[[type:" not in card["question"]
    assert TYPEANS_SLOT in card["answer"] and "[[type:" not in card["answer"]
    out = compare_typed(col, card["cid"], "sum")
    assert 'id=typeans' in out and "typeBad" in out and "<b>" not in out  # the field's HTML is stripped
    assert "typeBad" not in compare_typed(col, card["cid"], "sun")
    col.close()


def test_type_in_the_answer_with_an_empty_field_drops_the_box(tmp_path):
    col, did = _typing_col(tmp_path, back="")
    card = next_card(col, did)["card"]
    assert card["typing"] is False and "typeans" not in card["question"] + card["answer"]
    assert "[[type:" not in card["question"] + card["answer"]
    col.close()


def test_cards_without_typing(tmp_path):
    col, verbs = _col(tmp_path)
    card = next_card(col, verbs)["card"]
    assert card["typing"] is False and TYPEANS_SLOT not in card["answer"]
    col.close()


def _autoplay_off(col, did):
    conf = col.decks.config_dict_for_deck_id(did)
    conf["autoplay"] = False
    col.decks.update_config(conf)


def test_autoplay_follows_the_preset(tmp_path):
    col, verbs = _col(tmp_path)
    assert next_card(col, verbs)["card"]["autoplay"] is True
    _autoplay_off(col, verbs)
    assert next_card(col, verbs)["card"]["autoplay"] is False
    col.close()


def test_autoplay_in_a_filtered_deck_uses_the_original_deck(tmp_path):
    col, verbs = _col(tmp_path)
    quiet = col.decks.add_config("Quiet")
    deck = col.decks.get(verbs)
    deck["conf"] = quiet["id"]
    col.decks.save(deck)
    _autoplay_off(col, verbs)
    filtered = col.decks.new_filtered("Filtered")
    col.sched.rebuild_filtered_deck(filtered)
    seen = {}
    while (card := next_card(col, filtered)["card"]):
        seen[col.decks.name(col.get_card(card["cid"]).odid)] = card["autoplay"]
        suspend(col, card["cid"])
    assert seen == {"French::Verbs": False, "Spanish": True}
    col.close()


def _siblings(tmp_path):
    """Two notes of two cards each, all due for review today."""
    col = Collection(str(tmp_path / "c.anki2"))
    did = col.decks.id("Pairs")
    notes = []
    for i in range(2):
        n = col.new_note(col.models.by_name("Basic (and reversed card)"))
        n["Front"], n["Back"], n.tags = f"q{i}", f"a{i}", ["verb"]
        col.add_note(n, did)
        notes.append(n)
    col.sched.set_due_date([c for n in notes for c in n.card_ids()], "0")
    return col, did


def _state(col):
    cards = [(c.id, c.type, c.queue, c.due, c.ivl, c.reps) for c in map(col.get_card, sorted(col.find_cards("")))]
    return cards, [col.get_note(n).tags for n in sorted(col.find_notes(""))]


@pytest.mark.parametrize("act, moves_on", [
    (bury_note, True), (suspend_note, True), (lambda col, cid: set_due(col, cid, "5"), True), (reset, False),
    (lambda col, cid: set_marked(col, cid, True), False)],
    ids=["bury note", "suspend note", "due", "reset", "mark"])
def test_card_actions_can_be_undone(tmp_path, act, moves_on):
    col, did = _siblings(tmp_path)
    cid = next_card(col, did)["card"]["cid"]
    before = _state(col)
    col.close()
    col.reopen()  # no study queue, as after a sync
    act(col, cid)
    assert _state(col) != before
    r = next_card(col, did)
    assert r["undo"] is True
    if moves_on:
        assert r["card"]["cid"] != cid
    assert undo(col) is True
    assert _state(col) == before
    assert next_card(col, did)["card"]["cid"] == cid
    col.close()


@pytest.mark.parametrize("act, queue", [(bury_note, -3), (suspend_note, -1)])
def test_a_whole_note_is_set_aside(tmp_path, act, queue):
    col, did = _siblings(tmp_path)
    note = col.get_card(next_card(col, did)["card"]["cid"]).note()
    act(col, note.card_ids()[0])
    assert [col.get_card(c).queue for c in note.card_ids()] == [queue, queue]
    others = set(col.find_cards("")) - set(note.card_ids())
    assert {col.get_card(c).queue for c in others} == {2}
    col.close()


def test_unmarking_can_be_undone(tmp_path):
    col, did = _siblings(tmp_path)
    cid = next_card(col, did)["card"]["cid"]
    set_marked(col, cid, True)
    set_marked(col, cid, False)
    assert next_card(col, did)["card"]["marked"] is False
    assert undo(col) is True and next_card(col, did)["card"]["marked"] is True
    col.close()


def test_marking_keeps_other_tags(tmp_path):
    col, did = _siblings(tmp_path)
    card = next_card(col, did)["card"]
    assert card["marked"] is False
    note = col.get_card(card["cid"]).nid
    set_marked(col, card["cid"], True)
    set_marked(col, card["cid"], True)
    assert next_card(col, did)["card"]["marked"] is True
    assert sorted(col.get_note(note).tags) == ["marked", "verb"]
    set_marked(col, card["cid"], False)
    assert col.get_note(note).tags == ["verb"]
    col.close()


@pytest.mark.parametrize("days, low, high", [("0", 0, 0), ("5", 5, 5), (" 5 ", 5, 5), ("5-7", 5, 7), ("9999", 9999, 9999)])
def test_set_due(tmp_path, days, low, high):
    col, did = _siblings(tmp_path)
    cid = next_card(col, did)["card"]["cid"]
    set_due(col, cid, days)
    card = col.get_card(cid)
    assert (card.type, card.queue) == (2, 2) and low <= card.due - col.sched.today <= high
    col.close()


@pytest.mark.parametrize("days", ["", "x", "-1", "3!", "7-5", "99999", "5-", "1.5", "5\n6", "٣"])
def test_set_due_refuses_anything_else(tmp_path, days):
    col, did = _siblings(tmp_path)
    cid = next_card(col, did)["card"]["cid"]
    before = _state(col)
    with pytest.raises(ValueError, match="Enter days as 5 or 5-7."):
        set_due(col, cid, days)
    assert _state(col) == before
    col.close()


def test_reset_makes_a_card_new_and_keeps_its_counts(tmp_path):
    col, did = _siblings(tmp_path)
    cid = next_card(col, did)["card"]["cid"]
    answer(col, cid, 3, 1000)
    reps = col.get_card(cid).reps
    assert reps
    reset(col, cid)
    card = col.get_card(cid)
    assert (card.type, card.queue, card.ivl, card.reps) == (0, 0, 0, reps)
    col.close()
