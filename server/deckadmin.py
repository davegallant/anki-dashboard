"""Create, rename, fold, rebuild and export decks. Each raises ValueError with a
message for the person when it can't."""

from __future__ import annotations

import re
from pathlib import Path

from anki.collection import Collection, DeckIdLimit, ExportAnkiPackageOptions
from anki.decks import DeckCollapseScope
from anki.errors import FilteredDeckError

from .manage import _deck


def _name(col: Collection, text: str, did: int | None = None) -> str:
    """A full deck name, :: between levels, that no other deck has. Anki would take
    a blank or taken name too, and store "blank" or add a "+"."""
    parts = [" ".join(part.split()) for part in text.split("::")]
    if not all(parts):
        raise ValueError("Type a name, with :: before a subdeck.")
    name = "::".join(parts)
    if col.decks.id_for_name(name) not in (None, did):
        raise ValueError("There is already a deck with that name.")
    return name


def create(col: Collection, text: str) -> str:
    name = _name(col, text)
    try:
        return col.decks.name(col.decks.add_normal_deck_with_name(name).id)
    except FilteredDeckError as e:
        raise ValueError("Filtered decks can't have subdecks.") from e


def rename(col: Collection, did: int, text: str) -> str:
    """Its subdecks come along. A name under another deck moves it there."""
    if _deck(col, did)["name"] != (name := _name(col, text, did)):
        try:
            col.decks.rename(did, name)
        except FilteredDeckError as e:
            raise ValueError("Filtered decks can't have subdecks.") from e
    return col.decks.name(did)


def fold(col: Collection, did: int, folded: bool) -> None:
    """Hide or show the subdecks on the deck list, as Anki's own does."""
    _deck(col, did)
    col.decks.set_collapsed(did, folded, DeckCollapseScope.REVIEWER)


def _filtered(col: Collection, did: int) -> None:
    _deck(col, did)
    if not col.decks.is_filtered(did):
        raise ValueError("Only a filtered deck can do that.")


def rebuild(col: Collection, did: int) -> int:
    """Fill a filtered deck again from its search; how many cards it found."""
    _filtered(col, did)
    return col.sched.rebuild_filtered_deck(did).count


def empty(col: Collection, did: int) -> None:
    """Send a filtered deck's cards back to their decks."""
    _filtered(col, did)
    col.sched.empty_filtered_deck(did)


def export(col: Collection, did: int, path: Path, progress: bool) -> None:
    """An .apkg of the deck and its subdecks with their media, in the format older
    Anki versions read too; `progress` adds review history and deck options."""
    _deck(col, did)
    if not col.decks.card_count(col.decks.deck_and_child_ids(did), include_subdecks=False):
        raise ValueError("That deck has no cards to export.")
    col.export_anki_package(
        out_path=str(path), limit=DeckIdLimit(did),
        options=ExportAnkiPackageOptions(with_scheduling=progress, with_deck_configs=progress, with_media=True, legacy=True))


def file_name(col: Collection, did: int) -> str:
    return re.sub(r'[\x00-\x1f\x7f/\\:*?"<>|]+', "_", col.decks.name(did).replace("::", " - "))[:100] + ".apkg"
