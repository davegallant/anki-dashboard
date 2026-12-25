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
    extra: str = ""  # more for the tooltip and the table

    def text(self, unit: str = "") -> str:
        return f"{self.value:,}{' ' + unit if unit else ''}{f' ({self.extra})' if self.extra else ''}"


# Days, up to and including, in steps that suit both new and years-old cards.
DAY_BUCKETS = (("1d", 1), ("2–3d", 3), ("4–7d", 7), ("1–2w", 14), ("2–4w", 30), ("1–2mo", 60), ("2–6mo", 182),
               ("6–12mo", 365), ("1–2y", 730), ("2y+", math.inf))


def _day_bars(counts: dict[int, int]) -> list[Bar]:
    totals = [0] * len(DAY_BUCKETS)
    for days, n in counts.items():
        totals[next(i for i, (_, top) in enumerate(DAY_BUCKETS) if days <= top)] += n
    return [Bar(label, n) for (label, _), n in zip(DAY_BUCKETS, totals)]


def _percent_bars(counts: dict[int, int]) -> list[Bar]:
    """0 to 100% in tens."""
    totals = [0] * 10
    for percent, n in counts.items():
        totals[min(percent // 10, 9)] += n
    return [Bar(f"{i * 10}–{i * 10 + 9 if i < 9 else 100}%", n) for i, n in enumerate(totals)]


def _ease_bars(counts: dict[int, int]) -> list[Bar]:
    totals: dict[int, int] = {}
    for percent, n in counts.items():
        totals[percent // 10 * 10] = totals.get(percent // 10 * 10, 0) + n
    return [Bar(f"{p}%", totals.get(p, 0)) for p in range(min(totals), max(totals) + 1, 10)]


def _correct(good: int, total: int) -> str:
    return f"{round(good * 100 / total)}% correct" if total else ""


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
    recent = f"one_{span}"
    buttons = getattr(g.buttons, recent)

    def filled(bars, counts) -> list[Bar] | None:
        return bars(dict(counts)) if any(counts.values()) else None
    return {
        "calendar": [(today - timedelta(days=d), done.get(-d, 0)) for d in range(364, -1, -1)],
        "buttons": [("Learning", list(buttons.learning)), ("Young", list(buttons.young)), ("Mature", list(buttons.mature))],
        "hours": [(h.total, h.correct) for h in getattr(g.hours, recent)],
        "added": _bars(dict(g.added.added), today, days, per, ahead=False),
        "intervals": filled(_day_bars, g.intervals.intervals),
        # Ease is SM-2's; FSRS has its own three.
        "ease": None if g.fsrs else filled(_ease_bars, g.eases.eases),
        "difficulty": filled(_percent_bars, g.difficulty.eases) if g.fsrs else None,
        "stability": filled(_day_bars, g.stability.intervals) if g.fsrs else None,
        "retrievability": filled(_percent_bars, g.retrievability.retrievability) if g.fsrs else None,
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


def _table(head: tuple[str, str], rows: list[tuple[str, str]]) -> str:
    body = "".join(f"<tr><td>{html.escape(a)}</td><td>{b}</td></tr>" for a, b in rows)
    return (f'<details><summary>Table</summary><table><tr><th>{head[0]}</th><th>{head[1]}</th></tr>{body}</table></details>')


def _plot(bars: list[Bar], unit: str, top: int, names: bool) -> str:
    """The bars with their axis; below, every bar's name or just the first and last."""
    slots = "".join(
        f'<i tabindex="0" role="img" aria-label="{b.label}: {b.text(unit)}" data-tip="{b.label}" data-value="{b.text(unit)}">'
        + (f'<b style="height:{b.value * 100 / top:.2f}%"></b>' if b.value else "") + "</i>" for b in bars)
    if names:
        ends = "".join(f"<span>{b.label}</span>" for b in bars)
    else:
        ends = f"<span>{bars[0].label.split(' – ')[0]}</span><span>{bars[-1].label.split(' – ')[-1]}</span>"
    return ('<div class="plot">'
            f'<div class="axis"><span>{top:,}</span><span>{top // 2:,}</span><span>0</span></div>'
            f'<div class="bars">{slots}</div></div><div class="ends{" names" if names else ""}">{ends}</div>')


def _chart(title: str, note: str, bars: list[Bar], unit: str, kind: str, names: bool = False) -> str:
    """A titled bar chart with its table; `kind` is what one bar stands for."""
    return (f'<section><h2>{title}</h2><p class="note">{note}</p>{_plot(bars, unit, _top(max(b.value for b in bars)), names)}'
            f'{_table((kind, unit.capitalize()), [(b.label, b.text()) for b in bars])}</section>')


def _calendar(days: list[tuple[date, int]]) -> str:
    busy, months = sorted(n for _, n in days if n), {}
    if not busy:
        return ""
    full = busy[int(len(busy) * .9)]  # the darkest from here up, so one huge day doesn't pale the rest
    cells = []
    for day, n in days:
        months[f"{day:%b %Y}"] = months.get(f"{day:%b %Y}", 0) + n
        tip = f"{day:%a}, {_day(day)}"
        cells.append(f'<i class="l{min(4, math.ceil(n * 4 / full))}" data-tip="{tip}" data-value="{n:,} review{"" if n == 1 else "s"}"></i>')
    first = f' style="grid-row-start:{int(days[0][0].strftime("%w")) + 1}"'  # weeks run down from Sunday
    cells[0] = cells[0].replace("<i", "<i" + first, 1)
    active = sum(1 for _, n in days if n)
    scale = "".join(f'<i class="l{i}"></i>' for i in range(5))
    return (f'<section><h2>Calendar</h2><p class="note">Reviewed on {active} day{"" if active == 1 else "s"} in the past year.</p>'
            f'<div class="calendar" role="img" aria-label="Reviews each day of the past year; the table has them by month">{"".join(cells)}</div>'
            f'<div class="ends"><span>{days[0][0]:%b %Y}</span><span class="scale">Less {scale} More</span><span>{days[-1][0]:%b %Y}</span></div>'
            f'{_table(("Month", "Reviews"), [(m, f"{n:,}") for m, n in months.items()])}</section>')


def _buttons(groups: list[tuple[str, list[int]]], span: str) -> str:
    groups = [(name, counts) for name, counts in groups if any(counts)]
    if not groups:
        return ""
    top, names = _top(max(max(c) for _, c in groups)), ("Again", "Hard", "Good", "Easy")
    plots = "".join(f'<div><h3>{name} <small>{_correct(sum(c[1:]), sum(c))}</small></h3>'
                    f'{_plot([Bar(n, v) for n, v in zip(names, c)], "answers", top, True)}</div>' for name, c in groups)
    rows = [(f"{name}: {n}", f"{v:,}") for name, c in groups for n, v in zip(names, c)]
    return (f'<section><h2>Answer buttons</h2><p class="note">How often you pressed each over the past {span}, by kind of card.</p>'
            f'<div class="three">{plots}</div>{_table(("Button", "Answers"), rows)}</section>')


def _more(s: dict, span: str, per: int) -> str:
    """The graphs that only show once there is something in them."""
    out = [_buttons(s["buttons"], span)]
    if any(total for total, _ in s["hours"]):
        out.append(_chart("Hourly breakdown", f"When you reviewed over the past {span}, and how it went.",
                          [Bar(f"{h}:00", total, _correct(good, total)) for h, (total, good) in enumerate(s["hours"])], "reviews", "Hour"))
    if added := sum(b.value for b in s["added"]):
        out.append(_chart("Added", f"{added:,} added over the past {span}.", s["added"], "cards", "Week" if per > 1 else "Day"))
    for key, title, note in (
            ("intervals", "Intervals", "How long until review cards come back."),
            ("ease", "Ease", "The lower the ease, the more often a card comes back."),
            ("difficulty", "Difficulty", "How hard FSRS finds your cards."),
            ("stability", "Stability", "How long until you have a 90% chance of remembering a card."),
            ("retrievability", "Retrievability", "Your chance of remembering each card today.")):
        if s[key]:
            out.append(_chart(title, note, s[key], "cards", title, names=len(s[key]) <= 10))
    return "".join(out)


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
    each, kind = ("each day", "Day") if per == 1 else ("each week", "Week")
    return (STYLE + '<main class="stats"><h1>📊 Stats</h1>'
            f'<form class="filters"><select name="deck" aria-label="Deck"><option value="">All decks</option>{options}</select>'
            f'<span class="ranges" role="group" aria-label="Range">{ranges}</span><noscript><button class="btn">Show</button></noscript></form>'
            + '<div class="tiles">' + "".join(f'<div><span>{k}</span><strong>{v}</strong></div>' for k, v in tiles) + "</div>"
            + _chart("Reviews", f"Answers given {each} over the past {span}.", s["reviews"], "reviews", kind)
            + _calendar(s["calendar"])
            + _chart("Upcoming", f"Cards coming due {each} over the next {span}. Overdue cards count as today.", s["due"], "cards due", kind)
            + _cards(s["cards"]) + _more(s, span, per) + '<div id="tip" hidden></div></main>' + SCRIPT)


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
.stats .names { gap: 0; } .stats .names span { flex: 1; min-width: 0; text-align: center; white-space: nowrap; }
.stats .three { display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: 18px; }
.stats .three .plot { height: 120px; } .stats h3 { font-size: 15px; margin: 0 0 12px; } .stats h3 small { color: var(--sh-mute); font-weight: normal; }
.stats .calendar { display: grid; grid-template-rows: repeat(7, 1fr); grid-auto-flow: column; grid-auto-columns: 1fr; gap: 2px; }
.stats .calendar i { aspect-ratio: 1; border-radius: 2px; } .stats .calendar i:hover { outline: 2px solid var(--sh-ink); }
.stats .calendar + .ends { margin-left: 0; }
.stats .scale { display: flex; align-items: center; gap: 3px; } .stats .scale i { width: 10px; height: 10px; border-radius: 2px; }
.stats .l0 { background: var(--sh-tab); } .stats .l1 { background: color-mix(in srgb, var(--s1) 35%, var(--sh-card)); }
.stats .l2 { background: color-mix(in srgb, var(--s1) 57%, var(--sh-card)); } .stats .l3 { background: color-mix(in srgb, var(--s1) 78%, var(--sh-card)); }
.stats .l4 { background: var(--s1); }
@media (max-width: 480px) { .stats .calendar { gap: 1px; } .stats .calendar i, .stats .scale i { border-radius: 1px; }
  /* No room for ten names: every other one. */
  .stats .names:has(:nth-child(9)) :nth-child(even) { visibility: hidden; } .stats .names:has(:nth-child(9)) span { overflow: visible; } }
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
