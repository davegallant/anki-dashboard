"""Card info: what Anki knows about a card, as text for the review page's dialog."""

from __future__ import annotations

from datetime import datetime

from anki.collection import Collection
from anki.i18n_pb2 import FormatTimespanRequest
from anki.stats_pb2 import RevlogEntry

ISOLATES = {0x2068: None, 0x2069: None}  # invisible marks Anki puts around numbers and names


def _date(at: int, clock: bool = False) -> str:
    d = datetime.fromtimestamp(at)
    return f"{d:%b} {d.day}, {d.year}" + (f", {d:%H:%M}" if clock else "")


def card_info(col: Collection, cid: int) -> dict:
    """Rows of [label, value] and the review history, newest first. What Anki
    has no value for is left out, or empty in the history."""
    tr, s, card = col.tr, col.card_stats_data(cid), col.get_card(cid)
    kinds = {RevlogEntry.LEARNING: tr.card_stats_review_log_type_learn(),
             RevlogEntry.REVIEW: tr.card_stats_review_log_type_review(),
             RevlogEntry.RELEARNING: tr.card_stats_review_log_type_relearn(),
             RevlogEntry.FILTERED: tr.card_stats_review_log_type_filtered(),
             RevlogEntry.MANUAL: tr.card_stats_review_log_type_manual(),
             RevlogEntry.RESCHEDULED: tr.card_stats_review_log_type_rescheduled()}
    ratings = {1: tr.studying_again(), 2: tr.studying_hard(), 3: tr.studying_good(), 4: tr.studying_easy()}

    def span(seconds: float) -> str:
        return col.format_timespan(seconds) if seconds else ""

    def short(seconds: float) -> str:  # as on the answer buttons: 5d
        return col.format_timespan(seconds, FormatTimespanRequest.ANSWER_BUTTONS) if seconds else ""

    fsrs = s.HasField("memory_state")
    rows = [
        (tr.card_stats_deck_name(), f"{s.deck} ({s.original_deck})" if s.original_deck else s.deck),
        (tr.card_stats_preset(), s.preset),
        (tr.card_stats_note_type(), s.notetype),
        (tr.card_stats_card_template(), s.card_type),
        (tr.card_stats_added(), _date(s.added)),
        (tr.card_stats_first_review(), _date(s.first_review) if s.HasField("first_review") else ""),
        (tr.card_stats_latest_review(), _date(s.latest_review) if s.HasField("latest_review") else ""),
        ("Due", _date(s.due_date) if s.HasField("due_date") else ""),
        # Filtered decks give new cards a placeholder below zero.
        (tr.card_stats_new_card_position(),
         str(s.due_position) if card.type == 0 and s.HasField("due_position") and s.due_position >= 0 else ""),
        ("Interval", span(s.interval * 86400)),
        (tr.card_stats_ease(), f"{s.ease / 10:g}%" if s.ease and not fsrs else ""),
        (tr.card_stats_fsrs_difficulty(), f"{(s.memory_state.difficulty - 1) / 9:.0%}" if fsrs else ""),
        (tr.card_stats_fsrs_stability(), span(s.memory_state.stability * 86400) if fsrs else ""),
        (tr.card_stats_fsrs_retrievability(), f"{s.fsrs_retrievability:.0%}" if s.HasField("fsrs_retrievability") else ""),
    ]
    if s.reviews:
        rows += [(tr.card_stats_review_count(), str(s.reviews)), (tr.card_stats_lapse_count(), str(s.lapses)),
                 (tr.card_stats_average_time(), span(s.average_secs)), (tr.card_stats_total_time(), span(s.total_secs))]
    history = [{"date": _date(r.time, clock=True), "kind": kinds.get(r.review_kind, ""),
                "rating": ratings.get(r.button_chosen, ""), "interval": short(r.interval), "secs": short(r.taken_secs)}
               for r in sorted(s.revlog, key=lambda r: r.time, reverse=True)]
    return {"rows": [[label, value.translate(ISOLATES)] for label, value in rows if value],
            "history": [{k: v.translate(ISOLATES) for k, v in h.items()} for h in history]}
