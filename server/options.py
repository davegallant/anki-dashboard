"""Deck options, laid out like desktop Anki's screen and saved through the same call."""

from __future__ import annotations

import html
import math
import re
from collections.abc import Mapping
from datetime import datetime

from anki.collection import Collection
from anki.deck_config_pb2 import DeckConfig, DeckConfigsForUpdate, UpdateDeckConfigsRequest

Config = DeckConfig.Config
MAX = 9999  # Anki's own cap for these number boxes
STEP_UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400}
STEP_RE = re.compile(r"(\d+)([smhd]?)")
RETENTION = (70, 99)  # percent, as in Anki
# Review orders Anki only offers with FSRS on.
FSRS_ORDERS = (Config.REVIEW_CARD_ORDER_RETRIEVABILITY_ASCENDING, Config.REVIEW_CARD_ORDER_RETRIEVABILITY_DESCENDING)
MANUAL = "https://docs.ankiweb.net/deck-options.html"
SWITCHES = ("bury_new", "bury_reviews", "bury_interday_learning")
GLOBAL_SWITCHES = ("new_cards_ignore_review_limit", "apply_all_parent_limits", "fsrs")
# Number boxes: field, lowest value.
NUMBERS = {"graduating_interval_good": 0, "graduating_interval_easy": 0, "minimum_lapse_interval": 1, "leech_threshold": 1}


def steps_text(steps) -> str:
    """Learning steps, stored in minutes, the way Anki writes them: 1m 10m 1d."""
    out = []
    for step in steps:
        secs = round(step * 60)
        unit = next(u for u in "dhms" if secs % STEP_UNITS[u] == 0)
        out.append(f"{secs // STEP_UNITS[unit]}{unit}")
    return " ".join(out)


def parse_steps(text: str) -> list[float]:
    out = []
    for word in text.split():
        m = STEP_RE.fullmatch(word)
        secs = int(m[1]) * STEP_UNITS[m[2] or "m"] if m else 0
        if not 0 < secs <= MAX * 86400:
            raise ValueError("Write steps like 30s 10m 1h 1d.")
        out.append(secs / 60)
    return out


def params_text(params) -> str:
    return ", ".join(f"{p:.4f}" for p in params)


def parse_params(text: str) -> list[float]:
    """FSRS parameters as Anki writes them; none means Anki's defaults."""
    try:
        out = [float(word) for word in text.replace(",", " ").split()]
    except ValueError:
        out = [math.nan]
    if len(out) not in (0, 17, 19, 21) or not all(map(math.isfinite, out)):  # FSRS 4.5, 5 and 6
        raise ValueError("The FSRS parameters should be 21 numbers.")
    return out


def _params(c: Config) -> list[float]:
    """The preset's parameters: the newest version it has, as Anki picks them."""
    return list(c.fsrs_params_6 or c.fsrs_params_5 or c.fsrs_params_4)


def optimize(col: Collection, did: int, preset: int | None, shown: str) -> dict:
    """FSRS parameters fitted to the reviews of the preset's cards, the way desktop
    Anki does it. Only offers them: saving is up to the page."""
    _, conf = load(col, did, preset)
    c, current = conf.config, parse_params(shown)
    if shown == params_text(_params(c)):
        current = _params(c)  # not the rounded ones
    search = f'preset:"{conf.name}"'
    if '"' in conf.name:  # which Anki's search can't take, not even escaped
        search = "did:" + ",".join(str(d) for d in col.decks.decks_using_config(_preset(col, conf.id)) or [0])
    since = 0
    if c.ignore_revlogs_before_date:
        since = int(datetime.fromisoformat(c.ignore_revlogs_before_date).timestamp() * 1000)
    same_day, minutes = 0, 0.0
    for step in c.relearn_steps:
        minutes += step
        if minutes >= 1440:
            break
        same_day += 1
    result = col._backend.compute_fsrs_params(
        search=c.param_search or f"{search} -is:suspended", current_params=current,
        ignore_revlogs_before_ms=since, num_of_relearning_steps=same_day, health_check=False)
    if not result.fsrs_items:
        raise ValueError("This preset's cards have no reviews to learn from yet.")
    if current and params_text(result.params) == params_text(current):
        return {"params": params_text(current), "message": "These parameters are already the best fit."}
    return {"params": params_text(result.params),
            "message": f"Fitted to {result.fsrs_items:,} reviews. Save to use these parameters."}


