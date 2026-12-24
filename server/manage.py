"""Deck management for the Settings page: daily limits, hiding, deleting."""

from __future__ import annotations

import json

from anki.collection import Collection

HIDDEN = "ankiDashboardHiddenDecks"
OLD_HIDDEN = "kkHiddenDecks"  # its name before the rename; read until the next change saves the new one


def hidden_ids(col: Collection) -> set[int]:
    return set(col.get_config(HIDDEN, None) or col.get_config(OLD_HIDDEN, []) or [])


def set_hidden(col: Collection, did: int, hide: bool) -> None:
    ids = hidden_ids(col)
    ids = ids | {did} if hide else ids - {did}
    col.set_config(HIDDEN, sorted(ids))


def new_limit(col: Collection, did: int) -> int:
    """New cards allowed today, the way Anki's deck options decide: the deck's
    "Today only" limit, then its "This deck" limit, then the options preset."""
    deck = col.decks.get(did)
    today = deck.get("newLimitToday")
    if today and today.get("today") == col.sched.today:
        return today["limit"]
    if deck.get("newLimit") is not None:
        return deck["newLimit"]
    return col.decks.config_dict_for_deck_id(did)["new"]["perDay"]


def _deck(col: Collection, did: int) -> dict:
    deck = col.decks.get(did, default=False)
    if not deck:
        raise ValueError("That deck is gone.")
    return deck


def set_limit(col: Collection, did: int, value: str) -> None:
    """Anki's "This deck" new card limit; empty goes back to the preset.
    Clears a "Today only" limit so the new number counts from now."""
    deck = _deck(col, did)
    value = value.strip()
    if value and not (value.isdigit() and int(value) <= 9999):
        raise ValueError("Enter a number from 0 to 9999.")
    deck["newLimit"] = int(value) if value else None
    deck["newLimitToday"] = None
    col.decks.save(deck)


def more_today(col: Collection, did: int, extra: int = 10) -> int:
    """Raise today's new card limit by extra (Anki's "Today only" limit)."""
    deck = _deck(col, did)
    limit = new_limit(col, did) + extra
    deck["newLimitToday"] = {"limit": limit, "today": col.sched.today}
    col.decks.save(deck)
    return limit


def order_choices(col: Collection) -> tuple[list[str], list[str]]:
    """Anki's names for the new card gather and sort orders; the index is the stored value."""
    tr = col.tr
    return ([tr.deck_config_new_gather_priority_deck(),
             tr.deck_config_new_gather_priority_position_lowest_first(),
             tr.deck_config_new_gather_priority_position_highest_first(),
             tr.deck_config_new_gather_priority_random_notes(),
             tr.deck_config_new_gather_priority_random_cards(),
             tr.deck_config_new_gather_priority_deck_then_random_notes()],
            [tr.deck_config_sort_order_template_then_gather(),
             tr.deck_config_sort_order_gather(),
             tr.deck_config_sort_order_card_template_then_random(),
             tr.deck_config_sort_order_random_note_then_template(),
             tr.deck_config_sort_order_random()])


def order_presets(col: Collection) -> list[dict]:
    """Each options preset in use, with its new card order and its decks. A
    subdeck is left out when a deck above it is listed for the same preset."""
    from .decks import other_decks
    out: dict[int, dict] = {}
    for d in other_decks(col, include_hidden=True):
        deck = col.decks.get(d["id"])
        if deck["dyn"]:  # filtered decks have no preset
            continue
        conf = col.decks.config_dict_for_deck_id(d["id"])
        preset = out.setdefault(conf["id"], {
            "id": conf["id"], "name": conf["name"], "decks": [],
            "gather": conf.get("newGatherPriority", 0), "sort": conf.get("newSortOrder", 0)})
        if not any(deck["name"].startswith(f"{above}::") for above in preset["decks"]):
            preset["decks"].append(deck["name"])
    return list(out.values())


def set_new_order(col: Collection, preset: int, gather: str, sort: str) -> None:
    """Save the preset's new card gather and sort order, as in Anki's deck options."""
    gathers, sorts = order_choices(col)
    if gather not in map(str, range(len(gathers))) or sort not in map(str, range(len(sorts))):
        raise ValueError("Pick an order from the list.")
    conf = next((c for c in col.decks.all_config() if c["id"] == preset), None)
    if conf is None:
        raise ValueError("Those deck options are gone.")
    conf["newGatherPriority"], conf["newSortOrder"] = int(gather), int(sort)
    col.decks.update_config(conf)


def delete_deck(col: Collection, did: int) -> None:
    col.decks.remove([did])


