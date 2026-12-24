# tests/test_server_options.py
"""Deck options, saved through Anki's own deck options call."""

import re

import pytest
from anki.collection import Collection

from server.decks import next_card
from server.manage import more_today, new_limit
from server.options import load, options_page, parse_steps, save, steps_text

UNCHANGED = {"new_tab": "preset", "review_tab": "preset"}


@pytest.fixture
def col(tmp_path):
    col = Collection(str(tmp_path / "c.anki2"))
    # Added in turn, so positions run across the subdecks: Z's first card comes before A's.
    for deck, front in (("WK::Z", "z1"), ("WK::A", "a1"), ("Kaishi", "k1")):
        n = col.new_note(col.models.by_name("Basic"))
        n["Front"], n["Back"] = front, "a"
        col.add_note(n, col.decks.id(deck))
    yield col
    col.close()


def _did(col, name="WK"):
    return col.decks.id_for_name(name)


def _config(col, name="WK"):
    return load(col, _did(col, name))[1].config


def test_steps():
    assert steps_text([1, 10, 0.5, 90, 1440, 60]) == "1m 10m 30s 90m 1d 1h"
    assert parse_steps(" 30s 10  1h 2d ") == [0.5, 10, 60, 2880] and parse_steps("") == []
    for bad in ("0m", "1.5h", "10x", "-1m", "99999d"):
        with pytest.raises(ValueError):
            parse_steps(bad)


def test_saving_without_edits_changes_nothing(col):
    did = _did(col)
    conf = load(col, did)[1]
    conf.config.learn_steps[:] = [1.51]  # shown as 91s
    conf.config.desired_retention = 0.87654
    conf.config.other = b'{"addon": 1}'
    from anki.deck_config_pb2 import UpdateDeckConfigsRequest
    col.decks.update_deck_configs(UpdateDeckConfigsRequest(target_deck_id=did, configs=[conf], fsrs=True,
                                                           card_state_customizer="// mine"))
    before, _ = load(col, did)
    page = options_page(col, did)
    form = dict(re.findall(r'<input (?:type="number" )?name="(\w+)" value="([^"]*)"', page))
    save(col, did, {**form, **UNCHANGED, "retention_tab": "preset", "fsrs": "on"})
    after, _ = load(col, did)
    assert after.all_config[0].config.config == before.all_config[0].config.config
    assert after.current_deck == before.current_deck and after.card_state_customizer == "// mine" and after.fsrs


def test_limits_follow_the_open_tab(col):
    did = _did(col)
    save(col, did, {**UNCHANGED, "new_tab": "deck", "new_deck": "5", "review_preset": "150"})
    assert new_limit(col, did) == 5 and _config(col).reviews_per_day == 150 and _config(col).new_per_day == 20
    assert more_today(col, did) == 15  # shows up as "Today only"
    assert re.search(r'value="today" autocomplete="off" checked', options_page(col, did))
    save(col, did, {**UNCHANGED, "new_tab": "today", "new_today": "7"})
    assert new_limit(col, did) == 7 and load(col, did)[0].current_deck.limits.new == 5
    save(col, did, {**UNCHANGED, "new_tab": "deck", "new_deck": "6"})  # today's limit goes
    assert new_limit(col, did) == 6
    save(col, did, {**UNCHANGED, "new_preset": "30"})
    assert new_limit(col, did) == 30 and new_limit(col, _did(col, "Kaishi")) == 30  # shared preset


def test_new_card_order(col):
    did = _did(col)
    assert "a1" in next_card(col, did)["card"]["question"]  # subdeck by subdeck
    save(col, did, {**UNCHANGED, "new_card_gather_priority": "1", "new_card_sort_order": "1"})
    assert "z1" in next_card(col, did)["card"]["question"]
    assert '<option value="1" selected>Ascending position</option>' in options_page(col, did)


def test_every_field_is_saved(col):
    did = _did(col)
    values = {"graduating_interval_good": 2, "graduating_interval_easy": 5, "minimum_lapse_interval": 3, "leech_threshold": 6,
              "new_card_insert_order": 1, "leech_action": 0, "new_mix": 2, "interday_learning_mix": 1, "review_order": 3}
    save(col, did, {**UNCHANGED, **{k: str(v) for k, v in values.items()}, "learn_steps": "2m 1h", "relearn_steps": "",
                    "bury_new": "on", "bury_interday_learning": "on", "apply_all_parent_limits": "on"})
    c, data = _config(col), load(col, did)[0]
    assert {k: getattr(c, k) for k in values} == values
    assert list(c.learn_steps) == [2, 60] and list(c.relearn_steps) == []
    assert (c.bury_new, c.bury_reviews, c.bury_interday_learning) == (True, False, True)
    assert data.apply_all_parent_limits and not data.new_cards_ignore_review_limit


def test_fsrs(col):
    did = _did(col)
    save(col, did, {**UNCHANGED, "fsrs": "on", "retention_tab": "preset", "retention_preset": "85", "review_order": "7"})
    assert load(col, did)[0].fsrs and _config(col).desired_retention == pytest.approx(.85) and _config(col).review_order == 7
    save(col, did, {**UNCHANGED, "fsrs": "on", "retention_tab": "deck", "retention_deck": "92.5"})
    assert load(col, did)[0].current_deck.limits.desired_retention == pytest.approx(.925)
    assert 'value="92.5"' in options_page(col, did)
    save(col, did, UNCHANGED)  # off: retrievability orders need FSRS
    assert not load(col, did)[0].fsrs and _config(col).review_order == 0


def test_switching_preset(col):
    did, own = _did(col), col.decks.add_config_returning_id("Own <1>")
    page = options_page(col, did, own)
    assert "Own &lt;1&gt; (used by 0 decks)" in page and "Default (used by 5 decks)" in page and "move this deck" in page
    save(col, did, {**UNCHANGED, "preset": str(own), "new_preset": "3"})
    assert new_limit(col, did) == 3 and new_limit(col, _did(col, "WK::A")) == 20


def test_bad_values_save_nothing(col):
    did = _did(col)
    for bad in ({"new_preset": "-1"}, {"new_preset": "10000"}, {"new_preset": "²"}, {"new_tab": "x"}, {"learn_steps": "soon"},
                {"leech_threshold": "0"}, {"review_order": "7"}, {"new_mix": "9"}, {"preset": "424242"},
                {"fsrs": "on", "retention_tab": "preset", "retention_preset": "nan"}):
        with pytest.raises(ValueError):
            save(col, did, {**UNCHANGED, "leech_action": "0", **bad})
    assert _config(col).leech_action == 1
    with pytest.raises(ValueError, match="gone"):
        options_page(col, 424242)
    with pytest.raises(ValueError, match="Filtered"):
        options_page(col, col.decks.new_filtered("Cram"))
