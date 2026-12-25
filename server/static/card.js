// Shows cards for the review page and the card browser. Card HTML comes from
// the deck's own templates and renders in a sandboxed frame: its scripts run,
// like in Anki, but in an isolated origin that can't reach this page, the
// sign-in cookie or the API. The frame talks to this page only through postMessage.
// Keys pressed in the frame go to onKey(key, ctrl).
window.cardFrame = (frame, onKey) => {
  "use strict";
  let media = "/media/";

  const player = new Audio();
  let playlist = [], speaking = null;
  player.addEventListener("ended", () => { if (playlist.length) start(playlist.shift()); });
  // A sound is a media file's name, or text for the browser to read out ({{tts}} tags).
  function start(sound) {
    if (typeof sound === "string") { player.src = "/media/" + encodeURIComponent(sound); player.play().catch(() => {}); return; }
    if (!window.speechSynthesis) return;
    const u = speaking = new SpeechSynthesisUtterance(sound.text);
    u.lang = sound.lang.replace("_", "-");
    u.rate = sound.speed || 1;
    u.onend = u.onerror = () => { if (speaking === u) { speaking = null; if (playlist.length) start(playlist.shift()); } };
    speechSynthesis.speak(u);
  }
  function play(sounds) {
    player.pause();
    if (speaking) { speaking = null; speechSynthesis.cancel(); }
    playlist = sounds.slice();
    if (playlist.length) start(playlist.shift());
  }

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
    " .typeMissed { background: #ccc; color: black; }" +
    " #image-occlusion-container { position: relative; margin: 0 auto; max-height: calc(95vh - 40px); }" +
    " #image-occlusion-container img, #image-occlusion-canvas { position: absolute; top: 0; left: 0; width: 100%; height: 100%; }" +
    " #image-occlusion-container img { max-width: unset; max-height: unset; }</style>";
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
      if (a) { e.preventDefault(); send({ kind: "play", src: a.dataset.src, say: a.dataset.say }); }
    });
    document.addEventListener("keydown", (e) => {
      const t = e.target;
      if (t && (/^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName) || t.isContentEditable) && e.key !== "Enter") return;
      const ctrl = e.ctrlKey || e.metaKey;
      if (ctrl ? e.key === "z" : /^[rbie@=!*-]$/.test(e.key) || (front ? (e.key === " " || e.key === "Enter") : /^[1-4]$/.test(e.key))) {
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
      if (!m.quiet) scrollTo(0, 0);
      const box = document.getElementById("typeans");
      if (box && box.tagName === "INPUT" && !m.quiet) box.focus();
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
      BASE + NIGHT.replace("<style>", '<style id="night">') + script(ANKI_GLOBALS) +
      `<script src="${O}/static/occlusion.js"><\/script></head>` +
      '<body class="card"><div id="qa"></div>' + script(CARD_JS) + "</body></html>";
    return shellReady;
  }
  // Show one side of a card; `link` is where its media loads from. `quiet`
  // leaves the focus and the scroll position alone.
  async function render(card, html, front, link, quiet = false) {
    media = link;
    const night = document.documentElement.classList.contains("dark");
    await shell();
    frame.contentWindow.postMessage({ kind: "show", html, front, night, quiet,
      cls: `card card${card.ord + 1}${night ? " nightMode night_mode" : ""}` }, "*");
  }

  // Messages from the card frame; anything else posting here is ignored.
  let typedId = 0;
  const typedWaits = new Map();
  addEventListener("message", (e) => {
    if (e.source !== frame.contentWindow || !e.data) return;
    const m = e.data;
    if (m.kind === "ready") onReady();
    else if (m.kind === "play" && typeof m.src === "string") play([m.src]);
    else if (m.kind === "play" && typeof m.say === "string") {
      const { text, lang, speed } = JSON.parse(m.say);
      play([{ text: String(text), lang: String(lang), speed: Number(speed) }]);
    }
    else if (m.kind === "key") onKey(String(m.key), m.ctrl === true);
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

  return { render, play, typedInCard };
};
