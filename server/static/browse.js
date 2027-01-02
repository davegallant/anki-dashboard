// The card browser's preview: pick a card in the list to see both sides, edit its note or suspend it.
(() => {
  "use strict";
  const el = (id) => document.getElementById(id);
  const list = el("results"), panel = el("preview");
  let cur = null, back = false, asked = 0;
  const { render, play } = cardFrame(el("card"), (key) => onKey(key));

  async function api(path, body) {
    const r = await fetch(path, body && { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    if (r.status === 401) { location.href = "/login"; throw new Error("signed out"); }
    if (!r.ok) throw new Error(`${path}: ${r.status}`);
    return r.json();
  }

  const row = (cid) => list.querySelector(`[data-cid="${cid}"]`);  // null once the list has moved on
  function show() {
    el("side").textContent = back ? "Show question" : "Show answer";
    el("suspend").textContent = cur.suspended ? "Unsuspend" : "Suspend";
    el("replay").hidden = !(cur.audio.q.length + cur.audio.a.length);
    // "front" also tells the frame which keys to pass on; Space flips either side here.
    return render(cur, back ? cur.answer : cur.question, true, cur.media);
  }
  async function open(cid) {
    const mine = ++asked, card = await api(`/api/cards/${cid}`);
    if (mine !== asked) return;  // another card was picked meanwhile
    cur = card; back = false;
    panel.hidden = false;
    for (const b of list.querySelectorAll("[aria-current]")) b.removeAttribute("aria-current");
    row(cid)?.setAttribute("aria-current", "true");
    await show();
  }
  function close() {
    asked++;
    play([]);
    panel.hidden = true;
    const b = cur && row(cur.cid);
    if (b) { b.removeAttribute("aria-current"); b.focus(); }
    cur = null;
  }
  function flip() { back = !back; show(); }
  function replay() { play(back && cur.audio.a.length ? cur.audio.a : cur.audio.q); }

  list.addEventListener("click", (e) => {
    const b = e.target.closest("[data-cid]");
    if (b && bulk.active()) bulk.toggle(Number(b.dataset.cid), e.shiftKey);
    else if (b) open(b.dataset.cid).catch(console.error);
  });
  const bulk = bulkSelect(() => { if (!panel.hidden) close(); });
  el("side").addEventListener("click", flip);
  el("replay").addEventListener("click", replay);
  el("close").addEventListener("click", close);
  el("suspend").addEventListener("click", async () => {
    const card = cur;
    el("suspend").disabled = true;
    try {
      const r = await api("/api/cards/action", { cid: card.cid, action: card.suspended ? "unsuspend" : "suspend" });
      card.suspended = !card.suspended;
      bulk.forget();
      const status = row(card.cid)?.querySelector(".status");
      if (status) status.textContent = r.status;
      if (cur === card) el("suspend").textContent = card.suspended ? "Unsuspend" : "Suspend";
      window.syncWidget.requestSync().catch(() => {});
    } finally { el("suspend").disabled = false; }
  });

  // Every card of the note may read differently now.
  const editor = noteEditor(async ({ cid, rows }) => {
    bulk.forget();
    for (const r of rows) {
      const b = row(r.cid);
      if (!b) continue;
      const q = b.querySelector(".q"), flag = q.querySelector(".flag");
      q.replaceChildren(...(flag ? [flag] : []), r.question || "(empty)");
      b.querySelector(".a").textContent = r.answer;
    }
    const mine = ++asked, card = await api(`/api/cards/${cid}`);
    if (mine === asked) { cur = card; await show(); }
    window.syncWidget.requestSync().catch(() => {});
  });
  function edit() { if (cur) editor.open(cur.cid).catch(console.error); }
  el("edit").addEventListener("click", edit);

  function onKey(key) {
    if (key === "Escape" && !cur && bulk.active()) { bulk.off(); return true; }
    if (!cur || document.querySelector("dialog[open]")) return false;
    if (key === "Escape") close(); else if (key === " ") flip(); else if (key === "r") replay(); else if (key === "e") edit(); else return false;
    return true;
  }
  addEventListener("keydown", (e) => {
    if (e.ctrlKey || e.metaKey || e.altKey || /^(INPUT|SELECT)$/.test(e.target.tagName)) return;
    // Space on a button in the preview presses it, as usual; on a list row it flips the card.
    if (e.key === " " && e.target.closest("#preview button, #sync")) return;
    if (onKey(e.key)) e.preventDefault();
  });
  document.querySelector(".browse select").addEventListener("change", (e) => e.target.form.submit());
})();
