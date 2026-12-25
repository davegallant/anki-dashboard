# tests/test_server_options.py
"""Deck options, saved through Anki's own deck options call."""

import re

import pytest
from anki.collection import Collection

from server.decks import next_card
from server.manage import more_today, new_limit
from server.options import (load, make_preset, optimize, options_page, params_text, parse_params, parse_steps, rename_preset,
                            save, steps_text)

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


def history(col, did, notes=30):
    """Cards in the deck with a few months of reviews in Anki's log."""
    import random
    # Midway through Anki's day: near its 4 AM end, a review could land on the next one.
    rnd, start, rows = random.Random(1), (col.sched.day_cutoff - 43200 - 200 * 86400) * 1000, []
    for i in range(notes):
        n = col.new_note(col.models.by_name("Basic"))
        n["Front"] = f"history {did} {i}"
        col.add_note(n, did)
        cid, day, ivl = n.card_ids()[0], 0, 1
        for k in range(5):
            ease = 3 if k == 0 or rnd.random() < .85 else 1
            rows.append((start + i * 7919 + day * 86400_000 + rnd.randrange(5000_000), cid, -1, ease, ivl, ivl, 2500, 5000, 0 if k == 0 else 1))
            ivl = max(1, int(ivl * 2.4)) if ease == 3 else 1
            day += ivl
        card = col.get_card(cid)
        card.type = card.queue = 2
        card.ivl, card.due = ivl, col.sched.today + 1
        col.update_card(card)
    col.db.executemany("insert or ignore into revlog values (?,?,?,?,?,?,?,?,?)", rows)


FSRS = {**UNCHANGED, "fsrs": "on", "retention_tab": "preset"}


def test_optimize_offers_parameters_and_save_stores_them(col):
    did = _did(col)
    history(col, did)
    before = _config(col)
    out = optimize(col, did, None, "")
    params = parse_params(out["params"])
    assert len(params) == 21 and "120 reviews" in out["message"] and "Save" in out["message"]
    assert _config(col) == before  # only offered
    save(col, did, {**FSRS, "fsrs_params": out["params"]})
    stored = list(_config(col).fsrs_params_6)
    assert stored == pytest.approx(params, abs=1e-4)
    assert col.db.scalar("select count() from cards where data like '%\"s\":%'") > 0  # Anki worked out each card's memory
    assert f">{out['params']}</textarea>" in options_page(col, did)
    save(col, did, {**FSRS, "fsrs_params": params_text(stored)})
    assert list(_config(col).fsrs_params_6) == stored  # not edited: not even rounded


def test_optimize_again_says_when_nothing_is_better(col):
    did = _did(col)
    history(col, did)
    first = optimize(col, did, None, "")["params"]
    again = optimize(col, did, None, first)
    assert again["params"] == first and "already the best" in again["message"]


@pytest.mark.parametrize("name", ['Odd "q" * _ \\ : x', "Odd * _ \\ : (x)", "日本語"])
def test_optimize_needs_reviews_of_that_preset(col, name):
    with pytest.raises(ValueError, match="no reviews"):
        optimize(col, _did(col), None, "")
    history(col, _did(col))
    odd = make_preset(col, name)
    with pytest.raises(ValueError, match="no reviews"):
        optimize(col, _did(col, "Kaishi"), odd, "")
    save(col, _did(col), {**FSRS, "preset": str(odd)})
    assert "120 reviews" in optimize(col, _did(col), odd, "")["message"]


def test_optimize_leaves_out_suspended_cards_and_old_reviews(col):
    did = _did(col)
    history(col, did)
    cards = col.find_cards("history")
    col.sched.suspend_cards(cards[:10])
    assert "80 reviews" in optimize(col, did, None, "")["message"]
    data, conf = load(col, did)
    conf.config.ignore_revlogs_before_date = "2999-01-01"
    from anki.deck_config_pb2 import UpdateDeckConfigsRequest
    col.decks.update_deck_configs(UpdateDeckConfigsRequest(target_deck_id=did, configs=[conf], fsrs=True))
    with pytest.raises(ValueError, match="no reviews"):
        optimize(col, did, None, "")


