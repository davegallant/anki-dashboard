"""Change many cards at once, for the card browser."""

from __future__ import annotations

from anki.collection import Collection
from anki.utils import ids2str

ACTIONS = ("suspend", "unsuspend", "flag", "tag", "untag", "move", "delete")


def _existing(col: Collection, cids: list[int]) -> list[int]:
    return col.db.list(f"select id from cards where id in {ids2str(cids)}")


def _notes(col: Collection, cids: list[int]) -> list[int]:
    return col.db.list(f"select distinct nid from cards where id in {ids2str(cids)}")


def _n(count: int, noun: str) -> str:
    return f"{count:,} {noun}{'' if count == 1 else 's'}"


def count(col: Collection, cids: list[int]) -> dict:
    """What deleting would take: whole notes, with every card of theirs."""
    nids = _notes(col, cids)
    return {"notes": len(nids), "cards": col.db.scalar(f"select count() from cards where nid in {ids2str(nids)}")}


def _token(col: Collection) -> str:
    """Names Anki's last step, so that undo only ever takes back that one."""
    status = col.undo_status()
    return f"{status.last_step} {status.undo}" if status.undo else ""


def run(col: Collection, cids: list[int], action: str, value) -> dict:
    """Do one of ACTIONS to the cards, or to their notes; `value` is the flag, tags
    or deck. Returns what happened and what `undo` needs to take it back."""
    cids = _existing(col, cids)
    if not cids:
        raise ValueError("Those cards are gone.")
    if action == "suspend":
        changed = col.sched.suspend_cards(cids).count
        message = f"Suspended {_n(changed, 'card')}."
    elif action == "unsuspend":
        # Anki's call also unburies, so it only gets the suspended ones.
        cids = col.db.list(f"select id from cards where queue = -1 and id in {ids2str(cids)}")
        changed = len(cids)
        if cids:
            col.sched.unsuspend_cards(cids)
        message = f"Unsuspended {_n(changed, 'card')}."
    elif action == "flag":
        changed = col.set_user_flag_for_cards(value, cids).count
        message = f"Flagged {_n(changed, 'card')}." if value else f"Took the flag off {_n(changed, 'card')}."
    elif action in ("tag", "untag"):
        tags = " ".join(col.tags.split(value))
        if not tags:
            raise ValueError("Type at least one tag.")
        change = col.tags.bulk_add if action == "tag" else col.tags.bulk_remove
        changed = change(_notes(col, cids), tags).count
        message = f"Tagged {_n(changed, 'note')}." if action == "tag" else f"Removed tags from {_n(changed, 'note')}."
    elif action == "move":
        deck = col.decks.get(value, default=False)
        if not deck or col.decks.is_filtered(value):
            raise ValueError("Pick a deck that isn't filtered.")
        changed = col.set_deck(cids, value).count
        message = f"Moved {_n(changed, 'card')} to {deck['name'].replace('::', ' › ')}."
    elif action == "delete":
        nids = _notes(col, cids)
        changed = col.remove_notes(nids).count  # cards
        message = f"Deleted {_n(len(nids), 'note')} and {'its' if len(nids) == 1 else 'their'} {_n(changed, 'card')}."
    else:
        raise ValueError("Unknown action.")
    if not changed:
        return {"message": "Nothing to change.", "undo": None}
    return {"message": message, "undo": _token(col)}


def undo(col: Collection, token: str) -> None:
    """Take back the action that `run` gave this token for, if it's still the last step."""
    if not token or token != _token(col):
        raise ValueError("Something changed or synced since, so this can't be undone here.")
    col.undo()
