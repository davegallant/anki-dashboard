"""Edit a note's fields and tags. Fields are the note's own HTML, as Anki stores it."""

from __future__ import annotations

from anki.collection import Collection
from anki.notes import NoteFieldsCheckResult as Check
from anki.template import TemplateRenderContext

from .decks import TYPEANS_SLOT, _build_queue, card_sides, compare_card

# Anki's own checks, which it shows while editing.
PROBLEMS = {
    Check.EMPTY: "The first field is empty.",
    Check.DUPLICATE: "Another note of this type has the same first field.",
    Check.MISSING_CLOZE: "There is no cloze deletion, such as {{c1::word}}.",
    Check.NOTETYPE_NOT_CLOZE: "There is a cloze deletion, but the note type isn't Cloze.",
    Check.FIELD_NOT_CLOZE: "There is a cloze deletion in a field the cards don't use for one.",
}


class Warn(Exception):
    """Something to confirm before saving; its text, sent back, confirms it."""


def _tags(note) -> str:
    return " ".join(sorted(note.tags, key=str.casefold))


def read(col: Collection, cid: int) -> dict:
    note = col.get_card(cid).note()
    return {"fields": [{"name": name, "html": value} for name, value in note.items()], "tags": _tags(note)}


def _set(note, name: str, value: str) -> None:
    if name not in note:
        raise ValueError(f"There is no {name} field any more: the note type changed. Close this and open it again.")
    note[name] = value.replace("\x1f", "")  # what Anki stores between fields


def draft(col: Collection, cid: int, fields: dict[str, str]) -> dict:
    """Both sides of the card as they would be with these fields. Nothing is saved."""
    card = col.get_card(cid)
    note = card.note()
    for name, value in fields.items():
        _set(note, name, value)
    card._note = note
    template = {**card.template(), "ord": card.ord}  # cloze cards share one template; this says which one it is
    card.set_render_output(TemplateRenderContext.from_card_layout(
        note, card, notetype=note.note_type(), template=template, fill_empty=False).render())
    sides = card_sides(col, card)
    if sides["typing"]:
        sides["answer"] = sides["answer"].replace(TYPEANS_SLOT, compare_card(col, card, ""))
    return {"ord": card.ord, **sides}


def edit(col: Collection, cid: int, fields: dict[str, list[str]], tags: list[str] | None, accept: str) -> None:
    """Save changed fields and tags, each given as [what it was when opened, what it is now].
    Raises Warn for a change made elsewhere meanwhile or a new problem Anki
    finds, unless `accept` is that warning."""
    note = col.get_card(cid).note()
    before, had = (list(note.fields), sorted(note.tags)), note.fields_check()
    warnings = []
    for name, (was, now) in fields.items():
        stored = note[name] if name in note else ""
        _set(note, name, now)
        if stored not in (was, now):
            warnings.append(f"{name} changed somewhere else since you opened this. Saving replaces that.")
    if tags is not None:
        was, now = (set(col.tags.split(t)) for t in tags)
        if set(note.tags) not in (was, now):
            warnings.append("Tags changed somewhere else since you opened this. Saving replaces that.")
        note.tags = sorted(now)
    if (list(note.fields), sorted(note.tags)) == before:
        return
    problem = note.fields_check()
    if problem != had and problem in PROBLEMS:
        warnings.append(PROBLEMS[problem])
    warning = " ".join(warnings)
    if warning and warning != accept:
        raise Warn(warning)
    _build_queue(col)
    col.update_note(note)