def test_parameters_are_checked(col):
    good = ", ".join(["0.5"] * 21)
    assert parse_params("") == [] and len(parse_params(good)) == 21 and len(parse_params(good.replace(",", " "))) == 21
    for bad in ("1, 2", "x", ", ".join(["nan"] * 21), ", ".join(["inf"] * 21)):
        with pytest.raises(ValueError, match="parameters"):
            save(col, _did(col), {**FSRS, "fsrs_params": bad})
    save(col, _did(col), {**FSRS, "fsrs_params": good})
    save(col, _did(col), {**FSRS, "fsrs_params": ""})  # back to Anki's defaults
    assert not _config(col).fsrs_params_6


def test_presets_new_copy_rename(col):
    did = _did(col)
    save(col, did, {**UNCHANGED, "new_preset": "7"})
    scm = col.db.scalar("select scm from col")
    new, copy = make_preset(col, "  Fresh  start "), make_preset(col, "Copied", 1)
    presets = {c.config.id: c.config for c in load(col, did)[0].all_config}
    assert presets[new].name == "Fresh start" and presets[new].config.new_per_day == 20
    assert presets[copy].name == "Copied" and presets[copy].config.new_per_day == 7
    assert load(col, did)[1].id == 1  # the deck moves only on Save
    rename_preset(col, copy, "Renamed")
    rename_preset(col, copy, "Renamed")  # its own name is fine
    assert load(col, did, copy)[1].name == "Renamed" and load(col, did, copy)[1].config.new_per_day == 7
    for blank in ("", "   "):
        with pytest.raises(ValueError, match="Type a name"):
            make_preset(col, blank)
    with pytest.raises(ValueError, match="already a preset"):
        make_preset(col, "fresh start")
    with pytest.raises(ValueError, match="already a preset"):
        rename_preset(col, copy, "Default")
    for act in (lambda: rename_preset(col, 12345, "x"), lambda: make_preset(col, "x", 12345)):
        with pytest.raises(ValueError, match="gone"):
            act()
    assert col.db.scalar("select scm from col") == scm  # none of this needs a full sync


def test_preset_and_optimize_pages(settings, sync_server, tmp_path):
    from starlette.testclient import TestClient
    from server.app import create_app
    from tests.test_server_app import _upload
    ids = {}

    def build(col):
        ids["did"] = col.decks.id("Deck")
        history(col, ids["did"])
    _upload(settings, tmp_path, build)
    c = TestClient(create_app(settings))
    url = f"/settings/deck/{ids['did']}"
    assert c.post(url + "/optimize", json={"params": ""}).status_code == 401
    assert c.post(url + "/preset", data={}, follow_redirects=False).headers["location"] == "/login"
    c.post("/login", data={"username": "dev", "password": "pw"})
    r = c.post(url + "/optimize", json={"preset": 1, "params": ""})
    assert r.status_code == 200 and len(r.json()["params"].split(",")) == 21
    assert c.post(url + "/optimize", json={"preset": 12345, "params": ""}).status_code == 400
    for bad in ({}, {"preset": "1", "params": ""}, {"preset": 1, "params": 3}, {"preset": True, "params": ""}):
        assert c.post(url + "/optimize", json=bad).status_code == 400
    assert c.post("/settings/deck/12345/optimize", json={"preset": 1, "params": ""}).status_code == 400

    r = c.post(url + "/preset", data={"action": "copy", "preset": "1", "name": "A <b>"})
    assert "Made A &lt;b&gt;." in r.text and "Save to move this deck to this preset." in r.text and "<b>." not in r.text
    r = c.post(url + "/preset", data={"action": "rename", "preset": "1", "name": "Main"})
    assert "Renamed to Main." in r.text
    r = c.post(url + "/preset", data={"action": "new", "preset": "1", "name": "main"})
    assert r.status_code == 400 and "already a preset" in r.text
    assert c.post(url + "/preset", data={"action": "nope", "preset": "1", "name": "x"}).status_code == 400
    assert c.post("/settings/deck/12345/preset", data={"action": "new", "name": "y"}).status_code == 404