def _preset_name(col: Collection, text: str, own: int | None = None) -> str:
    name = " ".join(text.split())
    if not name:
        raise ValueError("Type a name for the preset.")
    if any(c["name"].casefold() == name.casefold() and c["id"] != own for c in col.decks.all_config()):
        raise ValueError("There is already a preset with that name.")
    return name


def _preset(col: Collection, preset: int) -> dict:
    conf = next((c for c in col.decks.all_config() if c["id"] == preset), None)
    if conf is None:
        raise ValueError("That preset is gone.")
    return conf


def make_preset(col: Collection, text: str, copy: int | None = None) -> int:
    """A preset with Anki's defaults, or a copy of another. No deck uses it yet.
    (Deleting one stays in desktop Anki: it makes Anki require a full sync.)"""
    source = _preset(col, copy) if copy else None
    return col.decks.add_config_returning_id(_preset_name(col, text), source)


def rename_preset(col: Collection, preset: int, text: str) -> None:
    conf = _preset(col, preset)
    conf["name"] = _preset_name(col, text, preset)
    col.decks.update_config(conf)


def _number(text: str, low: int, high: int = MAX) -> int:
    text = text.strip()
    if not (text.isascii() and text.isdecimal() and low <= int(text) <= high):
        raise ValueError(f"Enter a whole number from {low} to {high}.")
    return int(text)


def _percent(value: float) -> str:
    return f"{round(value * 100, 2):g}"


def _retention(text: str) -> float:
    low, high = RETENTION
    try:
        value = float(text)
    except ValueError:
        value = 0
    if not low <= value <= high:  # also refuses nan
        raise ValueError(f"Desired retention goes from {low} to {high}%.")
    return value / 100


