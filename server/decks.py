"""Plain Anki for every deck: a deck list and Anki's own review queue."""

from __future__ import annotations

import html
import json
import re
import time

from anki.collection import Collection
from anki.decks import DEFAULT_DECK_ID
from anki.errors import InvalidInput
from anki.scheduler.v3 import CardAnswer
from anki.scheduler_pb2 import QueuedCards
from anki.sound import SoundOrVideoTag
from anki.utils import ids2str

PLAY_RE = re.compile(r"\[anki:play:([qa]):(\d+)\]")
# Anki's type-in-the-answer marker: {{type:Field}}, {{type:cloze:Field}}, {{type:nc:Field}}.
TYPE_RE = re.compile(r"\[\[type:(.+?)\]\]")
# Where the comparison goes on the back; the review page fills it in.
TYPEANS_SLOT = "<!--typeans-->"
# Days until a card is due: 5, or 5-7 for a random day between. Anki's "5!", which
# also changes the interval, isn't offered.
DAYS_RE = re.compile(r"([0-9]{1,4})(?:-([0-9]{1,4}))?")
MARKED = "marked"  # the tag Anki's Mark Note sets
# Which of the three counts a card belongs to, by the queue Anki took it from.
QUEUES = {QueuedCards.NEW: "new", QueuedCards.LEARNING: "learn", QueuedCards.REVIEW: "review"}
RATINGS = {1: CardAnswer.AGAIN, 2: CardAnswer.HARD, 3: CardAnswer.GOOD, 4: CardAnswer.EASY}


def choices(col: Collection, cid: int) -> list[dict]:
    """Anki's four answer buttons with the interval each would give."""
    labels = col.sched.describe_next_states(col._backend.get_scheduling_states(cid))
    names = ["Again", "Hard", "Good", "Easy"]
    return [{"rating": i + 1, "name": names[i], "interval": labels[i]} for i in range(4)]


def _build_queue(col: Collection) -> None:
    """A sync drops Anki's study queue; without one, undoing the next step
    wouldn't bring its card back up."""
    col.sched.get_queued_cards(fetch_limit=1)


def answer(col: Collection, cid: int, rating: int, ms: int) -> None:
    """Answer through Anki's scheduler; `ms` is capped at 60 s like Anki."""
    _build_queue(col)
    card = col.get_card(cid)
    card.timer_started = time.time() - max(0, min(ms, 60000)) / 1000
    states = col._backend.get_scheduling_states(cid)
    reply = col.sched.build_answer(card=card, states=states, rating=RATINGS[rating])
    try:
        col.sched.answer_card(reply)
    except InvalidInput:
        # "not at top of queue": a rebuilt queue can mix new and due cards in
        # another order than when this card was shown. The error drops the queue,
        # and without one Anki takes the answer to any card.
        col.sched.answer_card(reply)


def bury(col: Collection, cid: int) -> None:
    """Put the card off until tomorrow."""
    _build_queue(col)
    col.sched.bury_cards([cid])


def suspend(col: Collection, cid: int) -> None:
    """Stop the card coming up until it's unsuspended."""
    _build_queue(col)
    col.sched.suspend_cards([cid])


def set_flag(col: Collection, cid: int, flag: int) -> None:
    """Anki's coloured flags: 1 red to 7 purple, 0 none."""
    col.set_user_flag_for_cards(flag, [cid])


def bury_note(col: Collection, cid: int) -> None:
    """Put every card of the card's note off until tomorrow."""
    _build_queue(col)
    col.sched.bury_notes([col.get_card(cid).nid])


def suspend_note(col: Collection, cid: int) -> None:
    """Stop every card of the card's note coming up until it's unsuspended."""
    _build_queue(col)
    col.sched.suspend_notes([col.get_card(cid).nid])


def set_due(col: Collection, cid: int, days: str) -> None:
    """Make the card due in some days, as a review card."""
    days = days.strip()
    m = DAYS_RE.fullmatch(days)
    if not m or (m[2] and int(m[1]) > int(m[2])):
        raise ValueError("Enter days as 5 or 5-7.")
    _build_queue(col)
    col.sched.set_due_date([cid], days)


