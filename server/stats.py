"""The Stats page: Anki's own numbers for the whole collection or one deck."""

from __future__ import annotations

import html
import math
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from anki.collection import Collection, SearchNode

RANGES = {"month": ("Month", 30, 1), "year": ("Year", 364, 7)}  # label, days, days per bar


@dataclass(frozen=True)
class Bar:
    label: str
    value: int


def _day(d: date) -> str:
    return f"{d:%b} {d.day}"


def _bars(counts: dict[int, int], today: date, days: int, per: int, ahead: bool) -> list[Bar]:
    """Daily counts (0 is today) as bars in date order, `per` days each."""
    out = []
    for i in range(days // per):
        offsets = range(i * per, (i + 1) * per)
        if not ahead:
            offsets = [-o for o in reversed(offsets)]
        first, last = (today + timedelta(days=o) for o in (offsets[0], offsets[-1]))
        label = _day(first) if per == 1 else f"{_day(first)} – {_day(last)}"
        out.append(Bar(label, sum(counts.get(o, 0) for o in offsets)))
    return out if ahead else out[::-1]


def _streak(counts: dict[int, int]) -> int:
    """Days in a row with reviews; today only counts once it has some."""
    day = 0 if counts.get(0) else -1
    n = 0
    while counts.get(day):
        n, day = n + 1, day - 1
    return n


def collect(col: Collection, did: int | None, span: str) -> dict:
    """Everything the page shows, from the data behind Anki's own graphs."""
    _, days, per = RANGES[span]
    search = col.build_search_string(SearchNode(deck=col.decks.name(did))) if did else ""
    g = col._backend.graphs(search=search, days=365)
    # Anki's day ends at the rollover hour, so 1 AM still belongs to yesterday.
    today = datetime.fromtimestamp(col.sched.day_cutoff - 86400).date()
    done = {day: r.learn + r.relearn + r.young + r.mature + r.filtered for day, r in g.reviews.count.items()}
    due: dict[int, int] = {}
    for day, n in g.future_due.future_due.items():
        due[max(day, 0)] = due.get(max(day, 0), 0) + n  # overdue cards are due today
    r = getattr(g.true_retention, span)
    passed, failed = r.young_passed + r.mature_passed, r.young_failed + r.mature_failed
    c = g.card_counts.excluding_inactive
    return {
        "today": g.today.answer_count,
        "minutes": round(g.today.answer_millis / 60000),
        "streak": _streak(done),
        "retention": round(passed * 100 / (passed + failed)) if passed + failed else None,
        "reviews": _bars(done, today, days, per, ahead=False),
        "due": _bars(due, today, days, per, ahead=True),
        "cards": [("New", c.newCards), ("Learning", c.learn + c.relearn), ("Young", c.young), ("Mature", c.mature),
                  ("Suspended or buried", c.suspended + c.buried)],
    }


def _top(value: int) -> int:
    """A round number at or above value for the top of the axis, with a whole half."""
    if value <= 2:
        return 2
    size = 10 ** int(math.log10(value))
    return next(int(m * size) for m in (1, 2, 4, 6, 8, 10) if m * size >= value and m * size % 2 == 0)


def _table(head: tuple[str, str], rows: list[tuple[str, int]]) -> str:
    body = "".join(f"<tr><td>{html.escape(a)}</td><td>{b:,}</td></tr>" for a, b in rows)
    return (f'<details><summary>Table</summary><table><tr><th>{head[0]}</th><th>{head[1]}</th></tr>{body}</table></details>')


def _chart(title: str, note: str, bars: list[Bar], unit: str, per: int) -> str:
    top = _top(max(b.value for b in bars))
    slots = "".join(
        f'<i tabindex="0" role="img" aria-label="{b.label}: {b.value:,} {unit}" data-tip="{b.label}" data-value="{b.value:,} {unit}">'
        + (f'<b style="height:{b.value * 100 / top:.2f}%"></b>' if b.value else "") + "</i>" for b in bars)
    ends = f"<span>{bars[0].label.split(' – ')[0]}</span><span>{bars[-1].label.split(' – ')[-1]}</span>"
    return (f'<section><h2>{title}</h2><p class="note">{note}</p><div class="plot">'
            f'<div class="axis"><span>{top:,}</span><span>{top // 2:,}</span><span>0</span></div>'
            f'<div class="bars">{slots}</div></div><div class="ends">{ends}</div>'
            f'{_table(("Week" if per > 1 else "Day", unit.capitalize()), [(b.label, b.value) for b in bars])}</section>')


def _cards(cards: list[tuple[str, int]]) -> str:
    total = sum(n for _, n in cards)
    parts = "".join(f'<i class="c{i}" style="flex-grow:{n}" tabindex="0" role="img" aria-label="{name}: {n:,}" data-tip="{name}" '
                    f'data-value="{n:,} ({n * 100 / total:.0f}%)"></i>' for i, (name, n) in enumerate(cards) if n)
    legend = "".join(f'<li><i class="c{i}"></i>{name} <b>{n:,}</b></li>' for i, (name, n) in enumerate(cards))
    return (f'<section><h2>Cards</h2><p class="note">{total:,} in total. Mature cards have intervals of 21 days or more.</p>'
            f'<div class="split">{parts}</div><ul class="legend">{legend}</ul></section>')


def stats_page(col: Collection, did: int | None, span: str) -> str:
    from .decks import other_decks
    decks = other_decks(col)
    if span not in RANGES:
        span = "month"
    if did not in {d["id"] for d in decks}:
        did = None
    s = collect(col, did, span)
    label, _, per = RANGES[span]
    options = "".join(f'<option value="{d["id"]}"{" selected" if d["id"] == did else ""}>'
                      f'{"&nbsp;" * 4 * d["depth"]}{html.escape(d["name"])}</option>' for d in decks)
    ranges = "".join(f'<label class="tab{" on" if k == span else ""}"><input type="radio" name="range" value="{k}"'
                     f'{" checked" if k == span else ""}>{v[0]}</label>' for k, v in RANGES.items())
    tiles = [("Reviews today", f'{s["today"]:,}'), ("Minutes today", f'{s["minutes"]:,}'),
             ("Day streak", f'{s["streak"]:,}'),
             (f"Retention, past {span}", "–" if s["retention"] is None else f'{s["retention"]}%')]
    each = "each day" if per == 1 else "each week"
    return (STYLE + '<main class="stats"><h1>📊 Stats</h1>'
            f'<form class="filters"><select name="deck" aria-label="Deck"><option value="">All decks</option>{options}</select>'
            f'<span class="ranges" role="group" aria-label="Range">{ranges}</span><noscript><button class="btn">Show</button></noscript></form>'
            + '<div class="tiles">' + "".join(f'<div><span>{k}</span><strong>{v}</strong></div>' for k, v in tiles) + "</div>"
            + _chart("Reviews", f"Answers given {each} over the past {span}.", s["reviews"], "reviews", per)
            + _chart("Upcoming", f"Cards coming due {each} over the next {span}. Overdue cards count as today.", s["due"], "cards due", per)
            + _cards(s["cards"]) + '<div id="tip" hidden></div></main>' + SCRIPT)


STYLE = """<style>
.stats { --s1: #257de0; --s2: #f47230; --s3: #00b894; --s4: #f2a600; --s5: #a3a8b3;
  max-width: 760px; margin: 8px auto 32px; padding: 0 16px; }
:root.dark .stats { --s1: #338ced; --s2: #e76624; --s3: #00a888; --s4: #d28e05; --s5: #6b7180; }
.stats h1 { font-size: 26px; } .stats h2 { font-size: 18px; margin: 0; }
.stats .note { color: var(--sh-mute); font-size: 14px; margin: 4px 0 14px; }
.stats .filters { display: flex; gap: 10px; flex-wrap: wrap; align-items: center; }
.stats select { font: inherit; font-size: 16px; padding: 8px 12px; border-radius: 14px; border: 2px solid var(--sh-line);
  background: var(--sh-card); color: var(--sh-ink); max-width: 100%; }
.stats .ranges { display: flex; gap: 6px; } .stats .ranges label { cursor: pointer; }
.stats .ranges input { position: absolute; opacity: 0; } .stats .ranges label:focus-within { outline: 2px solid var(--s1); outline-offset: 2px; }
.stats .tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 10px; margin: 14px 0; }
.stats .tiles div, .stats section { background: var(--sh-card); border-radius: 14px; padding: 16px; box-shadow: 0 1px 3px rgba(0,0,0,.08); }
.stats section { margin: 0 0 14px; }
.stats .tiles span { display: block; color: var(--sh-mute); font-size: 14px; } .stats .tiles strong { font-size: 28px; }
.stats .plot { display: flex; gap: 8px; height: 170px; }
.stats .axis { display: flex; flex-direction: column; justify-content: space-between; text-align: right; min-width: 2.2em;
  font-size: 12px; line-height: 1; color: var(--sh-mute); font-variant-numeric: tabular-nums; margin: -6px 0; }
.stats .bars { flex: 1; min-width: 0; display: flex; border-bottom: 1px solid var(--sh-line);
  background: linear-gradient(var(--sh-line), var(--sh-line)) top / 100% 1px no-repeat,
    linear-gradient(var(--sh-line), var(--sh-line)) center / 100% 1px no-repeat; }
.stats .bars i { flex: 1; min-width: 0; display: flex; align-items: flex-end; justify-content: center; padding: 0 1px; outline: none; }
.stats .bars b { width: 100%; max-width: 24px; min-height: 2px; border-radius: 4px 4px 0 0; background: var(--s1); }
.stats .bars i:hover b, .stats .bars i:focus-visible b { filter: brightness(1.25); }
.stats .bars i:hover, .stats .bars i:focus-visible { background: color-mix(in srgb, var(--sh-ink) 7%, transparent); }
.stats .ends { display: flex; justify-content: space-between; margin: 6px 0 0 calc(2.2em + 4px); font-size: 12px; color: var(--sh-mute); }
.stats .split { display: flex; gap: 2px; height: 28px; }
.stats .split i { min-width: 4px; flex-basis: 0; border-radius: 4px; }
.stats .c0 { background: var(--s1); } .stats .c1 { background: var(--s2); } .stats .c2 { background: var(--s3); }
.stats .c3 { background: var(--s4); } .stats .c4 { background: var(--s5); }
.stats .legend { list-style: none; display: flex; flex-wrap: wrap; gap: 6px 18px; margin: 12px 0 0; padding: 0; font-size: 14px; }
.stats .legend i { display: inline-block; width: 10px; height: 10px; border-radius: 3px; margin-right: 6px; }
.stats details { margin-top: 10px; font-size: 14px; color: var(--sh-mute); } .stats summary { cursor: pointer; }
.stats table { border-collapse: collapse; margin-top: 8px; color: var(--sh-ink); }
.stats th, .stats td { text-align: left; padding: 3px 24px 3px 0; } .stats td + td, .stats th + th { text-align: right; font-variant-numeric: tabular-nums; }
#tip { position: fixed; z-index: 3; pointer-events: none; padding: 6px 10px; border-radius: 10px; font-size: 13px; white-space: nowrap;
  background: var(--sh-ink); color: var(--sh-card); }
#tip b { display: block; }
</style>"""

SCRIPT = """<script>
(() => {
  const form = document.querySelector(".stats .filters"), tip = document.getElementById("tip");
  form.addEventListener("change", () => form.submit());
  const show = (e) => {
    const t = e.target.closest("[data-tip]");
    tip.hidden = !t;
    if (!t) return;
    const value = document.createElement("b");
    value.textContent = t.dataset.value;
    tip.replaceChildren(value, t.dataset.tip);
    const r = t.getBoundingClientRect(), w = tip.offsetWidth;
    tip.style.left = Math.max(8, Math.min(innerWidth - w - 8, r.left + r.width / 2 - w / 2)) + "px";
    tip.style.top = Math.max(8, r.top - tip.offsetHeight - 6) + "px";
  };
  const main = document.querySelector(".stats");
  main.addEventListener("pointerover", show); main.addEventListener("focusin", show);
  main.addEventListener("pointerleave", () => { tip.hidden = true; });
  addEventListener("scroll", () => { tip.hidden = true; }, { passive: true });
})();
</script>"""