def choices(col: Collection, fsrs: bool) -> dict[str, list[tuple[int, str]]]:
    """Each menu's stored values and Anki's names for them, in Anki's order."""
    tr = col.tr
    mix = [(Config.REVIEW_MIX_MIX_WITH_REVIEWS, tr.deck_config_review_mix_mix_with_reviews()),
           (Config.REVIEW_MIX_AFTER_REVIEWS, tr.deck_config_review_mix_show_after_reviews()),
           (Config.REVIEW_MIX_BEFORE_REVIEWS, tr.deck_config_review_mix_show_before_reviews())]
    # With FSRS the ease orders sort by difficulty instead: the lowest ease is the hardest card.
    ease = ([(Config.REVIEW_CARD_ORDER_EASE_DESCENDING, tr.deck_config_sort_order_ascending_difficulty()),
             (Config.REVIEW_CARD_ORDER_EASE_ASCENDING, tr.deck_config_sort_order_descending_difficulty()),
             (Config.REVIEW_CARD_ORDER_RETRIEVABILITY_ASCENDING, tr.deck_config_sort_order_retrievability_ascending()),
             (Config.REVIEW_CARD_ORDER_RETRIEVABILITY_DESCENDING, tr.deck_config_sort_order_retrievability_descending())]
            if fsrs else
            [(Config.REVIEW_CARD_ORDER_EASE_ASCENDING, tr.deck_config_sort_order_ascending_ease()),
             (Config.REVIEW_CARD_ORDER_EASE_DESCENDING, tr.deck_config_sort_order_descending_ease())])
    return {
        "new_card_insert_order": [
            (Config.NEW_CARD_INSERT_ORDER_DUE, tr.deck_config_new_insertion_order_sequential()),
            (Config.NEW_CARD_INSERT_ORDER_RANDOM, tr.deck_config_new_insertion_order_random())],
        "leech_action": [(Config.LEECH_ACTION_SUSPEND, tr.actions_suspend_card()),
                         (Config.LEECH_ACTION_TAG_ONLY, tr.scheduling_tag_only())],
        "new_card_gather_priority": [
            (Config.NEW_CARD_GATHER_PRIORITY_DECK, tr.deck_config_new_gather_priority_deck()),
            (Config.NEW_CARD_GATHER_PRIORITY_DECK_THEN_RANDOM_NOTES, tr.deck_config_new_gather_priority_deck_then_random_notes()),
            (Config.NEW_CARD_GATHER_PRIORITY_LOWEST_POSITION, tr.deck_config_new_gather_priority_position_lowest_first()),
            (Config.NEW_CARD_GATHER_PRIORITY_HIGHEST_POSITION, tr.deck_config_new_gather_priority_position_highest_first()),
            (Config.NEW_CARD_GATHER_PRIORITY_RANDOM_NOTES, tr.deck_config_new_gather_priority_random_notes()),
            (Config.NEW_CARD_GATHER_PRIORITY_RANDOM_CARDS, tr.deck_config_new_gather_priority_random_cards())],
        "new_card_sort_order": [
            (Config.NEW_CARD_SORT_ORDER_TEMPLATE, tr.deck_config_sort_order_template_then_gather()),
            (Config.NEW_CARD_SORT_ORDER_NO_SORT, tr.deck_config_sort_order_gather()),
            (Config.NEW_CARD_SORT_ORDER_TEMPLATE_THEN_RANDOM, tr.deck_config_sort_order_card_template_then_random()),
            (Config.NEW_CARD_SORT_ORDER_RANDOM_NOTE_THEN_TEMPLATE, tr.deck_config_sort_order_random_note_then_template()),
            (Config.NEW_CARD_SORT_ORDER_RANDOM_CARD, tr.deck_config_sort_order_random())],
        "new_mix": mix,
        "interday_learning_mix": mix,
        "review_order": [
            (Config.REVIEW_CARD_ORDER_DAY, tr.deck_config_sort_order_due_date_then_random()),
            (Config.REVIEW_CARD_ORDER_DAY_THEN_DECK, tr.deck_config_sort_order_due_date_then_deck()),
            (Config.REVIEW_CARD_ORDER_DECK_THEN_DAY, tr.deck_config_sort_order_deck_then_due_date()),
            (Config.REVIEW_CARD_ORDER_INTERVALS_ASCENDING, tr.deck_config_sort_order_ascending_intervals()),
            (Config.REVIEW_CARD_ORDER_INTERVALS_DESCENDING, tr.deck_config_sort_order_descending_intervals()),
            *ease,
            (Config.REVIEW_CARD_ORDER_RELATIVE_OVERDUENESS, tr.decks_relative_overdueness()),
            (Config.REVIEW_CARD_ORDER_RANDOM, tr.deck_config_sort_order_random()),
            (Config.REVIEW_CARD_ORDER_ADDED, tr.decks_order_added()),
            (Config.REVIEW_CARD_ORDER_REVERSE_ADDED, tr.decks_latest_added_first())],
    }


def load(col: Collection, did: int, preset: int | None = None) -> tuple[DeckConfigsForUpdate, DeckConfig]:
    """Anki's data for the deck, and the preset asked for (by default the deck's own)."""
    deck = col.decks.get(did, default=False)
    if not deck:
        raise ValueError("That deck is gone.")
    if deck["dyn"]:
        raise ValueError("Filtered decks don't have these options.")
    data = col.decks.get_deck_configs_for_update(did)
    wanted = preset or data.current_deck.config_id
    conf = next((c.config for c in data.all_config if c.config.id == wanted), None)
    if conf is None:
        raise ValueError("That preset is gone.")
    return data, conf