# Not passed through str.format, so braces are single.
IMPORT_SECTION = """<h2>Add a deck</h2>
<style>
#impf { display: flex; flex-direction: column; gap: 8px; width: 100%; }
#impf input { width: auto; }
#impmsg:empty { display: none; }
</style>
<div class="row"><form id="impf">
<input name="url" type="url" placeholder="Link to an .apkg file" autocapitalize="off" autocomplete="off">
<input name="file" type="file" accept=".apkg">
<button class="add">Add</button>
</form></div>
<p id="impmsg"></p>
<p class="note">Paste a direct link to an Anki deck (.apkg), such as a GitHub release download, or pick a file.
It shows on the deck list.</p>
<script>
(() => {
  const f = document.getElementById("impf"), msg = document.getElementById("impmsg"), btn = f.querySelector("button");
  const LABEL = {starting: "Starting…", downloading: "Downloading…", importing: "Importing…", syncing: "Syncing…"};
  const show = (text, cls) => { msg.textContent = text; msg.className = cls || "note"; };
  const amount = (done, total) => total ? ` ${Math.floor(done * 100 / total)}%` : (done ? ` ${Math.round(done / 1048576)} MB` : "");
  let watching = false;
  async function poll() {
    let s;
    try { s = await (await fetch("/settings/import")).json(); } catch (e) { setTimeout(poll, 4000); return; }
    if (!s.stage) { btn.disabled = false; return; }
    if (!s.finished) {
      watching = true; btn.disabled = true;
      show(LABEL[s.stage] + (s.stage === "downloading" ? amount(s.done, s.total) : ""));
      setTimeout(poll, 2000);
      return;
    }
    btn.disabled = false;
    if (!watching) return;  // an old result from before this page was opened
    if (s.stage === "done") location.href = "/settings?msg=" + encodeURIComponent(s.message);
    else show(s.message, "err");
  }
  f.addEventListener("submit", (e) => {
    e.preventDefault();
    const file = f.elements.file.files[0], url = f.elements.url.value.trim();
    if (!file && !url) { show("Paste a link or pick a file.", "err"); return; }
    btn.disabled = true;
    show(file ? "Uploading…" : "Starting…");
    const x = new XMLHttpRequest();
    x.open("POST", "/settings/import");
    if (file) {
      x.setRequestHeader("Content-Type", "application/octet-stream");
      x.upload.onprogress = (ev) => show("Uploading…" + amount(ev.loaded, ev.lengthComputable ? ev.total : 0));
    }
    x.onload = () => {
      let r = {};
      try { r = JSON.parse(x.responseText); } catch (e) {}
      if (x.status === 202) { watching = true; poll(); }
      else { btn.disabled = false; show(r.error || "Something went wrong.", "err"); }
    };
    x.onerror = () => { btn.disabled = false; show("Couldn't reach the server.", "err"); };
    x.send(file || new URLSearchParams({url}));
  });
  poll();
})();
</script>
"""

# The Settings page body; the app wraps it in the shared shell and top bar.
PAGE = """<style>
.settings {{ max-width: 680px; margin: 0 auto; padding: 4px 16px 40px; font-size: 17px; }}
.settings h1 {{ font-size: 22px; margin: 8px 0 4px; }}
.settings h2 {{ font-size: 15px; color: var(--sh-mute); margin: 24px 0 8px; font-weight: normal; }}
.settings .row {{ display: flex; align-items: center; gap: 10px; background: var(--sh-card); border: 2px solid var(--sh-line);
  border-radius: 14px; padding: 10px 14px; margin: 6px 0; flex-wrap: wrap; }}
.settings .row .name {{ flex: 1; }} .settings .row.hidden .name {{ color: var(--sh-mute); }}
.settings .row small {{ color: var(--sh-mute); }}
.settings form {{ margin: 0; display: inline; }}
.settings button {{ font: inherit; font-size: 15px; border: 0; border-radius: 14px; padding: 8px 14px; cursor: pointer;
  background: var(--sh-tab); color: var(--sh-ink); }}
.settings button:disabled {{ opacity: .5; cursor: default; }}
.settings button.add {{ background: var(--sh-accent); color: #fff; }} .settings button.danger {{ background: var(--sh-bad); color: #fff; }}
.settings input[type=file]::file-selector-button {{ font: inherit; font-size: 15px; border: 0; border-radius: 10px; padding: 4px 12px;
  margin-right: 10px; cursor: pointer; background: var(--sh-tab); color: var(--sh-ink); }}
.settings .lim {{ display: inline-flex; gap: 6px; align-items: center; color: var(--sh-mute); font-size: 15px; }}
.settings input {{ font: inherit; font-size: 15px; padding: 7px 10px; border: 2px solid var(--sh-line); border-radius: 14px;
  width: 9em; background: var(--sh-bg); color: var(--sh-ink); }}
.settings .lim input {{ width: 4.5em; }}
.settings .order {{ display: flex; flex-wrap: wrap; gap: 10px; align-items: end; width: 100%; }}
.settings .order label {{ flex: 1 1 200px; min-width: 0; color: var(--sh-mute); font-size: 15px; }}
.settings select {{ display: block; width: 100%; margin-top: 4px; font: inherit; font-size: 15px; padding: 7px 10px;
  border: 2px solid var(--sh-line); border-radius: 14px; background: var(--sh-bg); color: var(--sh-ink); }}
.settings .msg {{ background: #e3f6ec; color: #1d5e3f; padding: 10px 14px; border-radius: 14px; }}
.settings .err {{ background: #fde3e6; color: #8a1f2d; padding: 10px 14px; border-radius: 14px; }}
:root.dark .settings .msg {{ background: #1f4434; color: #b8f0d4; }} :root.dark .settings .err {{ background: #4a2328; color: #ffc9cf; }}
.settings .note {{ color: var(--sh-mute); font-size: 14px; }}
</style>
<main class="settings"><h1>⚙️ Settings</h1>{notice}{importer}
<h2>Decks</h2>{others}
<p class="note">Hiding only changes this web app. Deleting a deck erases its cards and
progress on every device.</p>{orders}
</main>"""