def reset(col: Collection, cid: int) -> None:
    """Make the card new again, in its original place among the new cards."""
    _build_queue(col)
    col.sched.schedule_cards_as_new([cid], restore_position=True, reset_counts=False)


def set_marked(col: Collection, cid: int, on: bool) -> None:
    """Anki's Mark Note, which is a tag on the note."""
    nid = col.get_card(cid).nid
    if on:
        col.tags.bulk_add([nid], MARKED)
    else:
        col.tags.bulk_remove([nid], MARKED)


def can_undo(col: Collection) -> bool:
    """Whether Anki's last step was made while reviewing. Anything else, such as
    opening another deck or a change in Settings, isn't this page's to undo; a
    sync clears Anki's undo history."""
    tr = col.tr
    return col.undo_status().undo in (tr.actions_answer_card(), tr.studying_bury(),
                                      tr.studying_suspend(), tr.actions_set_flag(),
                                      tr.actions_set_due_date(), tr.actions_forget_card(),
                                      tr.actions_update_tag(), tr.actions_remove_tag(),  # mark and unmark
                                      tr.actions_update_note())


def undo(col: Collection) -> bool:
    """Take back the last review step; the card it touched comes up next."""
    if not can_undo(col):
        return False
    col.undo()
    return True


def other_decks(col: Collection, include_hidden: bool = False, include_empty: bool = False) -> list[dict]:
    """Every deck with cards, in Anki's tree order. Counts are Anki's own
    (with daily limits), so a parent includes its subdecks. `folded` is Anki's
    collapsed state, for decks with subdecks here; `under_fold` ones are inside one."""
    from .manage import hidden_ids
    hidden = hidden_ids(col)
    out: list[dict] = []

    def walk(node, depth: int, under_hidden: bool = False, under_fold: bool = False) -> None:
        for child in node.children:
            if ((not include_empty or (child.deck_id == DEFAULT_DECK_ID and not child.children))
                    and col.decks.card_count(col.decks.deck_and_child_ids(child.deck_id), include_subdecks=False) == 0):
                continue  # Anki leaves out an empty Default too
            is_hidden = under_hidden or child.deck_id in hidden
            if is_hidden and not include_hidden:
                continue
            deck = {"id": child.deck_id, "name": child.name, "depth": depth, "hidden": is_hidden, "under_fold": under_fold,
                        "new": child.new_count, "learn": child.learn_count, "review": child.review_count}
            out.append(deck)
            before = len(out)
            walk(child, depth + 1, is_hidden, under_fold or child.collapsed)
            deck["parent"] = len(out) > before
            deck["folded"] = deck["parent"] and child.collapsed

    walk(col.sched.deck_due_tree(), 0)
    return out


SOUND_RE = re.compile(r"\[sound:.*?\]")


def _sounds(tags) -> list[str | dict]:
    """What a side plays, in order: a media file's name, or text for the browser
    to read out. One entry per tag, since the play markers count them all."""
    return [t.filename if isinstance(t, SoundOrVideoTag) else
            {"text": SOUND_RE.sub("", t.field_text).strip(), "lang": t.lang, "speed": round(t.speed, 2)} for t in tags]


def _render(text: str, sounds: dict[str, list[str | dict]]) -> str:
    """Swap Anki's play markers for buttons the review page wires up."""
    def sub(m: re.Match) -> str:
        side, i = m.group(1), int(m.group(2))
        names = sounds[side]
        if i >= len(names):
            return ""
        kind, value = ("src", names[i]) if isinstance(names[i], str) else ("say", json.dumps(names[i]))
        return f'<a class="anki-play" href="#" data-{kind}="{html.escape(value, quote=True)}">🔊</a>'
    return PLAY_RE.sub(sub, text)