def save(col: Collection, did: int, form: Mapping[str, str]) -> None:
    """Save the page's form and put the deck on the preset it shows. A value that
    wasn't edited stays exactly as stored, and a field that's missing (hidden on
    the page) is left alone; only switches are off when missing."""
    preset = form.get("preset", "")
    data, conf = load(col, did, int(preset) if preset.isdecimal() else None)
    c, limits = conf.config, data.current_deck.limits

    def edited(name: str, shown: str) -> str | None:
        value = form.get(name)
        return None if value is None or value.strip() == shown else value

    for field, prefix in (("new_per_day", "new"), ("reviews_per_day", "review")):
        tab = form.get(f"{prefix}_tab")
        if tab not in ("preset", "deck", "today"):
            raise ValueError("Pick Preset, This deck or Today only.")
        # Like Anki: a limit further right wins, so the ones right of the open tab go.
        today = f"{prefix}_today"
        if tab == "today":
            setattr(limits, today, _number(form.get(today, ""), 0))
        else:
            limits.ClearField(today)
            if tab == "deck":
                setattr(limits, prefix, _number(form.get(f"{prefix}_deck", ""), 0))
            else:
                limits.ClearField(prefix)
                if (value := edited(f"{prefix}_preset", str(getattr(c, field)))) is not None:
                    setattr(c, field, _number(value, 0))

    for field in ("learn_steps", "relearn_steps"):
        if (value := edited(field, steps_text(getattr(c, field)))) is not None:
            steps = parse_steps(value)
            del getattr(c, field)[:]
            getattr(c, field).extend(steps)
    for field, low in NUMBERS.items():
        if (value := edited(field, str(getattr(c, field)))) is not None:
            setattr(c, field, _number(value, low))
    for field in SWITCHES:
        setattr(c, field, field in form)
    flags = {field: field in form for field in GLOBAL_SWITCHES}

    for field, options in choices(col, flags["fsrs"]).items():
        if (value := edited(field, str(getattr(c, field)))) is not None:
            if value not in (str(v) for v, _ in options):
                raise ValueError("Pick an option from the list.")
            setattr(c, field, int(value))
    if not flags["fsrs"] and c.review_order in FSRS_ORDERS:
        c.review_order = Config.REVIEW_CARD_ORDER_DAY

    if flags["fsrs"]:
        if (value := edited("fsrs_params", params_text(_params(c)))) is not None:
            for field in ("fsrs_params_4", "fsrs_params_5", "fsrs_params_6"):
                c.ClearField(field)
            c.fsrs_params_6.extend(parse_params(value))
        if form.get("retention_tab") == "deck":
            shown = _percent(limits.desired_retention) if limits.HasField("desired_retention") else ""
            if (value := edited("retention_deck", shown)) is not None:
                limits.desired_retention = _retention(value)
        elif form.get("retention_tab") == "preset":
            limits.ClearField("desired_retention")
            if (value := edited("retention_preset", _percent(c.desired_retention))) is not None:
                c.desired_retention = _retention(value)

    col.decks.update_deck_configs(UpdateDeckConfigsRequest(
        target_deck_id=did, configs=[conf], limits=limits, card_state_customizer=data.card_state_customizer,
        fsrs_health_check=data.fsrs_health_check, **flags))


