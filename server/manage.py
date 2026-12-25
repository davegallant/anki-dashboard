"""Deck management for the Settings page: hiding, deleting, and today's extra new cards."""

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


def more_today(col: Collection, did: int, extra: int = 10) -> int:
    """Raise today's new card limit by extra (Anki's "Today only" limit)."""
    deck = _deck(col, did)
    limit = new_limit(col, did) + extra
    deck["newLimitToday"] = {"limit": limit, "today": col.sched.today}
    col.decks.save(deck)
    return limit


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
.settings .row .name {{ flex: 1; }} @media (max-width: 480px) {{ .settings .row .name {{ flex-basis: 100%; }} }} .settings .row.hidden .name {{ color: var(--sh-mute); }}
.settings .row small {{ color: var(--sh-mute); }}
.settings form {{ margin: 0; display: inline; }}
.settings button {{ font: inherit; font-size: 15px; border: 0; border-radius: 14px; padding: 8px 14px; cursor: pointer;
  background: var(--sh-tab); color: var(--sh-ink); }}
.settings .row .tab {{ font-size: 15px; padding: 8px 14px; color: var(--sh-ink); }}
.settings button:disabled {{ opacity: .5; cursor: default; }}
.settings button.add {{ background: var(--sh-accent); color: #fff; }} .settings button.danger {{ background: var(--sh-bad); color: #fff; }}
.settings input[type=file]::file-selector-button {{ font: inherit; font-size: 15px; border: 0; border-radius: 10px; padding: 4px 12px;
  margin-right: 10px; cursor: pointer; background: var(--sh-tab); color: var(--sh-ink); }}
.settings input {{ font: inherit; font-size: 15px; padding: 7px 10px; border: 2px solid var(--sh-line); border-radius: 14px;
  width: 9em; background: var(--sh-bg); color: var(--sh-ink); }}
.settings .msg {{ background: #e3f6ec; color: #1d5e3f; padding: 10px 14px; border-radius: 14px; }}
.settings .err {{ background: #fde3e6; color: #8a1f2d; padding: 10px 14px; border-radius: 14px; }}
:root.dark .settings .msg {{ background: #1f4434; color: #b8f0d4; }} :root.dark .settings .err {{ background: #4a2328; color: #ffc9cf; }}
.settings form.line {{ display: flex; flex-wrap: wrap; align-items: center; gap: 8px; width: 100%; }}
.settings form.line input:not([type=checkbox]) {{ flex: 1 1 160px; min-width: 0; width: auto; }} .settings form.line label {{ flex: 1 1 160px; font-size: 15px; }}
.settings form.line input[type=checkbox] {{ width: auto; }}
.settings .panel {{ flex-basis: 100%; display: flex; flex-direction: column; gap: 10px; padding-top: 10px; border-top: 1px solid var(--sh-line); }}
.settings .panel[hidden] {{ display: none; }}
.settings .note {{ color: var(--sh-mute); font-size: 14px; }}
</style>
<main class="settings"><h1>⚙️ Settings</h1>{notice}{importer}
<h2>Decks</h2>{others}
<div class="row"><form method="post" action="/settings" class="line"><input type="hidden" name="action" value="create">
<input name="name" placeholder="New deck" aria-label="New deck" maxlength="200" autocomplete="off" required><button class="add">Create</button></form></div>
<p class="note">Use :: for a subdeck, such as Languages::Spanish.</p>
<p class="note">Hiding only changes this web app. Deleting a deck erases its cards and
progress on every device, except for a custom study session or other filtered deck, whose cards go back to their decks.</p>
<script>
document.querySelectorAll(".settings .more").forEach((b) => b.addEventListener("click", () => {{
  const open = b.getAttribute("aria-expanded") !== "true";
  b.setAttribute("aria-expanded", open);
  document.getElementById(b.getAttribute("aria-controls")).hidden = !open;
}}));
</script>
</main>"""


def _erase_form(action: str, field: str, value, question: str) -> str:
    import html as h
    return (f'<form method="post" action="/settings" onsubmit="return confirm({h.escape(json.dumps(question), quote=True)})">'
            f'<input type="hidden" name="action" value="{action}"><input type="hidden" name="{field}" value="{h.escape(str(value), quote=True)}">'
            f'<button class="danger">Delete</button></form>')


def _button(action: str, field: str, value, label: str, cls: str = "") -> str:
    return (f'<form method="post" action="/settings"><input type="hidden" name="action" value="{action}">'
            f'<input type="hidden" name="{field}" value="{value}"><button class="{cls}">{label}</button></form>')


def _panel(d: dict, name: str, filtered: bool) -> str:
    """What a deck's ⋯ button opens."""
    import html as h
    session = (f'<div>{_button("rebuild", "did", d["id"], "Rebuild")} {_button("empty", "did", d["id"], "Empty")} '
               '<small>Fill it again from its search, or send its cards back to their decks.</small></div>') if filtered else ""
    return (f'<div class="panel" id="more{d["id"]}" hidden>{session}'
            f'<form method="post" action="/settings" class="line"><input type="hidden" name="action" value="rename">'
            f'<input type="hidden" name="did" value="{d["id"]}"><input name="name" value="{h.escape(name, quote=True)}" aria-label="Name" '
            f'maxlength="200" autocomplete="off" required><button>Rename</button></form>'
            f'<form action="/settings/deck/{d["id"]}/export" class="line"><label><input type="checkbox" name="progress" value="1" autocomplete="off"> '
            f'With my progress and options</label><button>Export .apkg</button></form></div>')


def manage_page(col: Collection, msg: str = "", error: str = "") -> str:
    import html as h
    from .decks import other_decks
    others = []
    for d in other_decks(col, include_hidden=True, include_empty=True):
        toggle = _button("show" if d["hidden"] else "hide", "did", d["id"], "Show" if d["hidden"] else "Hide")
        options = "" if col.decks.is_filtered(d["id"]) else f'<a class="tab" href="/settings/deck/{d["id"]}">Options</a>'
        question = (f"Delete {d['name']}? Its cards go back to their decks." if col.decks.is_filtered(d["id"])
                    else f"Erase {d['name']} and its progress?")
        others.append(f'<div class="row{" hidden" if d["hidden"] else ""}" style="margin-left:{d["depth"] * 20}px">'
                      f'<span class="name">{h.escape(d["name"])}</span>{options}{toggle}'
                      f'{_erase_form("delete", "did", d["id"], question)}'
                      f'<button type="button" class="more" aria-expanded="false" aria-controls="more{d["id"]}" aria-label="More for {h.escape(d["name"], quote=True)}">⋯</button>'
                      f'{_panel(d, col.decks.name(d["id"]), col.decks.is_filtered(d["id"]))}</div>')
    notice = (f'<p class="err">{h.escape(error)}</p>' if error else "") + (f'<p class="msg">{h.escape(msg)}</p>' if msg else "")
    return PAGE.format(notice=notice, importer=IMPORT_SECTION,
                       others="".join(others) or '<p class="note">No decks yet.</p>')