def _type_field(col: Collection, card, text: str) -> dict | None:
    """The card's type-in-the-answer field, like Anki's reviewer: its name, the
    expected answer, its font, and whether to compare combining characters."""
    m = TYPE_RE.search(text)
    if not m:
        return None
    name, cloze, combining = m.group(1), False, True
    if name.startswith("cloze:"):
        name, cloze = name[6:], True
    if name.startswith("nc:"):
        name, combining = name[3:], False
    note = card.note()
    field = next((f for f in note.note_type()["flds"] if f["name"] == name), None)
    if field is None:
        return {"name": name, "missing": True}
    expected = note[name]
    if cloze:
        expected = col.extract_cloze_for_typing(expected, card.ord + 1)
    if not expected:
        return {"name": name, "missing": False, "empty": True}  # Anki drops the box
    return {"name": name, "missing": False, "expected": expected, "combining": combining,
            "style": f"font-family: '{html.escape(field['font'], quote=True)}'; font-size: {int(field['size'])}px;"}


def _type_question(field: dict | None, text: str) -> str:
    if field is None:
        return text
    if field.get("empty"):
        box = ""
    elif field["missing"]:
        box = f"(type answer field {html.escape(field['name'])} not found)"
    else:
        box = f'<center><input type="text" id="typeans" autocomplete="off" style="{field["style"]}"></center>'
    return TYPE_RE.sub(lambda m: box, text)


def _type_answer(field: dict | None, text: str) -> str:
    if field is None:
        return text
    return TYPE_RE.sub(lambda m: "" if field["missing"] or field.get("empty") else TYPEANS_SLOT, text)


def compare_typed(col: Collection, cid: int, typed: str) -> str:
    """Anki's diff of what was typed against the field, for the back of the card."""
    return compare_card(col, col.get_card(cid), typed)


def compare_card(col: Collection, card, typed: str) -> str:
    field = _type_field(col, card, card.question())
    if field is None or field["missing"] or field.get("empty"):
        return ""
    # The backend strips the field's HTML and sounds, and wraps the diff in <code id=typeans>.
    diff = col.compare_answer(field["expected"], typed, field["combining"])
    return f'<div style="{field["style"]}">{diff}</div>'


def card_sides(col: Collection, card) -> dict:
    """Both sides as HTML for the card frame, with their sounds."""
    sounds = {"q": _sounds(card.question_av_tags()), "a": _sounds(card.answer_av_tags())}
    question = card.question()
    field = _type_field(col, card, question)
    return {
        "question": _render(_type_question(field, question), sounds),
        "answer": _render(_type_answer(field, card.answer()), sounds),
        "typing": bool(field and not field["missing"] and not field.get("empty")),
        "audio": sounds,
    }


def next_card(col: Collection, did: int) -> dict:
    col.decks.select(did)
    q = col.sched.get_queued_cards(fetch_limit=1)
    counts = {"new": q.new_count, "learn": q.learning_count, "review": q.review_count}
    undoable = can_undo(col)
    if not q.cards:
        # New cards left that today's limit held back: the done screen offers more.
        held = q.new_count == 0 and bool(col.db.scalar(
            f"select 1 from cards where queue = 0 and did in {ids2str(col.decks.deck_and_child_ids(did))} limit 1"))
        return {"counts": counts, "card": None, "more": held, "undo": undoable,
                "custom": not col.decks.is_filtered(did)}
    card = col.get_card(q.cards[0].card.id)
    return {"counts": counts, "undo": undoable, "card": {
        "cid": card.id, "ord": card.ord, "flag": card.user_flag(), "marked": card.note().has_tag(MARKED), "queue": QUEUES[q.cards[0].queue],
        "autoplay": card.autoplay(),  # the deck preset's; the original deck's in a filtered deck
        **card_sides(col, card),
        "choices": choices(col, card.id),
    }}


