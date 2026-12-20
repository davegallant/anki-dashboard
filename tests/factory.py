"""Deck files for tests."""

from __future__ import annotations

from pathlib import Path

from anki.collection import Collection, DeckIdLimit, ExportAnkiPackageOptions


def make_apkg(tmp_path: Path, deck: str = "Kaishi Test", fronts=("q1", "q2")) -> Path:
    """A shared-deck style .apkg: one deck of Basic notes, no scheduling."""
    col = Collection(str(tmp_path / f"{deck}-src.anki2"))
    for front in fronts:
        note = col.new_note(col.models.by_name("Basic"))
        note["Front"], note["Back"] = front, "a"
        col.add_note(note, col.decks.id(deck))
    out = tmp_path / f"{deck}.apkg"
    col.export_anki_package(
        out_path=str(out),
        options=ExportAnkiPackageOptions(with_scheduling=False, with_deck_configs=True,
                                         with_media=True, legacy=False),
        limit=DeckIdLimit(col.decks.id_for_name(deck)))
    col.close()
    return out
