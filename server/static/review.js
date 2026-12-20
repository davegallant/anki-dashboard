// Anki review for any deck. Card HTML comes from the deck's
// own templates and renders in a sandboxed frame (no scripts).
(() => {
  "use strict";
  const DID = document.body.dataset.did;
  const frame = document.getElementById("card");
  const bar = document.getElementById("bar");
  const doneBox = document.getElementById("done");
  const el = (id) => document.getElementById(id);
  let cur = null, t0 = 0, answered = 0, revealed = false;

  async function api(path, body) {
    const init = body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
    const r = await fetch(path, init);
    if (r.status === 401) { location.href = "/login"; throw new Error("signed out"); }
    if (!r.ok) throw new Error(`${path}: ${r.status}`);
    return r.json();
  }

  const player = new Audio();
  let playlist = [];
  player.addEventListener("ended", () => { if (playlist.length) start(playlist.shift()); });
  function start(name) { player.src = "/media/" + encodeURIComponent(name); player.play().catch(() => {}); }
  function play(names) { playlist = names.slice(); if (playlist.length) start(playlist.shift()); }

  // Dark theme: like Anki's night mode, a "nightMode" class and dark defaults
  // that the deck's own styling can still override.
  const NIGHT = "<style>html { background: #22242b; } body.nightMode { background: #22242b; color: #eef0f4; }" +
    " .nightMode a { color: #8ab4ff; }</style>";
  // Anki's reviewer gives the card a 20px margin; we add more on top so
  // big first-line text clears the top bar. The deck's own CSS still wins.
  // Type in the answer: the input and diff styles from Anki's reviewer.
  const BASE = "<style>body { margin: 48px 20px 20px; overflow-wrap: break-word; }" +
    " #typeans { width: 100%; box-sizing: border-box; line-height: 1.75; }" +
    " .typeGood { background: #afa; color: black; } .typeBad { background: #faa; color: black; }" +
    " .typeMissed { background: #ccc; color: black; }</style>";
  function render(html) {
    const night = document.documentElement.classList.contains("dark");
    frame.srcdoc = '<!doctype html><html><head><meta charset="utf-8">' +
      '<meta name="viewport" content="width=device-width, initial-scale=1"><base href="/media/">' +
      BASE + (night ? NIGHT : "") + "</head>" +
      `<body class="card card${cur.ord + 1}${night ? " nightMode night_mode" : ""}">${html}</body></html>`;
  }
  frame.addEventListener("load", () => {
    const doc = frame.contentDocument;
    if (!doc) return;
    doc.querySelectorAll(".anki-play").forEach((a) =>
      a.addEventListener("click", (e) => { e.preventDefault(); play([a.dataset.src]); }));
    doc.addEventListener("keydown", onKey);  // keys still work after tapping into the card
    const box = doc.getElementById("typeans");
    if (box && box.tagName === "INPUT") box.focus();
  });

  function button(cls, label, sub, onclick) {
    const b = document.createElement("button");
    b.className = cls;
    b.append(label);
    if (sub) { const s = document.createElement("small"); s.textContent = sub; b.append(s); }
    b.addEventListener("click", onclick);
    return b;
  }

  function setCounts(c) { el("new").textContent = c.new; el("learn").textContent = c.learn; el("due").textContent = c.review; }

  el("more").addEventListener("click", async () => {
    el("more").disabled = true;
    try { await api("/api/decks/more", { did: Number(DID) }); } finally { el("more").disabled = false; }
    doneBox.hidden = true; frame.hidden = false;
    next();
  });

  async function next() {
    const r = await api(`/api/decks/${DID}/next`);
    setCounts(r.counts);
    cur = r.card;
    revealed = false;
    if (!cur) {
      frame.hidden = true; doneBox.hidden = false; bar.replaceChildren();
      el("more").hidden = !r.more;
      return;
    }
    t0 = Date.now();
    render(cur.question);
    play(cur.audio.q);
    bar.replaceChildren(button("show", "Show answer", "Space", reveal));
  }

  // Type in the answer: what was typed, compared with the field by Anki's backend.
  async function typedAnswer(card) {
    const box = frame.contentDocument && frame.contentDocument.getElementById("typeans");
    const typed = box && box.tagName === "INPUT" ? box.value : "";
    try { return (await api("/api/decks/typed", { cid: card.cid, typed })).html; } catch (e) { console.error(e); return ""; }
  }

  async function reveal() {
    if (!cur || revealed) return;
    revealed = true;
    const card = cur;
    let html = card.answer;
    if (card.typing) html = html.replace("<!--typeans-->", await typedAnswer(card));
    if (cur !== card) return;
    render(html);
    play(cur.audio.a);
    bar.replaceChildren(...cur.choices.map((c) => button(`r${c.rating}`, c.name, c.interval, () => answer(c.rating))));
  }

  async function answer(rating) {
    if (!cur || !revealed) return;
    const cid = cur.cid;
    cur = null;
    await api("/api/decks/answer", { cid, rating, ms: Date.now() - t0 });
    if (++answered % 10 === 0) api("/api/sync", {}).catch(() => {});
    next();
  }

  function onKey(e) {
    if (e.target && e.target.id === "typeans" && e.key !== "Enter") return;  // typing the answer
    if ((e.key === " " || e.key === "Enter") && !revealed) { e.preventDefault(); reveal(); }
    else if (revealed && /^[1-4]$/.test(e.key)) { e.preventDefault(); answer(Number(e.key)); }
  }
  addEventListener("keydown", onKey);
  addEventListener("pagehide", () => navigator.sendBeacon && navigator.sendBeacon("/api/sync"));

  next().catch((e) => { console.error(e); bar.textContent = "Something went wrong. Reload to try again."; });
})();
