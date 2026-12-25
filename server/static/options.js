// Deck options: shows the fields that apply, and lights Save up on a change.
(() => {
  const form = document.querySelector(".options form"), save = form.querySelector(".bar button");
  const preset = document.getElementById("preset"), f = form.elements;
  // A hidden field is disabled too, so it's neither checked nor sent.
  const show = (el, on) => {
    el.hidden = !on;
    for (const x of el.matches("input") ? [el] : el.querySelectorAll("input, select, textarea")) x.disabled = !on;
  };
  // Sort orders that add nothing to a random gather order, by gather order, as in Anki.
  const REDUNDANT = { 3: ["2", "3"], 4: ["2", "3", "4"] };
  const state = () => new URLSearchParams(new FormData(form)).toString();

  function refresh() {
    const fsrs = f.fsrs.checked;
    form.querySelectorAll(".sm2").forEach((el) => show(el, !fsrs));
    form.querySelectorAll(".fsrs").forEach((el) => show(el, fsrs));
    for (const box of form.querySelectorAll(".tabbed")) {
      const tab = box.querySelector("input:checked").value, off = box.parentElement.hidden;
      box.querySelectorAll("[data-tab]").forEach((el) => { show(el, el.dataset.tab === tab); el.disabled ||= off; });
    }
    const sort = f.new_card_sort_order, off = REDUNDANT[f.new_card_gather_priority.value] || [];
    for (const o of sort.options) o.disabled = off.includes(o.value);
    if (sort.selectedOptions[0].disabled) sort.value = "0";
  }

  const optimize = document.getElementById("optimize"), said = document.getElementById("optimized");
  optimize.addEventListener("click", async () => {
    optimize.disabled = true;
    said.textContent = "Optimizing… this can take a minute.";
    try {
      const r = await fetch(`${location.pathname}/optimize`, { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ preset: Number(preset.value), params: f.fsrs_params.value }) });
      if (r.status === 401) { location.href = "/login"; return; }
      const out = await r.json();
      if (out.params) { f.fsrs_params.value = out.params; changed(); }
      said.textContent = out.message || out.error;
    } catch (e) {
      console.error(e);
      said.textContent = "Something went wrong. Try again.";
    } finally { optimize.disabled = false; }
  });

  refresh();
  const start = state();
  const edited = () => state() !== start;
  function changed() {
    refresh();
    const on = edited() || form.dataset.switching === "1";
    save.disabled = !on;
    save.classList.toggle("primary", on);
  }
  form.addEventListener("input", (e) => { if (e.target !== preset) changed(); });
  // Another preset loads with its own values; Save then moves the deck to it.
  const shown = preset.value;
  let leaving = false;
  preset.addEventListener("change", () => {
    const to = preset.value;
    preset.value = shown;
    if (edited() && !confirm("Switch preset without saving your changes?")) return;
    leaving = true;
    location.href = `${location.pathname}?preset=${to}`;
  });
  form.addEventListener("submit", () => { leaving = true; save.disabled = true; });
  addEventListener("beforeunload", (e) => { if (!leaving && edited()) e.preventDefault(); });
  addEventListener("pageshow", (e) => { if (e.persisted) { leaving = false; changed(); } });
  changed();
})();
