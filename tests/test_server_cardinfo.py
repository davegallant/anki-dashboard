# tests/test_server_cardinfo.py
import re
import time

import pytest
from anki.collection import Collection

from server.cardinfo import card_info
from server.decks import answer, reset, set_due

REVIEWED = {"First Review", "Latest Review", "Due", "Interval", "Ease", "Difficulty", "Stability", "Retrievability",
            "Reviews", "Lapses", "Average Time", "Total Time"}


@pytest.fixture
def col(tmp_path):
    col = Collection(str(tmp_path / "c.anki2"))
    note = col.new_note(col.models.by_name("Basic"))
    note["Front"], note["Back"] = "q", "a"
    col.add_note(note, col.decks.id("French::Verbs"))
    col.decks.select(col.decks.id("French::Verbs"))
    yield col
    col.close()


def _cid(col):
    return col.find_cards("")[0]


def _rows(col):
    return dict(card_info(col, _cid(col))["rows"])


def _strings(info):
    return [v for r in info["rows"] for v in r] + [v for h in info["history"] for v in h.values()]


def test_a_new_card_has_no_review_rows(col):
    info = card_info(col, _cid(col))
    rows = dict(info["rows"])
    assert rows["Deck"] == "French::Verbs" and rows["Preset"] == "Default"
    assert rows["Note Type"] == "Basic" and rows["Card Type"] == "Card 1" and rows["Position"] == "1"
    assert re.fullmatch(r"[A-Z][a-z]{2} \d{1,2}, \d{4}", rows["Added"])
    assert not REVIEWED & set(rows) and info["history"] == []


def test_a_new_card_with_fsrs_has_no_memory_rows(col):
    col.set_config("fsrs", True)
    assert not REVIEWED & set(_rows(col))


def test_a_review_card_shows_its_ease(col):
    answer(col, _cid(col), 4, 4000)
    info = card_info(col, _cid(col))
    rows = dict(info["rows"])
    interval = col.get_card(_cid(col)).ivl
    assert rows["Ease"] == "250%" and rows["Interval"] == f"{interval} days"
    assert rows["Reviews"] == "1" and rows["Lapses"] == "0"
    assert rows["Average Time"] == rows["Total Time"] == "4 seconds"
    assert rows["First Review"] == rows["Latest Review"] and "Due" in rows
    assert not {"Difficulty", "Stability", "Retrievability", "Position"} & set(rows)
    assert [(h["kind"], h["rating"], h["interval"], h["secs"]) for h in info["history"]] == [
        ("Learn", "Easy", f"{interval}d", "4s")]


def test_fsrs_shows_memory_instead_of_ease(col):
    col.set_config("fsrs", True)
    answer(col, _cid(col), 4, 4000)
    # Set after answering, to have round numbers: difficulty is 1 to 10, shown as 0 to 100%.
    card = col.get_card(_cid(col))
    card.memory_state.difficulty, card.memory_state.stability = 5.5, 12.0
    col.update_card(card)
    rows = _rows(col)
    assert rows["Difficulty"] == "50%" and rows["Stability"] == "12 days" and rows["Retrievability"] == "100%"
    assert "Ease" not in rows


def test_a_filtered_deck_shows_the_original_deck(col):
    filtered = col.decks.new_filtered("Cram")
    col.sched.rebuild_filtered_deck(filtered)
    assert col.get_card(_cid(col)).did == filtered
    rows = _rows(col)
    assert rows["Deck"] == "Cram (French::Verbs)" and "-100000" not in "".join(rows.values())


def test_history_is_newest_first_and_names_manual_changes(col):
    answer(col, _cid(col), 3, 1000)
    time.sleep(1.1)  # Anki's history is shown to the second
    set_due(col, _cid(col), "3")
    history = card_info(col, _cid(col))["history"]
    assert [(h["kind"], h["rating"]) for h in history] == [("Manual", ""), ("Learn", "Good")]
    assert history[0]["secs"] == "" and history[0]["interval"] == "3d"


def test_a_reset_card_is_new_again_with_its_history(col):
    answer(col, _cid(col), 4, 1000)
    reset(col, _cid(col))
    info = card_info(col, _cid(col))
    rows = dict(info["rows"])
    assert "Position" in rows and rows["Reviews"] == "1" and len(info["history"]) == 2
    assert not {"Due", "Interval", "Ease"} & set(rows)


def test_dates_are_in_the_local_time_zone(col, monkeypatch):
    answer(col, _cid(col), 4, 1000)
    at = 1767153600000  # 2025-12-31 04:00 UTC
    col.db.execute("update revlog set id = ?", at)
    try:
        monkeypatch.setenv("TZ", "America/Toronto")
        time.tzset()
        info = card_info(col, _cid(col))
        assert dict(info["rows"])["First Review"] == "Dec 30, 2025"
        assert info["history"][0]["date"] == "Dec 30, 2025, 23:00"
    finally:
        monkeypatch.undo()
        time.tzset()


def test_everything_is_plain_text(col):
    answer(col, _cid(col), 1, 1000)
    for value in _strings(card_info(col, _cid(col))):
        assert isinstance(value, str) and not set(value) & {"\u2068", "\u2069"}
