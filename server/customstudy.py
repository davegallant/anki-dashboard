"""Custom study: Anki's own "Custom Study Session", a filtered deck built from a deck's cards."""

from __future__ import annotations

from anki.collection import Collection
from anki.errors import CustomStudyError
from anki.scheduler_pb2 import CustomStudyRequest

Cram = CustomStudyRequest.Cram
# Each kind's lowest and highest amount: days, days and cards.
LIMITS = {"ahead": (1, 365), "forgot": (1, 30), "cram": (1, 9999)}


def study_tags(col: Collection, did: int) -> list[str]:
    """The tags on the deck's notes, subdecks included."""
    return [t.name for t in col.sched.custom_study_defaults(did).tags]


def start(col: Collection, did: int, kind: str, amount: int, tags: list[str]) -> int:
    """Build the session, replacing the last one, and return its deck. Raises
    ValueError with a message for the person when it can't."""
    if kind not in LIMITS:
        raise ValueError("Unknown kind of custom study.")
    low, high = LIMITS[kind]
    if not low <= amount <= high:
        raise ValueError(f"Enter a number from {low} to {high}.")
    if col.decks.is_filtered(did):
        raise ValueError("Custom study doesn't work from a filtered deck.")
    request = CustomStudyRequest(deck_id=did)
    if kind == "ahead":
        request.review_ahead_days = amount
    elif kind == "forgot":
        request.forgot_days = amount
    else:
        request.cram.CopyFrom(Cram(kind=Cram.CRAM_KIND_ALL, card_limit=amount, tags_to_include=tags))
    try:
        col.sched.custom_study(request)
    except CustomStudyError as e:
        raise ValueError(str(e)) from e
    return col.decks.get_current_id()  # Anki selects the session it built