def options_page(col: Collection, did: int, preset: int | None = None, msg: str = "", error: str = "") -> str:
    data, conf = load(col, did, preset)
    c, limits, tr, e = conf.config, data.current_deck.limits, col.tr, html.escape
    menus, fsrs_orders = choices(col, data.fsrs), choices(col, True)["review_order"]

    def row(label: str, control: str, cls: str = "", tag: str = "label") -> str:
        return f'<{tag} class="opt {cls}"><span>{e(label)}</span>{control}</{tag}>'

    def number(field: str, label: str, cls: str = "") -> str:
        value = getattr(c, field)
        return row(label, f'<input type="number" name="{field}" value="{value}" min="{NUMBERS[field]}" '
                          f'max="{max(MAX, value)}" required>', cls)

    def steps(field: str, label: str) -> str:
        return row(label, f'<input name="{field}" value="{steps_text(getattr(c, field))}" autocapitalize="off" autocomplete="off" '
                          'pattern="\\s*(\\d+[smhd]?(\\s+\\d+[smhd]?)*)?\\s*" title="Steps like 30s 10m 1h 1d">')

    def menu(field: str, label: str, options: list[tuple[int, str]] | None = None, cls: str = "") -> str:
        items = "".join(f'<option value="{v}"{" selected" if v == getattr(c, field) else ""}>{e(name)}</option>'
                        for v, name in options or menus[field])
        return row(label, f'<select name="{field}" autocomplete="off">{items}</select>', cls)

    def switch(field: str, label: str, on: bool, whole: bool = False) -> str:
        globe = f' <i title="{e(tr.deck_config_affects_entire_collection())}">🌐</i>' if whole else ""
        return (f'<label class="opt"><span>{e(label)}{globe}</span><input type="checkbox" class="switch" name="{field}" '
                f'autocomplete="off"{" checked" if on else ""}></label>')

    def tabs(prefix: str, label: str, values: list[tuple[str, str, str]], active: str, attrs: str, cls: str = "") -> str:
        """One number with a tab for each place it can be set."""
        radios = "".join(f'<label><input type="radio" name="{prefix}_tab" value="{key}" autocomplete="off"'
                         f'{" checked" if key == active else ""}><span>{e(name)}</span></label>' for key, name, _ in values)
        boxes = "".join(f'<input type="number" name="{prefix}_{key}" value="{value}" aria-label="{e(label)}: {e(name)}" '
                        f'data-tab="{key}" required {attrs}>' for key, name, value in values)
        return row(label, f'<span class="tabbed"><span class="tabs">{radios}</span>{boxes}</span>', cls, "div")

    shared, only, today = tr.deck_config_shared_preset(), tr.deck_config_deck_only(), tr.deck_config_today_only()

    def limit(prefix: str, label: str, preset_value: int) -> str:
        deck_value = getattr(limits, prefix) if limits.HasField(prefix) else None
        now = getattr(limits, f"{prefix}_today") if getattr(limits, f"{prefix}_today_active") else None
        usual = preset_value if deck_value is None else deck_value
        values = [("preset", shared, str(preset_value)), ("deck", only, str(usual)),
                  ("today", today, str(usual if now is None else now))]
        active = "today" if now is not None else "deck" if deck_value is not None else "preset"
        return tabs(prefix, label, values, active, f'min="0" max="{max(MAX, *(int(v) for _, _, v in values))}"')

    own = limits.HasField("desired_retention")
    retention = tabs("retention", f"{tr.deck_config_desired_retention()} (%)",
                     [("preset", shared, _percent(c.desired_retention)),
                      ("deck", only, _percent(limits.desired_retention if own else c.desired_retention))],
                     "deck" if own else "preset", f'min="{RETENTION[0]}" max="{RETENTION[1]}" step="any"', "fsrs")

    def section(title: str, anchor: str, *rows: str) -> str:
        return (f'<section><h2>{e(title)}<a href="{MANUAL}#{anchor}" target="_blank" rel="noopener" '
                f'title="Anki manual" aria-label="{e(title)} in the Anki manual">?</a></h2>{"".join(rows)}</section>')

    presets = "".join(f'<option value="{p.config.id}"{" selected" if p.config.id == conf.id else ""}>{e(p.config.name)} '
                      f'({e(_plain(tr.deck_config_used_by_decks(decks=p.use_count)))})</option>' for p in data.all_config)
    switching = conf.id != data.current_deck.config_id
    notice = ((f'<p class="err">{e(error)}</p>' if error else "") + (f'<p class="msg">{e(msg)}</p>' if msg else "")
              + ('<p class="note">Save to move this deck to this preset.</p>' if switching else ""))
    # The same menu for both schedulers; the page shows the one that applies.
    sm2_orders = choices(col, False)["review_order"]
    review = tr.deck_config_review_sort_order()
    return "".join((
        '<link rel="stylesheet" href="/static/options.css"><main class="options">',
        f'<h1>{e(data.current_deck.name.replace("::", " › "))}</h1>{notice}',
        f'<form method="post" action="/settings/deck/{did}" data-switching="{int(switching)}">',
        f'<div class="bar"><select id="preset" name="preset" aria-label="{e(shared)}" autocomplete="off">{presets}</select>',
        f'<button class="btn" disabled>{e(tr.deck_config_save_button())}</button></div>',
        '<p class="note">A preset is shared by every deck that uses it. “This deck” and “Today only” limits aren\'t.</p>',
        section(tr.deck_config_daily_limits(), "daily-limits",
                limit("new", tr.scheduling_new_cardsday(), c.new_per_day),
                limit("review", tr.scheduling_maximum_reviewsday(), c.reviews_per_day),
                switch("new_cards_ignore_review_limit", tr.deck_config_new_cards_ignore_review_limit(),
                       data.new_cards_ignore_review_limit, True),
                switch("apply_all_parent_limits", tr.deck_config_apply_all_parent_limits(), data.apply_all_parent_limits, True)),
        section(tr.scheduling_new_cards(), "new-cards",
                steps("learn_steps", tr.deck_config_learning_steps()),
                number("graduating_interval_good", tr.scheduling_graduating_interval(), "sm2"),
                number("graduating_interval_easy", tr.scheduling_easy_interval(), "sm2"),
                menu("new_card_insert_order", tr.deck_config_new_insertion_order())),
        section(tr.scheduling_lapses(), "lapses",
                steps("relearn_steps", tr.deck_config_relearning_steps()),
                number("minimum_lapse_interval", tr.scheduling_minimum_interval(), "sm2"),
                number("leech_threshold", tr.scheduling_leech_threshold()),
                menu("leech_action", tr.scheduling_leech_action())),
        section(tr.deck_config_ordering_title(), "display-order",
                menu("new_card_gather_priority", tr.deck_config_new_gather_priority()),
                menu("new_card_sort_order", tr.deck_config_new_card_sort_order()),
                menu("new_mix", tr.deck_config_new_review_priority()),
                menu("interday_learning_mix", tr.deck_config_interday_step_priority()),
                menu("review_order", review, sm2_orders, "sm2"), menu("review_order", review, fsrs_orders, "fsrs")),
        section("FSRS", "fsrs", switch("fsrs", "FSRS", data.fsrs, True), retention,
                f'<div class="fsrs"><label>FSRS parameters<textarea name="fsrs_params" rows="4" autocomplete="off" spellcheck="false" '
                f'placeholder="Anki\'s defaults">{params_text(_params(c))}</textarea></label>'
                f'<button type="button" class="btn" id="optimize">{e(_plain(tr.deck_config_optimize_button()))}</button>'
                '<p class="note" id="optimized" role="status">Optimize fits them to your reviews of the cards that use this preset. '
                'Once a month is plenty.</p></div>'),
        section(tr.deck_config_bury_title(), "burying",
                switch("bury_new", tr.deck_config_bury_new_siblings(), c.bury_new),
                switch("bury_reviews", tr.deck_config_bury_review_siblings(), c.bury_reviews),
                switch("bury_interday_learning", tr.deck_config_bury_interday_learning_siblings(), c.bury_interday_learning)),
        '</form>',
        f'<form method="post" action="/settings/deck/{did}/preset" class="presets"><h2>Presets</h2>'
        f'<input type="hidden" name="preset" value="{conf.id}"><input name="name" value="{e(conf.name, quote=True)}" aria-label="Preset name" '
        'maxlength="100" autocomplete="off" required><div><button class="btn" name="action" value="rename">Rename</button>'
        '<button class="btn" name="action" value="copy">Copy</button><button class="btn" name="action" value="new">New</button></div>'
        '<p class="note">Rename changes the preset shown above. Copy starts a new one from it, and New one from Anki\'s defaults, under the '
        'name you type. Deleting presets stays in desktop Anki, because it makes every device do a full sync.</p></form>'
        '</main><script src="/static/options.js"></script>'))


def _plain(text: str) -> str:
    """Anki's text without the invisible marks it puts around numbers."""
    return text.translate({0x2068: None, 0x2069: None})
