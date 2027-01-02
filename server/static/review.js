// Anki review for any deck. Cards render in the isolated frame from card.js.
(() => {
  "use strict";
  const DID = document.body.dataset.did;
  const frame = document.getElementById("card");
  const bar = document.getElementById("bar");
  const doneBox = document.getElementById("done");
  const el = (id) => document.getElementById(id);
  const newReviewId = () => crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(36).slice(2)}`;
  let reviewId = newReviewId();
  let cur = null, media = "/media/", t0 = 0, revealed = false, busy = false;

  async function api(path, body, id = reviewId) {
    const headers = id ? { "X-Review-Id": id } : {};
    const init = { headers };
    if (body !== undefined) {
      headers["Content-Type"] = "application/json";
      init.method = "POST";
      init.body = JSON.stringify(body);
    }
    const r = await fetch(path, init);
    if (r.status === 401) { location.href = "/login"; throw new Error("signed out"); }
    if (!r.ok) {
      const e = new Error(`${path}: ${r.status}`);
      e.reason = (await r.json().catch(() => ({}))).error;  // the server's words for it
      throw e;
    }
    return r.json();
  }

  const { render, play, typedInCard } = cardFrame(frame, (key, ctrlKey) => onKey({ key, ctrlKey, preventDefault() {} }));

  function button(cls, label, sub, onclick) {
    const b = document.createElement("button");
    b.className = cls;
    b.append(label);
    if (sub) { const s = document.createElement("small"); s.textContent = sub; b.append(s); }
    b.addEventListener("click", onclick);
    return b;
  }

  // Like Anki, the count the current card belongs to is underlined.
  function setCounts(c, queue) {
    for (const [id, key, name] of [["new", "new", "New"], ["learn", "learn", "Learning"], ["due", "review", "Due"]]) {
      const b = el(id), on = key === queue;
      b.textContent = c[key];
      b.title = on ? `${name} (this card)` : name;
      if (on) b.setAttribute("aria-current", "true"); else b.removeAttribute("aria-current");
    }
  }

  async function next() {
    const r = await api(`/api/decks/${DID}/next`);
    setCounts(r.counts, r.card && r.card.queue);
    el("undo").disabled = !r.undo;
    cur = r.card;
    media = r.media || media;
    revealed = false;
    showFlag();
    el("menu").classList.toggle("none", !cur);
    el("decks").href = cur ? "/" : "/?review=finished";
    if (!cur) {
      frame.hidden = true; doneBox.hidden = false; bar.replaceChildren();
      el("morekind").hidden = !r.more;
      el("custom").hidden = !r.custom;
      return;
    }
    frame.hidden = false; doneBox.hidden = true;
    t0 = Date.now();
    await render(cur, cur.question, true, media);
    play(cur.autoplay ? cur.audio.q : []);  // nothing to play still stops the last sound
    bar.replaceChildren(button("show", "Show answer", "Space", reveal));
  }

  // The next card, or a button to try again when it can't be fetched.
  async function load() {
    try { await next(); } catch (e) {
      console.error(e);
      bar.replaceChildren(button("show", "Try again", "Something went wrong", load));
    }
  }

  // Type in the answer: what was typed, compared with the field by Anki's backend.
  async function typedAnswer(card) {
    try { return (await api("/api/decks/typed", { cid: card.cid, typed: card.typed || "" })).html; } catch (e) { console.error(e); return ""; }
  }

  async function showBack(card) {
    const typed = card.typing ? await typedAnswer(card) : "";
    if (cur === card) await render(card, card.answer.replace("<!--typeans-->", () => typed), false, media);
  }

  async function reveal() {
    if (!cur || revealed) return;
    revealed = true;
    const card = cur;
    if (card.typing) card.typed = await typedInCard();
    await showBack(card);
    if (cur !== card) return;
    play(cur.autoplay ? cur.audio.a : []);
    bar.replaceChildren(...cur.choices.map((c) => button(`r${c.rating}`, c.name, c.interval, () => answer(c.rating))));
  }

  // One step at a time: a second key press while one is saving does nothing.
  // If saving fails, the server's next card shows where things stand.
  async function step(fn) {
    if (busy) return;
    busy = true;
    try { await fn(); } catch (e) { console.error(e); }
    try { await load(); } finally { busy = false; }
  }

  function answer(rating) {
    if (!cur || !revealed) return;
    const cid = cur.cid, ms = Date.now() - t0;
    return step(async () => {
      cur = null;
      await api("/api/decks/answer", { cid, rating, ms });
    });
  }

  async function manualSync() {
    if (busy) return;
    busy = true;
    window.syncWidget.setPending(true);
    try {
      const result = await window.syncWidget.requestSync({ force: true, review: reviewId });
      if (window.syncWidget.reportResult(result.status, true)) {
        el("undo").disabled = true;
        await load();
      }
    } catch (e) {
      console.error(e);
      window.syncWidget.reportResult("offline");
    } finally {
      window.syncWidget.setPending(false);
      busy = false;
    }
  }
  window.reviewManualSync = manualSync;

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

  // Anki's flags and marked star: what the header and menu show for the card.
  // The flags are in Anki's order and colours. Picking the current one takes it off.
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
    el("marked").hidden = !(cur && cur.marked);
    el("marklabel").textContent = cur && cur.marked ? "Unmark note" : "Mark note";
    const flag = cur ? cur.flag : 0, mark = el("flag");
    flagButtons.forEach((b, i) => b.setAttribute("aria-pressed", String(i + 1 === flag)));
    mark.hidden = !flag;
    if (flag) { mark.style.color = FLAGS[flag - 1][1]; mark.title = `${FLAGS[flag - 1][0]} flag`; }
  }
  // A change that leaves the card where it is.
  async function change(key, value, body) {
    closeMenu();
    if (!cur || busy) return;
    busy = true;
    const card = cur;
    try {
      await api("/api/cards/action", { cid: card.cid, ...body });
      card[key] = value;
      showFlag();
      el("undo").disabled = false;
    } finally { busy = false; }
  }
  function setFlag(n) {
    if (!cur) return;
    const flag = cur.flag === n ? 0 : n;
    return change("flag", flag, { action: "flag", flag });
  }
  function toggleMark() {
    if (cur) return change("marked", !cur.marked, { action: "mark", on: !cur.marked });
  }

  // Dialogs: a problem shows inside and leaves the dialog open to try again.
  function openDialog(box) {
    closeMenu();
    box.querySelector(".err").textContent = "";
    box.showModal();
  }
  for (const box of document.querySelectorAll("dialog")) {
    box.querySelector("[data-close]").addEventListener("click", () => box.close());
    // The keys go back to the card, not to the menu button that opened this.
    box.addEventListener("close", () => document.activeElement.blur());
  }
  // The card stays on the side that was showing, with its new text.
  const editor = noteEditor(async ({ cid, question, answer, audio, typing, marked }) => {
    if (!cur || cur.cid !== cid) return;
    Object.assign(cur, { question, answer, audio, typing, marked });
    showFlag();
    el("undo").disabled = false;
    await (revealed ? showBack(cur) : render(cur, question, true, media));
  }, () => reviewId);
  editor.box.addEventListener("close", () => document.activeElement.blur());
  async function editNote() {
    closeMenu();
    if (!cur || busy) return;
    busy = true;
    try { await editor.open(cur.cid); } finally { busy = false; }
  }
  function onSubmit(box, send) {
    const submit = box.querySelector("[type=submit]");
    box.querySelector("form").addEventListener("submit", async (e) => {
      e.preventDefault();
      if (submit.disabled) return;
      submit.disabled = true;
      try { await send(e.target.elements); } catch (err) {
        console.error(err);
        box.querySelector(".err").textContent = err.reason || "Something went wrong. Try again.";
      } finally { submit.disabled = false; }
    });
  }
  function reschedule(action) {
    if (!cur || busy) return;
    openDialog(el(`${action}box`));
    if (action !== "due") return;
    const days = el("duebox").querySelector("input");
    days.value = "1";
    days.select();  // typing replaces it
  }
  // Reschedule the card on screen, then move on.
  async function saveSchedule(box, body) {
    if (!cur || busy) return;
    busy = true;
    try { await api("/api/cards/action", { cid: cur.cid, ...body }); cur = null; } finally { busy = false; }
    box.close();
    return step(async () => {});
  }
  onSubmit(el("duebox"), (f) => saveSchedule(el("duebox"), { action: "due", days: f.days.value }));
  onSubmit(el("resetbox"), () => saveSchedule(el("resetbox"), { action: "reset" }));

  // Custom study: each kind's amount, and what it does to the schedule.
  const STUDY = {
    more: { label: "Increase today's new card limit by", value: 10, max: 9999, note: "Add more new cards to this deck today." },
    forgot: { label: "Days to look back", value: 1, max: 30, note: "Cards you answered Again. Answers don't change when cards are next due." },
    ahead: { label: "Days ahead", value: 1, max: 365, note: "Cards due soon, reviewed early. Answers reschedule them." },
    cram: { label: "Cards at most", value: 100, max: 9999, note: "Any cards, in random order. Answers don't change when they are next due." },
  };
  const study = el("studybox").querySelector("form").elements;
  let studyTags = [];
  function showKind() {
    const kind = STUDY[study.kind.value];
    el("amountlabel").textContent = kind.label;
    el("amountunit").textContent = ["more", "cram"].includes(study.kind.value) ? "cards" : "days";
    el("studynote").textContent = kind.note;
    Object.assign(study.amount, { min: 1, max: kind.max, value: kind.value });
    el("studytags").hidden = study.kind.value !== "cram" || !studyTags.length;
    el("studybox").querySelector(".err").textContent = "";
  }
  for (const radio of study.kind) radio.addEventListener("change", showKind);
  el("custom").addEventListener("click", async () => {
    el("custom").disabled = true;
    try { studyTags = (await api(`/api/decks/${DID}/study`)).tags; } catch (e) { console.error(e); studyTags = []; }
    finally { el("custom").disabled = false; }
    el("studytags").querySelector("div").replaceChildren(...studyTags.map((tag) => {
      const label = document.createElement("label"), check = document.createElement("input");
      check.type = "checkbox"; check.value = tag;
      label.append(check, tag);
      return label;
    }));
    study.kind.value = el("morekind").hidden ? "ahead" : "more";
    openDialog(el("studybox"));
    showKind();
  });
  onSubmit(el("studybox"), async () => {
    const kind = study.kind.value;
    const tags = kind === "cram" ? [...el("studytags").querySelectorAll(":checked")].map((c) => c.value) : [];
    if (kind === "more") {
      await api("/api/decks/more", { did: Number(DID), amount: Number(study.amount.value) });
      el("studybox").close();
      doneBox.hidden = true; frame.hidden = false;
      load();
      return;
    }
    const { did } = await api(`/api/decks/${DID}/study`, { kind, amount: Number(study.amount.value), tags });
    location.href = `/study/deck/${did}`;
  });

  async function showInfo() {
    closeMenu();
    if (!cur || busy) return;
    busy = true;
    const box = el("infobox"), make = (tag, text) => { const e = document.createElement(tag); e.textContent = text; return e; };
    let info = null;
    try { info = await api(`/api/cards/${cur.cid}/info`); } catch (e) { console.error(e); } finally { busy = false; }
    const { rows, history } = info || { rows: [], history: [] };
    box.querySelector("dl").replaceChildren(...rows.flatMap(([label, value]) => [make("dt", label), make("dd", value)]));
    box.querySelector("tbody").replaceChildren(...history.map((h) => {
      const tr = document.createElement("tr");
      tr.append(...[h.date, h.kind, h.rating, h.interval, h.secs].map((text) => make("td", text)));
      return tr;
    }));
    box.querySelector("table").hidden = !history.length;
    box.querySelector(".note").hidden = !info || history.length > 0;
    openDialog(box);
    if (!info) box.querySelector(".err").textContent = "Something went wrong. Try again.";
  }

  function closeMenu() { el("menu").open = false; }
  el("menu").addEventListener("click", (e) => {
    const b = e.target.closest("[data-action]");
    if (!b) return;
    closeMenu();
    const action = b.dataset.action;
    if (action === "replay") replay();
    else if (action === "edit") editNote();
    else if (action === "info") showInfo();
    else if (action === "mark") toggleMark();
    else if (action === "due" || action === "reset") reschedule(action);
    else setAside(action);
  });
  // Browse opens in a new tab, so the session stays where it was.
  el("browse").addEventListener("click", closeMenu);
  addEventListener("click", (e) => { if (!el("menu").contains(e.target)) closeMenu(); });
  addEventListener("blur", closeMenu);  // a click in the card

  function onKey(e) {
    if (e.altKey || document.querySelector("dialog[open]")) return;
    if (e.target === el("sync")) return;
    if (e.ctrlKey || e.metaKey) { if (e.key === "z") { e.preventDefault(); undo(); } }
    else if (e.key === "Escape") closeMenu();
    else if (e.key === "r") { e.preventDefault(); replay(); }
    else if (e.key === "b") { e.preventDefault(); el("browse").click(); }
    else if (e.key === "-") { e.preventDefault(); setAside("bury"); }
    else if (e.key === "@") { e.preventDefault(); setAside("suspend"); }
    else if (e.key === "=") { e.preventDefault(); setAside("bury-note"); }
    else if (e.key === "!") { e.preventDefault(); setAside("suspend-note"); }
    else if (e.key === "e") { e.preventDefault(); editNote(); }
    else if (e.key === "i") { e.preventDefault(); showInfo(); }
    else if (e.key === "*") { e.preventDefault(); toggleMark(); }
    else if ((e.key === " " || e.key === "Enter") && !revealed) { e.preventDefault(); reveal(); }
    else if (revealed && /^[1-4]$/.test(e.key)) { e.preventDefault(); answer(Number(e.key)); }
  }
  addEventListener("keydown", onKey);

  let holdingReview, reviewHeartbeat;
  async function holdReview() {
    const id = reviewId;
    if (holdingReview === id) return;
    holdingReview = id;
    try { await api("/api/decks/review/active", { id }, null); }
    catch (e) { console.error(e); }
    finally { if (holdingReview === id) holdingReview = undefined; }
  }
  function startReview() {
    reviewHeartbeat = setInterval(holdReview, 30_000);
    holdReview();
    load();
  }
  document.addEventListener("visibilitychange", () => { if (!document.hidden && reviewHeartbeat) holdReview(); });
  addEventListener("pageshow", (event) => {
    if (event.persisted) {
      reviewId = newReviewId();
      startReview();
    }
  });
  addEventListener("pagehide", () => {
    clearInterval(reviewHeartbeat);
    reviewHeartbeat = undefined;
    const body = new Blob([JSON.stringify({ id: reviewId })], { type: "application/json" });
    if (!navigator.sendBeacon || !navigator.sendBeacon("/api/decks/review/end", body)) {
      fetch("/api/decks/review/end", { method: "POST", headers: { "Content-Type": "application/json" },
        body, keepalive: true }).catch(() => {});
    }
  });

  startReview();
})();