def _erase_form(action: str, field: str, value, what: str) -> str:
    import html as h
    return (f'<form method="post" action="/settings" onsubmit="return confirm({h.escape(json.dumps(f"Erase {what} and its progress?"), quote=True)})">'
            f'<input type="hidden" name="action" value="{action}"><input type="hidden" name="{field}" value="{h.escape(str(value), quote=True)}">'
            f'<button class="danger">Delete</button></form>')


def _button(action: str, field: str, value, label: str, cls: str = "") -> str:
    return (f'<form method="post" action="/settings"><input type="hidden" name="action" value="{action}">'
            f'<input type="hidden" name="{field}" value="{value}"><button class="{cls}">{label}</button></form>')


def _limit_controls(col: Collection, did: int, label: str) -> str:
    current = new_limit(col, did)
    return (f'<form method="post" action="/settings" class="lim"><input type="hidden" name="action" value="limit">'
            f'<input type="hidden" name="did" value="{did}"><label>{label} '
            # Save waits for a change, then turns primary like Add.
            f'<input name="limit" inputmode="numeric" pattern="[0-9]*" value="{current}" '
            "oninput=\"const b = this.form.querySelector('button'), c = this.value !== this.defaultValue; "
            "b.disabled = !c; b.classList.toggle('add', c)\"></label>"
            f'<button disabled>Save</button></form>')


def _order_section(col: Collection) -> str:
    import html as h
    presets = order_presets(col)
    if not presets:
        return ""
    gathers, sorts = order_choices(col)

    def select(name: str, label: str, names: list[str], current: int) -> str:
        options = "".join(f'<option value="{i}"{" selected" if i == current else ""}>{h.escape(n)}</option>'
                          for i, n in enumerate(names))
        return f'<label>{label}<select name="{name}" autocomplete="off">{options}</select></label>'
    rows = "".join(
        f'<div class="row"><span class="name">{h.escape(", ".join(p["decks"]))}<br>'
        f'<small>Options preset: {h.escape(p["name"])}</small></span>'
        '<form method="post" action="/settings" class="order" '
        "onchange=\"const b = this.querySelector('button'), "
        "c = [...this.querySelectorAll('option')].some((o) => o.selected !== o.defaultSelected); "
        "b.disabled = !c; b.classList.toggle('add', c)\">"
        f'<input type="hidden" name="action" value="order"><input type="hidden" name="preset" value="{p["id"]}">'
        f'{select("gather", "Gather order", gathers, p["gather"])}{select("sort", "Sort order", sorts, p["sort"])}'
        '<button disabled>Save</button></form></div>' for p in presets)
    return (f'<h2>New card order</h2>{rows}<p class="note">Gather order picks which new cards you get; sort order '
            'is how they are then shown. For a deck numbered across its subdecks, such as WaniKani by level, use '
            f'“{h.escape(gathers[1])}” and “{h.escape(sorts[1])}”, and study from the parent deck. '
            'Decks that share an options preset change together, on every device.</p>')


def manage_page(col: Collection, msg: str = "", error: str = "") -> str:
    import html as h
    from .decks import other_decks
    others = []
    for d in other_decks(col, include_hidden=True):
        toggle = _button("show" if d["hidden"] else "hide", "did", d["id"], "Show" if d["hidden"] else "Hide")
        others.append(f'<div class="row{" hidden" if d["hidden"] else ""}" style="margin-left:{d["depth"] * 20}px">'
                      f'<span class="name">{h.escape(d["name"])}</span>{_limit_controls(col, d["id"], "New / day")}{toggle}'
                      f'{_erase_form("delete", "did", d["id"], d["name"])}</div>')
    notice = (f'<p class="err">{h.escape(error)}</p>' if error else "") + (f'<p class="msg">{h.escape(msg)}</p>' if msg else "")
    return PAGE.format(notice=notice, importer=IMPORT_SECTION, orders=_order_section(col),
                       others="".join(others) or '<p class="note">No decks yet.</p>')
