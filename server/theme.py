"""Light/dark theme and home-screen app tags shared by every page.

The choice (light, dark or auto) lives in localStorage; auto follows the OS.
It toggles the `dark` class on <html>, which page styles key off."""

from __future__ import annotations

# In <head>, so the right colours apply before first paint.
HEAD = """<link rel="manifest" href="/static/manifest.webmanifest"><link rel="apple-touch-icon" href="/static/icons/180.png">
<meta name="theme-color" content="#f4f4f6"><style>
:root { --sh-bg: #f4f4f6; --sh-card: #fff; --sh-ink: #2b2b2b; --sh-mute: #707684; --sh-line: #e3e4ea;
  --sh-tab: #eee; --sh-tabink: #555; --sh-accent: #aa00ff; --sh-ok: #2fb67c; --sh-bad: #ef4f5f; }
:root.dark { color-scheme: dark; --sh-bg: #17181c; --sh-card: #22242b; --sh-ink: #eef0f4; --sh-mute: #a0a5b1;
  --sh-line: #33363f; --sh-tab: #2a2d35; --sh-tabink: #c8ccd6; }
body { margin: 0; background: var(--sh-bg); color: var(--sh-ink);
  font-family: "Arial Rounded MT Bold", "Hiragino Maru Gothic ProN", ui-rounded, -apple-system, "Segoe UI", sans-serif; }
.topbar { display: flex; gap: 8px; align-items: center; padding: 10px; font-size: 16px; line-height: 1.3; }
.topbar .side { flex: 1; display: flex; gap: 10px; justify-content: flex-end; align-items: center; flex-wrap: wrap; }
.topbar .who { color: var(--sh-mute); font-size: 14px; }
.topbar .out { font-weight: bold; font-size: 14px; font-family: inherit; padding: 6px 14px; border: 2px solid #ef4f5f; border-radius: 14px;
  background: var(--sh-card); color: #ef4f5f; cursor: pointer; }
.topbar .left { display: flex; gap: 8px; }
@media (max-width: 760px) {
  .topbar { flex-wrap: wrap; }
  /* Icons only, with the names kept for screen readers. */
  .topbar .lbl { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
}
.tab { white-space: nowrap; padding: 6px 14px; border-radius: 14px; text-decoration: none; font-size: 16px;
  color: var(--sh-tabink); background: var(--sh-tab); }
.tab.on { color: #fff; background: var(--sh-accent); }
/* One button look for every page: neutral by default, .primary/.ok/.danger for emphasis. */
.btn { font: inherit; font-size: 16px; line-height: 1.2; border: 0; border-radius: 14px; padding: 10px 18px; cursor: pointer;
  background: var(--sh-tab); color: var(--sh-ink); }
.btn:disabled { opacity: .5; cursor: default; }
/* Every button shows it can be pressed. */
button:not(:disabled) { cursor: pointer; transition: filter .12s, transform .06s; }
button:not(:disabled):hover { filter: brightness(1.1); }
button:not(:disabled):active { transform: translateY(1px); filter: brightness(.95); }
.btn.primary { background: var(--sh-accent); color: #fff; } .btn.ok { background: var(--sh-ok); color: #fff; }
.btn.danger { background: var(--sh-bad); color: #fff; }
.theme { display: inline-flex; border: 2px solid var(--sh-line); border-radius: 14px; background: var(--sh-card); padding: 2px; }
.theme button { font-family: inherit; font-size: 14px; border: 0; background: none; color: var(--sh-mute); border-radius: 10px;
  padding: 3px 8px; cursor: pointer; }
.theme button[aria-pressed="true"] { background: var(--sh-tab); color: var(--sh-ink); }
.banner { padding: 8px 16px; background: #fff3c4; color: #3b2f2a; font-family: sans-serif; }
</style>
<script>(function () {
  var root = document.documentElement, os = matchMedia("(prefers-color-scheme: dark)");
  function get() { try { return localStorage.getItem("theme") || "auto"; } catch (e) { return "auto"; } }
  function apply() {
    var t = get();
    root.classList.toggle("dark", t === "dark" || (t === "auto" && os.matches));
    document.querySelector("meta[name=theme-color]").content = root.classList.contains("dark") ? "#17181c" : "#f4f4f6";
    document.querySelectorAll(".theme button").forEach(function (b) { b.setAttribute("aria-pressed", b.value === t); });
  }
  window.setTheme = function (t) { try { localStorage.setItem("theme", t); } catch (e) {} apply(); };
  os.addEventListener("change", apply);
  document.addEventListener("DOMContentLoaded", apply);
  apply();
})();</script>"""

TOGGLE = ('<span class="theme" role="group" aria-label="Theme">'
          '<button type="button" value="light" title="Light" aria-label="Light theme" onclick="setTheme(this.value)">☀️</button>'
          '<button type="button" value="dark" title="Dark" aria-label="Dark theme" onclick="setTheme(this.value)">🌙</button>'
          '<button type="button" value="auto" title="Auto (match device)" aria-label="Auto theme" '
          'onclick="setTheme(this.value)">Auto</button></span>')
