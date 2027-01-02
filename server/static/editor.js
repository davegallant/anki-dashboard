// The note editor of the review page and the card browser: a dialog with a text
// box for each field's HTML, the tags, and the card as it would look. The HTML is
// never put in this page, only in the isolated frame from card.js.
// After a save, onSaved gets the server's new version of the card.
window.noteEditor = (onSaved, reviewId) => {
  "use strict";
  const box = document.createElement("dialog");
  box.id = "editbox";
  box.setAttribute("aria-labelledby", "edittitle");
  box.innerHTML = `<form method="dialog"><h2 id="edittitle">Edit note</h2>
    <div class="panes"><fieldset class="fields"></fieldset>
      <iframe sandbox="allow-scripts" title="preview"></iframe></div>
    <p class="err" role="alert"></p>
    <div class="actions"><button type="button" class="btn side"></button>
      <button type="button" class="btn" data-close>Cancel</button><button type="submit" class="btn primary">Save</button></div></form>`;
  document.body.append(box);
  const find = (selector) => box.querySelector(selector);
  const fieldset = find("fieldset"), err = find(".err"), submit = find("[type=submit]"), side = find(".side");
  const { render, play } = cardFrame(find("iframe"), () => {});
  let cid = 0, fields = [], tags = null, accept = "", back = true, card = null, asked = 0, timer = 0, opening = false;
  let skipSyncCheck = false;

  async function api(path, body) {
    const headers = reviewId ? { "X-Review-Id": reviewId() } : {};
    const init = { headers };
    if (body !== undefined) {
      headers["Content-Type"] = "application/json";
      init.method = "POST";
      init.body = JSON.stringify(body);
    }
    const r = await fetch(path, init);
    return { ok: r.ok, status: r.status, ...(await r.json().catch(() => ({}))) };
  }

  function input(tag, name, value) {
    const label = document.createElement("label"), area = document.createElement(tag), text = document.createElement("span");
    text.textContent = name;
    area.value = value;
    area.spellcheck = false;
    area.autocapitalize = "off";
    area.dir = "auto";
    label.append(text, area);
    fieldset.append(label);
    return area;
  }
  // Line breaks are <br> in a note. They show as real ones, unless the field has
  // some of those too: then it stays as it is, so nothing gets mixed up.
  function addField({ name, html }) {
    const raw = /[\r\n]/.test(html);
    const area = input("textarea", name, raw ? html : html.replaceAll("<br>", "\n"));
    area.rows = 2;
    if (raw) {
      const note = document.createElement("p");
      note.className = "raw";
      note.textContent = "Line breaks on the card are <br> in this field.";
      area.parentElement.after(note);
    }
    return { name, html, area, start: area.value, now: () => (raw ? area.value : area.value.replaceAll("\n", "<br>")) };
  }

  const changed = () => fields.filter((f) => f.area.value !== f.start);
  const newTags = () => tags && tags.value !== tags.defaultValue;
  const dirty = () => box.open && (changed().length > 0 || newTags());

  function showSide() {
    side.textContent = back ? "Show question" : "Show answer";
    // "quiet": the preview leaves the focus and the scroll position alone.
    if (card) return render(card, back ? card.answer : card.question, true, card.media, true);
  }
  async function preview() {
    const mine = ++asked;
    const r = await api(`/api/cards/${cid}/draft`, { fields: Object.fromEntries(changed().map((f) => [f.name, f.now()])) });
    if (mine !== asked || !r.ok) return;  // typed more meanwhile
    card = r;
    await showSide();
  }

  function warn(text, confirm = "") {
    err.textContent = text;
    accept = confirm;
    submit.textContent = confirm || skipSyncCheck ? "Save anyway" : "Save";
  }

  async function save() {
    if (fieldset.disabled) return;
    if (!dirty()) return box.close();
    const focused = document.activeElement;
    const body = { fields: Object.fromEntries(changed().map((f) => [f.name, [f.html, f.now()]])),
      tags: newTags() ? [tags.defaultValue, tags.value] : null, accept };
    fieldset.disabled = submit.disabled = true;
    let r;
    try {
      // A pre-save sync during review could clear Undo. Ask before saving without it.
      const sync = reviewId ? { status: "deferred" } : await window.syncWidget.requestSync().catch(() => ({}));
      if (sync.status === "deferred" && !skipSyncCheck) {
        skipSyncCheck = true;
        warn("Couldn't check for changes from another device while review is open. Saving may replace those changes.");
      } else {
        r = await api(`/api/cards/${cid}/note`, body);
      }
    } catch (e) { console.error(e); r = { ok: false }; } finally { fieldset.disabled = submit.disabled = false; }
    if (!r) {
      focused.focus();
      return;
    }
    if (r.ok) {
      box.close();
      return onSaved(r);
    }
    if (r.warning) warn(r.warning, r.warning);
    else if (r.status === 401) warn("You're signed out. Sign in in another tab, then save again.");
    else if (r.status === 404) warn("This card is gone.");
    else warn(r.status === 400 && r.error || "Couldn't save. Try again.");
    focused.focus();
  }

  function cancel() {
    if (!fieldset.disabled && (!dirty() || confirm("Discard your changes?"))) box.close();
  }

  fieldset.addEventListener("input", () => {
    skipSyncCheck = false;
    warn("");
    clearTimeout(timer);
    timer = setTimeout(() => preview().catch(console.error), 200);
  });
  side.addEventListener("click", () => { back = !back; showSide(); });
  find("[data-close]").addEventListener("click", cancel);
  find("form").addEventListener("submit", (e) => { e.preventDefault(); save(); });
  box.addEventListener("cancel", (e) => { e.preventDefault(); cancel(); });  // e.g. Android's Back
  box.addEventListener("keydown", (e) => {
    e.stopPropagation();  // not the page's keys, even when this one closes the editor
    if (e.isComposing) return;  // Escape and Enter belong to the Japanese keyboard
    if (e.key === "Escape") { e.preventDefault(); cancel(); }
    else if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); save(); }
  });
  box.addEventListener("close", () => { asked++; clearTimeout(timer); play([]); });
  addEventListener("beforeunload", (e) => { if (dirty()) e.preventDefault(); });

  async function open(id) {
    if (opening || box.open) return;
    opening = true;
    try { await load(id); } finally { opening = false; }
    if (!card && !submit.hidden) await preview().catch(console.error);
    find("iframe").style.visibility = "";
  }
  async function load(id) {
    cid = id; fields = []; tags = null; card = null; back = true;
    skipSyncCheck = false;
    warn("");
    const r = await api(`/api/cards/${cid}/note`).catch(() => ({ ok: false }));
    if (r.status === 401) { location.href = "/login"; return; }
    fieldset.replaceChildren();
    submit.hidden = side.hidden = !r.ok;
    find("iframe").style.visibility = "hidden";  // not the last note's card
    if (r.ok) {
      fields = r.fields.map(addField);
      tags = input("input", "Tags", r.tags);
      tags.defaultValue = r.tags;
      tags.placeholder = "Separated by spaces";
    } else warn("Couldn't open this note. Try again.");
    box.showModal();
    showSide();
    if (r.ok) fields[0].area.focus();
  }
  return { open, box };
};
