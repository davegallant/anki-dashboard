"""The card browser: find cards with Anki's search and look at them."""

from __future__ import annotations

import html
from datetime import datetime, timedelta
from urllib.parse import urlencode

from anki.collection import Collection, SearchNode
from anki.errors import SearchError

from .decks import PLAY_RE, TYPE_RE, TYPEANS_SLOT, _build_queue, card_sides, compare_typed, other_decks

PER_PAGE = 50
MAX_QUERY = 500


def find(col: Collection, query: str, did: int | None) -> list[int]:
    """Card ids for an Anki search, optionally within a deck and its subdecks,
    in the order of Anki's Sort Field. Raises SearchError on a bad search."""
    nodes: list = [SearchNode(deck=col.decks.name(did))] if did else []
    if query.strip():
        nodes.append(SearchNode(parsable_text=query))
    search = col.build_search_string(*nodes) if nodes else ""
    return list(col.find_cards(search, order=col.get_browser_column("noteFld")))


def _line(col: Collection, text: str) -> str:
    text = TYPE_RE.sub("", PLAY_RE.sub("", text))
    return col._backend.html_to_text_line(text=text, preserve_media_filenames=True).strip()


def status(col: Collection, card) -> str:
    """Where the card is in Anki's scheduling, in a word or a date."""
    if card.queue == -1:
        return "Suspended"
    if card.queue in (-2, -3):
        return "Buried"
    if card.type == 0:
        return "New"
    if card.type in (1, 3):
        return "Learning"
    days = (card.odue or card.due) - col.sched.today
    if days <= 0:
        return "Due"
    d = datetime.fromtimestamp(col.sched.day_cutoff - 86400).date() + timedelta(days=days)
    return f"{d:%b} {d.day}, {d.year}"


def row(col: Collection, cid: int) -> dict:
    card = col.get_card(cid)
    out = card.render_output(browser=True)
    question, answer = _line(col, out.question_text), _line(col, out.answer_text)
    if answer.startswith(question):  # most backs repeat the front
        answer = answer[len(question):].strip()
    return {"cid": cid, "question": question[:200], "answer": answer[:200], "flag": card.user_flag(),
            "deck": col.decks.name(card.odid or card.did), "status": status(col, card)}


def preview(col: Collection, cid: int) -> dict:
    card = col.get_card(cid)
    sides = card_sides(col, card)
    if sides["typing"]:
        sides["answer"] = sides["answer"].replace(TYPEANS_SLOT, compare_typed(col, cid, ""))
    return {"cid": cid, "ord": card.ord, "status": status(col, card), "suspended": card.queue == -1, **sides}


def unsuspend(col: Collection, cid: int) -> None:
    _build_queue(col)
    col.sched.unsuspend_cards([cid])


def browse_page(col: Collection, query: str, did: int | None, page: int) -> str:
    query = query[:MAX_QUERY]
    decks = other_decks(col, include_hidden=True)
    if did not in {d["id"] for d in decks}:
        did = None
    error, cids = "", []
    try:
        cids = find(col, query, did)
    except SearchError as e:
        error = f'<p class="err">{html.escape(str(e))}</p>'
    pages = max(1, -(-len(cids) // PER_PAGE))
    page = min(max(1, page), pages)
    rows = "".join(_row_html(row(col, c)) for c in cids[(page - 1) * PER_PAGE:page * PER_PAGE])
    options = "".join(f'<option value="{d["id"]}"{" selected" if d["id"] == did else ""}>'
                      f'{"&nbsp;" * 4 * d["depth"]}{html.escape(d["name"])}</option>' for d in decks)

    def link(to: int, label: str) -> str:
        if not 1 <= to <= pages:
            return f'<span class="tab off">{label}</span>'
        args = urlencode({"q": query, "deck": did or "", "page": to})
        return f'<a class="tab" href="/browse?{html.escape(args)}">{label}</a>'
    pager = f'<nav class="pager">{link(page - 1, "← Previous")}<span>Page {page:,} of {pages:,}</span>{link(page + 1, "Next →")}</nav>'
    return PAGE.format(
        query=html.escape(query, quote=True), options=options, error=error, rows=rows,
        count="" if error else f'<p class="note">{len(cids):,} card{"" if len(cids) == 1 else "s"}</p>',
        pager=pager if pages > 1 else "")


def _row_html(r: dict) -> str:
    flag = f'<span class="flag f{r["flag"]}" title="Flagged">⚑</span>' if r["flag"] else ""
    return (f'<li><button type="button" data-cid="{r["cid"]}"><span class="q">{flag}{html.escape(r["question"]) or "(empty)"}</span>'
            f'<span class="a">{html.escape(r["answer"])}</span>'
            f'<span class="meta">{html.escape(r["deck"].replace("::", " › "))} · <span class="status">{r["status"]}</span></span></button></li>')


PAGE = """<link rel="stylesheet" href="/static/browse.css"><link rel="stylesheet" href="/static/editor.css">
<main class="browse"><h1>🔎 Browse</h1>
<form class="filters" action="/browse"><input type="search" name="q" value="{query}" maxlength="500" placeholder="Search cards" aria-label="Search cards"
 autocapitalize="off" autocomplete="off" spellcheck="false">
<select name="deck" aria-label="Deck"><option value="">All decks</option>{options}</select><button class="btn primary">Search</button></form>
<p class="note">Plain words, or Anki's searches such as <code>tag:verb</code>, <code>is:due</code>, <code>is:suspended</code>, <code>flag:1</code>
or <code>prop:lapses&gt;3</code>.</p>
{error}{count}
<div class="split"><div><ul class="cards">{rows}</ul>{pager}</div>
<aside id="preview" hidden><div class="tools"><button class="btn" id="side">Show answer</button>
<button class="btn" id="replay" title="Replay audio">🔊</button><button class="btn" id="edit" title="Edit note (E)">Edit</button><button class="btn" id="suspend">Suspend</button>
<button class="btn" id="close" aria-label="Close">✕</button></div>
<iframe id="card" sandbox="allow-scripts" allow="focus-without-user-activation" title="card"></iframe></aside></div>
</main><script src="/static/card.js"></script><script src="/static/editor.js"></script><script src="/static/browse.js"></script>"""
