// Changing many cards at once in the card browser: ticking rows, the bar of
// actions and their dialog. The page syncs when it is left, not after each
// action: a sync clears Anki's undo history, and with it this page's Undo.
// beforeRefresh runs before the list is loaded again.
window.bulkSelect = (beforeRefresh) => {
  "use strict";
  const el = (id) => document.getElementById(id);
  const bar = el("bulk"), box = el("bulkbox"), form = box.querySelector("form"), results = el("results");
  const inBar = (selector) => bar.querySelector(selector), err = box.querySelector(".err"), submit = box.querySelector("[type=submit]");
  const said = inBar("[role=status]"), undoButton = inBar("[data-undo]"), all = inBar("[data-all]");
  const picked = new Set();
  let on = false, last = null, busy = false, token = null, asking = null, changed = false;

  async function api(path, body) {
    const r = await fetch(path, body && { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    if (r.status === 401) { location.href = "/login"; throw new Error("signed out"); }
    const out = await r.json().catch(() => ({}));
    if (r.ok) return out;
    const e = new Error(`${path}: ${r.status}`);
    e.reason = out.error;  // the server's words for it
    throw e;
  }
  const problem = (e) => { console.error(e); return e.reason || "Something went wrong. Try again."; };
  const bulk = (action, value) => api("/api/cards/bulk", { cids: [...picked], action, value });
  const total = () => Number(results.dataset.total);
  const picks = () => [...results.querySelectorAll(".pick")];

  function show() {
    document.querySelector(".browse").classList.toggle("selecting", on);
    for (const p of picks()) p.checked = picked.has(Number(p.value));
    bar.hidden = !on && !said.textContent;
    inBar(".picked").hidden = inBar(".do").hidden = !on;
    inBar(".picked strong").textContent = `${picked.size.toLocaleString("en")} selected`;
    all.textContent = picked.size && picked.size >= total() ? "Select none" : `Select all ${total().toLocaleString("en")}`;
    all.disabled = busy || !(total() || picked.size);
    for (const b of bar.querySelectorAll(".do button")) b.disabled = busy || !picked.size;
    undoButton.hidden = !token; undoButton.disabled = busy;
    inBar(".said").hidden = !said.textContent;
    el("select").hidden = on || !total();
  }
  function say(text, undo = null) { said.textContent = text; token = undo; show(); }
  // One thing at a time.
  async function run(fn) {
    if (busy) return;
    busy = true; show();
    try { await fn(); } finally { busy = false; show(); }
  }

  const found = async () => (await api("/api/browse/cards" + location.search)).cids;
  // Load the list again, or another page of it, keeping what is ticked.
  async function load(href) {
    const r = await fetch(href);
    if (!r.ok || r.redirected) { location.href = href; return; }
    const page = new DOMParser().parseFromString(await r.text(), "text/html");
    beforeRefresh();
    const now = page.getElementById("results");
    results.dataset.total = now.dataset.total;
    results.replaceChildren(...now.childNodes);
    el("count").textContent = page.getElementById("count").textContent;
    last = null;
    show();
  }
  // After a change, untick the cards the search no longer finds: nothing out of sight gets changed next.
  async function refresh() {
    try {
      const cids = new Set(await found());
      for (const cid of picked) if (!cids.has(cid)) picked.delete(cid);
      await load(location.href);
    } catch (e) { console.error(e); picked.clear(); }
  }

  // Shift ticks or unticks everything between this row and the last one.
  function toggle(cid, shift) {
    const rows = picks().map((p) => Number(p.value)), at = rows.indexOf(cid), from = rows.indexOf(last);
    const tick = shift && from >= 0 ? picked.has(last) : !picked.has(cid);
    const range = shift && from >= 0 ? rows.slice(Math.min(at, from), Math.max(at, from) + 1) : [cid];
    for (const c of range) if (tick) picked.add(c); else picked.delete(c);
    last = cid;
    show();
  }
  function off() { on = false; picked.clear(); show(); }
  function forget() { say(""); }  // another change was made or synced, so Undo is over

  async function done(r) {
    if (r.undo) changed = true;
    say(r.message, r.undo);
    await refresh();
  }

  const ASK = {
    flag: { title: "Flag cards", button: "Flag", send: (f) => ["flag", Number(f.flag.value)] },
    tag: { title: "Tags", button: "Save", send: (f) => [f.way.value, f.tags.value] },
    move: { title: "Move to deck", button: "Move", send: (f) => ["move", Number(f.target.value)] },
    delete: { title: "Delete notes", button: "Delete", send: () => ["delete", null] },
  };
  async function ask(name) {
    if (name === "delete") {
      const { notes, cards } = await bulk("count");
      const n = (count, noun) => `${count.toLocaleString("en")} ${noun}${count === 1 ? "" : "s"}`;
      el("toll").textContent = `This deletes ${n(notes, "note")} and ${notes === 1 ? "its" : "their"} ${n(cards, "card")}, with ${cards === 1 ? "its" : "their"} review history.`;
    }
    asking = ASK[name];
    el("bulktitle").textContent = asking.title;
    submit.textContent = asking.button;
    submit.className = name === "delete" ? "btn danger" : "btn primary";
    err.textContent = "";
    for (const f of form.querySelectorAll("[data-for]")) f.hidden = f.disabled = f.dataset.for !== name;
    form.elements.tags.value = "";
    box.showModal();
    (name === "delete" ? box.querySelector("[data-close]") : name === "tag" ? form.elements.tags : form.querySelector("fieldset:not([hidden]) select")).focus();
  }
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    run(async () => {
      submit.disabled = true;
      try {
        const r = await bulk(...asking.send(form.elements));
        box.close();
        await done(r);
      } catch (x) { err.textContent = problem(x); } finally { submit.disabled = false; }
    });
  });
  box.querySelector("[data-close]").addEventListener("click", () => box.close());
  box.addEventListener("keydown", (e) => e.stopPropagation());  // not the page's keys

  el("select").addEventListener("click", () => { on = true; beforeRefresh(); show(); });
  bar.addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    if (b.hasAttribute("data-done")) off();
    else run(async () => {
      try {
        if (b === undoButton) {
          const undo = token;
          token = null;
          await api("/api/cards/bulk/undo", { undo });
          say("Undone.");
          await refresh();
        } else if (b === all) {
          if (picked.size && picked.size >= total()) picked.clear();
          else for (const cid of await found()) picked.add(cid);
        } else if (b.dataset.do) await done(await bulk(b.dataset.do));
        else if (b.dataset.ask) await ask(b.dataset.ask);
      } catch (x) { say(problem(x)); }
    });
  });
  results.addEventListener("click", (e) => {
    const link = on && e.target.closest(".pager a");
    if (link && !e.ctrlKey && !e.metaKey && !e.shiftKey) {
      e.preventDefault();
      run(async () => {
        await load(link.href);
        history.replaceState(null, "", link.href);
        scrollTo(0, 0);
      }).catch(() => { location.href = link.href; });
    }
    const pick = e.target.closest(".pick");
    if (pick) toggle(Number(pick.value), e.shiftKey);
  });
  addEventListener("pagehide", () => { if (changed) navigator.sendBeacon("/api/sync"); });
  show();
  return { active: () => on, toggle, off, forget };
};
