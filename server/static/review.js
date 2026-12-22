// Anki review for any deck. Card HTML comes from the deck's own templates
// and renders in a sandboxed frame: its scripts run, like in Anki, but in an
// isolated origin that can't reach this page, the sign-in cookie or the API.
// The frame talks to this page only through postMessage.
(() => {
  "use strict";
  const DID = document.body.dataset.did;
  const frame = document.getElementById("card");
  const bar = document.getElementById("bar");
  const doneBox = document.getElementById("done");
  const el = (id) => document.getElementById(id);
  let cur = null, media = "/media/", t0 = 0, answered = 0, revealed = false, busy = false;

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
  // Deck scripts can load media from this server and nothing else: no
  // requests elsewhere, so a shared deck can't send your cards anywhere.
  const O = location.origin;
  const CSP = `default-src 'none'; script-src 'unsafe-inline' ${O}; style-src 'unsafe-inline' ${O}; ` +
    `img-src ${O} data: blob:; media-src ${O} data: blob:; font-src ${O} data:`;
  // MathJax, set up like Anki's reviewer: only \\(…\\) and \\[…\\] are formulas.
  // Bundled with the app, and loaded by the first card that has one.
  const MATHJAX = JSON.stringify(O + "/static/mathjax/tex-chtml-full.js");
  const MATHJAX_CONFIG = {
    tex: { inlineMath: [["\\(", "\\)"]], displayMath: [["\\[", "\\]"]], processEscapes: false,
      processEnvironments: false, processRefs: false, packages: { "[+]": ["noerrors", "mathtools", "mhchem"] } },
    chtml: { fontURL: O + "/static/mathjax/output/chtml/fonts/woff-v2" },
    options: { enableMenu: false }, startup: { typeset: false },
  };
  // What deck scripts written for desktop Anki expect to find.
  const ANKI_GLOBALS = "var onUpdateHook = [], onShownHook = []; function pycmd() {}";
  // The card frame loads once and each side's HTML is swapped in, like Anki's
  // own reviewer: big deck fonts download once, not on every card. This runs
  // in it: Anki's reviewer hooks, the deck's scripts on each swap, and the
  // keys, sound buttons and type-in-the-answer box, sent to this page.
  const CARD_JS = `(() => {
    let front = true, queue = Promise.resolve();
    const send = (m) => parent.postMessage(m, "*");
    document.addEventListener("click", (e) => {
      const a = e.target.closest && e.target.closest(".anki-play");
      if (a) { e.preventDefault(); send({ kind: "play", src: a.dataset.src }); }
    });
    document.addEventListener("keydown", (e) => {
      const t = e.target;
      if (t && (/^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName) || t.isContentEditable) && e.key !== "Enter") return;
      const ctrl = e.ctrlKey || e.metaKey;
      if (ctrl ? e.key === "z" : /^[r@-]$/.test(e.key) || (front ? (e.key === " " || e.key === "Enter") : /^[1-4]$/.test(e.key))) {
        e.preventDefault(); send({ kind: "key", key: e.key, ctrl });
      }
    });
    let mathjax = null;
    function loadMathJax() {
      return mathjax = mathjax || new Promise((resolve, reject) => {
        window.MathJax = ${JSON.stringify(MATHJAX_CONFIG)};
        const s = document.createElement("script");
        s.src = ${MATHJAX}; s.onload = resolve; s.onerror = () => { mathjax = null; reject(new Error("MathJax did not load")); };
        document.head.append(s);
      }).then(() => MathJax.startup.promise);
    }
    async function typeset(qa) {
      if (!/\\\\[([]/.test(qa.textContent)) return;
      qa.style.visibility = "hidden";  // no flash of the raw formula
      try { await loadMathJax(); MathJax.typesetClear(); await MathJax.typesetPromise([qa]); }
      catch (err) { console.error(err); }
      finally { qa.style.visibility = ""; }
    }
    async function show(m) {
      front = m.front;
      document.body.className = m.cls;
      document.getElementById("night").disabled = !m.night;
      onUpdateHook.length = 0; onShownHook.length = 0;
      const qa = document.getElementById("qa");
      qa.innerHTML = m.html;
      // Scripts set with innerHTML don't run: swap in fresh ones, in order.
      for (const old of [...qa.querySelectorAll("script")]) {
        const s = document.createElement("script");
        for (const a of old.attributes) s.setAttribute(a.name, a.value);
        s.textContent = old.textContent;
        const loaded = s.src ? new Promise((r) => { s.onload = s.onerror = r; }) : null;
        old.replaceWith(s);
        if (loaded) await loaded;
      }
      await typeset(qa);
      scrollTo(0, 0);
      const box = document.getElementById("typeans");
      if (box && box.tagName === "INPUT") box.focus();
      for (const hook of [...onUpdateHook, ...onShownHook]) { try { hook(); } catch (err) { console.error(err); } }
    }
    addEventListener("message", (e) => {
      if (e.source !== parent || !e.data) return;
      if (e.data.kind === "show") queue = queue.then(() => show(e.data)).catch(console.error);
      else if (e.data.kind === "typed?") {
        const box = document.getElementById("typeans");
        send({ kind: "typed", id: e.data.id, value: box && box.tagName === "INPUT" ? box.value : "" });
      }
    });
    send({ kind: "ready" });
  })()`;
  const script = (js) => "<script>" + js + "<\/script>";
  // The frame is rebuilt only when the media link changes (every few hours).
  let shellMedia = null, shellReady = null, onReady = () => {};
  function shell() {
    if (shellMedia === media) return shellReady;
    shellMedia = media;
    shellReady = new Promise((r) => { onReady = r; });
    frame.srcdoc = '<!doctype html><html><head><meta charset="utf-8">' +
      `<meta http-equiv="Content-Security-Policy" content="${CSP}">` +
      `<meta name="viewport" content="width=device-width, initial-scale=1"><base href="${media}">` +
      BASE + NIGHT.replace("<style>", '<style id="night">') + script(ANKI_GLOBALS) + "</head>" +
      '<body class="card"><div id="qa"></div>' + script(CARD_JS) + "</body></html>";
    return shellReady;
  }
  async function render(html, front) {
    const night = document.documentElement.classList.contains("dark");
    await shell();
    frame.contentWindow.postMessage({ kind: "show", html, front, night,
      cls: `card card${cur.ord + 1}${night ? " nightMode night_mode" : ""}` }, "*");
  }

  // Messages from the card frame; anything else posting here is ignored.
  let typedId = 0;
  const typedWaits = new Map();
  addEventListener("message", (e) => {
    if (e.source !== frame.contentWindow || !e.data) return;
    const m = e.data;
    if (m.kind === "ready") onReady();
    else if (m.kind === "play" && typeof m.src === "string") play([m.src]);
    else if (m.kind === "key") onKey({ key: String(m.key), ctrlKey: m.ctrl === true, preventDefault() {} });
    else if (m.kind === "typed" && typedWaits.has(m.id)) typedWaits.get(m.id)(String(m.value ?? ""));
  });
  // Ask the card what was typed in its type-in-the-answer box.
  function typedInCard() {
    const id = ++typedId;
    return new Promise((resolve) => {
      const done = (v) => { typedWaits.delete(id); resolve(v); };
      typedWaits.set(id, done);
      setTimeout(() => done(""), 1000);
      frame.contentWindow.postMessage({ kind: "typed?", id }, "*");
    });
  }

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
    el("undo").disabled = !r.undo;
    cur = r.card;
    media = r.media || media;
    revealed = false;
    showFlag();
    el("menu").classList.toggle("none", !cur);
    if (!cur) {
      frame.hidden = true; doneBox.hidden = false; bar.replaceChildren();
      el("more").hidden = !r.more;
      return;
    }
    frame.hidden = false; doneBox.hidden = true;
    t0 = Date.now();
    await render(cur.question, true);
    play(cur.audio.q);
    bar.replaceChildren(button("show", "Show answer", "Space", reveal));
  }

  // Type in the answer: what was typed, compared with the field by Anki's backend.
  async function typedAnswer(card) {
    const typed = await typedInCard();
    try { return (await api("/api/decks/typed", { cid: card.cid, typed })).html; } catch (e) { console.error(e); return ""; }
  }

  async function reveal() {
    if (!cur || revealed) return;
    revealed = true;
    const card = cur;
    let html = card.answer;
    if (card.typing) html = html.replace("<!--typeans-->", await typedAnswer(card));
    if (cur !== card) return;
    await render(html, false);
    play(cur.audio.a);
    bar.replaceChildren(...cur.choices.map((c) => button(`r${c.rating}`, c.name, c.interval, () => answer(c.rating))));
  }

  // One step at a time: a second key press while one is saving does nothing.
  async function step(fn) {
    if (busy) return;
    busy = true;
    try { await fn(); await next(); } finally { busy = false; }
  }

  function answer(rating) {
    if (!cur || !revealed) return;
    const cid = cur.cid, ms = Date.now() - t0;
    return step(async () => {
      cur = null;
      // Syncing clears Anki's undo history, so it goes before the answer: the last one can always be undone.
      if (answered && answered % 10 === 0) await api("/api/sync", {}).catch(() => {});
      await api("/api/decks/answer", { cid, rating, ms });
      answered++;
    });
  }

  function undo() {
    if (el("undo").disabled) return;
    return step(() => api("/api/decks/undo", {}));
  }
  el("undo").addEventListener("click", () => { el("undo").blur(); undo(); });

  // The sounds of the side that is showing; a back without its own repeats the front's.
  function replay() {
    if (cur) play(revealed && cur.audio.a.length ? cur.audio.a : cur.audio.q);
  }

  // Bury and suspend move on to the next card; undo brings it back.
  function setAside(action) {
    if (!cur) return;
    const cid = cur.cid;
    return step(async () => { cur = null; await api("/api/cards/action", { cid, action }); });
  }

  // Anki's flags, in its order and colours. Picking the current one takes it off.
  const FLAGS = [["Red", "#e25252"], ["Orange", "#e8963a"], ["Green", "#3fae5a"], ["Blue", "#3f82e0"],
    ["Pink", "#e070c0"], ["Turquoise", "#2fb5b0"], ["Purple", "#9060d8"]];
  const flagButtons = FLAGS.map(([name, color], i) => {
    const b = document.createElement("button");
    b.style.background = color; b.title = b.ariaLabel = `${name} flag`;
    b.addEventListener("click", () => setFlag(i + 1));
    return b;
  });
  el("flags").append(...flagButtons);
  function showFlag() {
    const flag = cur ? cur.flag : 0, mark = el("flag");
    flagButtons.forEach((b, i) => b.setAttribute("aria-pressed", String(i + 1 === flag)));
    mark.hidden = !flag;
    if (flag) { mark.style.color = FLAGS[flag - 1][1]; mark.title = `${FLAGS[flag - 1][0]} flag`; }
  }
  async function setFlag(n) {
    closeMenu();
    if (!cur || busy) return;
    busy = true;
    const card = cur, flag = card.flag === n ? 0 : n;
    try {
      await api("/api/cards/action", { cid: card.cid, action: "flag", flag });
      card.flag = flag;
      showFlag();
      el("undo").disabled = false;
    } finally { busy = false; }
  }

  function closeMenu() { el("menu").open = false; }
  el("menu").addEventListener("click", (e) => {
    const b = e.target.closest("[data-action]");
    if (!b) return;
    closeMenu();
    if (b.dataset.action === "replay") replay(); else setAside(b.dataset.action);
  });
  addEventListener("click", (e) => { if (!el("menu").contains(e.target)) closeMenu(); });
  addEventListener("blur", closeMenu);  // a click in the card

  function onKey(e) {
    if (e.altKey) return;
    if (e.ctrlKey || e.metaKey) { if (e.key === "z") { e.preventDefault(); undo(); } }
    else if (e.key === "Escape") closeMenu();
    else if (e.key === "r") { e.preventDefault(); replay(); }
    else if (e.key === "-") { e.preventDefault(); setAside("bury"); }
    else if (e.key === "@") { e.preventDefault(); setAside("suspend"); }
    else if ((e.key === " " || e.key === "Enter") && !revealed) { e.preventDefault(); reveal(); }
    else if (revealed && /^[1-4]$/.test(e.key)) { e.preventDefault(); answer(Number(e.key)); }
  }
  addEventListener("keydown", onKey);
  addEventListener("pagehide", () => navigator.sendBeacon && navigator.sendBeacon("/api/sync"));

  next().catch((e) => { console.error(e); bar.textContent = "Something went wrong. Reload to try again."; });
})();