DECK_PAGE = """<style>
.decks {{ max-width: 680px; margin: 8px auto 32px; padding: 0 16px; font-size: 18px; color: var(--sh-ink, #3b2f2a); }}
.decks .head, .decks .deck {{ display: flex; gap: 12px; align-items: center; padding: 12px 16px; }}
.decks .head {{ color: var(--sh-mute, #8a7a70); font-size: 14px; }}
.decks .deck {{ background: var(--sh-card, #fff); border-radius: 14px; margin: 6px 0; text-decoration: none; color: inherit;
  box-shadow: 0 1px 3px rgba(0,0,0,.08); }}
.decks .line {{ position: relative; }} .decks .line[hidden] {{ display: none; }}
.decks .fold {{ position: absolute; top: 0; bottom: 0; width: 34px; padding: 0; border: 0; background: none; color: var(--sh-mute, #8a7a70);
  font: inherit; font-size: 15px; }}
.decks .name {{ flex: 1; }}
.decks .n {{ width: 3.2em; text-align: right; font-variant-numeric: tabular-nums; }}
.decks .new {{ color: #1f6fd1; }} .decks .learn {{ color: #d14b1f; }} .decks .due {{ color: #2fb67c; }}
.decks .n.zero {{ color: var(--sh-mute, #8a7a70); opacity: .45; }}
.decks .studied {{ text-align: center; margin: 28px 0 0; font-size: 16px; color: var(--sh-mute, #8a7a70); }}
</style>
<div class="decks">{rows}</div>{script}"""


# Not passed through str.format, so braces are single.
FOLD_SCRIPT = """<script>
document.querySelector(".decks").addEventListener("click", async (e) => {
  const b = e.target.closest(".fold");
  if (!b) return;
  const folded = b.getAttribute("aria-expanded") === "true";
  b.setAttribute("aria-expanded", String(!folded));
  b.textContent = folded ? "▸" : "▾";
  let inside = Infinity;  // the depth below which rows are folded away
  for (const line of document.querySelectorAll(".decks .line")) {
    const depth = Number(line.dataset.depth), fold = line.querySelector(".fold");
    line.hidden = depth > inside;
    if (line.hidden) continue;
    inside = fold && fold.getAttribute("aria-expanded") === "false" ? depth : Infinity;
  }
  const r = await fetch("/api/decks/fold", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ did: Number(b.value), folded }) }).catch(() => null);
  if (r && r.status === 401) location.href = "/login";
});
</script>"""


def studied_today(col: Collection) -> str:
    """Anki's "Studied 151 cards in 38 minutes today (15.19s/card)", on one line and
    without the invisible marks Anki puts around numbers."""
    return " ".join(col.studied_today().translate({0x2068: None, 0x2069: None}).split())


def deck_list_html(decks: list[dict], studied: str = "") -> str:
    """Home: every deck, like Anki's deck list, with its "Studied … today" line below."""
    def n(value: int, cls: str) -> str:
        return f'<span class="n {cls}{" zero" if value == 0 else ""}">{value}</span>'
    parents = any(d.get("parent") for d in decks)
    pad = 34 if parents else 16  # room for the arrows

    def arrow(d: dict) -> str:
        if not d.get("parent"):
            return ""
        label = html.escape(f"Subdecks of {d['name']}", quote=True)
        return (f'<button type="button" class="fold" value="{d["id"]}" style="left:{d["depth"] * 24}px" aria-label="{label}" '
                f'aria-expanded="{"false" if d["folded"] else "true"}">{"▸" if d["folded"] else "▾"}</button>')
    rows = "".join(
        f'<div class="line"{" hidden" if d.get("under_fold") else ""} data-depth="{d["depth"]}">'
        f'<a class="deck" href="/study/deck/{d["id"]}" style="padding-left:{pad + d["depth"] * 24}px">'
        f'<span class="name">{html.escape(d["name"])}</span>'
        f'{n(d["new"], "new")}{n(d["learn"], "learn")}{n(d["review"], "due")}</a>{arrow(d)}</div>'
        for d in decks)
    head = ('<div class="head"><span class="name">Deck</span><span class="n">New</span>'
            '<span class="n">Learn</span><span class="n">Due</span></div>') if decks else ""
    return DECK_PAGE.format(rows=head + rows + (f'<p class="studied">{html.escape(studied)}</p>' if studied else ""),
                            script=FOLD_SCRIPT if parents else "")
