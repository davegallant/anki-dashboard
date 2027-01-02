(() => {
  "use strict";
  const box = document.getElementById("syncbox");
  if (!box) return;
  const button = document.getElementById("sync");
  const status = document.getElementById("sync-status");
  const toast = document.getElementById("sync-toast");
  const banner = document.getElementById("sync-deferred");
  let lastSynced = Number(box.dataset.lastSync) || null;
  let toastAnimation, retryTimer, pending = false;

  function renderStatus() {
    box.dataset.lastSync = lastSynced ? String(lastSynced) : "";
    status.textContent = pending ? "Syncing…" : lastSynced
      ? `Last synced ${new Date(lastSynced).toLocaleString([], {
        year: "numeric", month: "short", day: "numeric", hour: "numeric", minute: "2-digit",
      })}`
      : "Sync time unavailable";
  }

  function showToast(message, kind) {
    toastAnimation?.cancel();
    toast.className = kind;
    toast.textContent = message;
    toast.setAttribute("role", kind === "error" ? "alert" : "status");
    toast.setAttribute("aria-live", kind === "error" ? "assertive" : "polite");
    toast.hidden = false;
    const fade = matchMedia("(prefers-reduced-motion: reduce)").matches
      ? [{ opacity: 1 }, { opacity: 1 }]
      : [
          { opacity: 0, easing: "ease-in-out" },
          { opacity: 1, offset: 0.15 },
          { opacity: 1, offset: 0.85, easing: "ease-in-out" },
          { opacity: 0 },
        ];
    const animation = toast.animate(fade, { duration: 4000, fill: "both" });
    toastAnimation = animation;
    animation.onfinish = () => {
      if (toastAnimation === animation) toast.hidden = true;
    };
  }

  function setPending(value) {
    pending = value;
    button.disabled = value;
    renderStatus();
  }

  async function requestSync(body = {}) {
    const response = await fetch("/api/sync", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (!response.ok) throw new Error(`sync failed: ${response.status}`);
    const result = await response.json();
    if (Number.isFinite(result.last_synced) && result.last_synced > lastSynced) {
      lastSynced = result.last_synced;
      renderStatus();
    }
    if (result.status !== "deferred") {
      clearTimeout(retryTimer);
      banner?.remove();
    }
    return result;
  }

  function reportResult(result, reviewing = false) {
    if (["none", "normal", "uploaded", "downloaded"].includes(result)) {
      showToast("Sync complete", "success");
      return true;
    }
    if (result === "conflict") {
      showToast("Sync conflict: full sync from desktop Anki needed.", "error");
    } else if (result === "deferred") {
      showToast(`Sync paused while ${reviewing ? "another" : "a"} review is open.`, "error");
    } else {
      showToast("Offline: sync failed.", "error");
    }
    return false;
  }

  window.syncWidget = { requestSync, reportResult, setPending };
  renderStatus();

  async function syncNow(retry = false) {
    if (retry && !banner.isConnected) return;
    if (retry && pending) {
      retryTimer = setTimeout(() => syncNow(true), 5000);
      return;
    }
    if (pending) return;
    if (typeof window.reviewManualSync === "function") {
      await window.reviewManualSync();
      return;
    }
    setPending(true);
    try {
      const result = await requestSync();
      if (!retry || result.status !== "deferred") reportResult(result.status);
    } catch (error) {
      console.error(error);
      if (!retry) reportResult("offline");
    } finally {
      setPending(false);
      if (retry && banner.isConnected) retryTimer = setTimeout(() => syncNow(true), 5000);
    }
  }

  button.addEventListener("click", () => syncNow());
  const url = new URL(location.href);
  if (url.pathname === "/" && url.searchParams.get("review") === "finished") {
    url.searchParams.delete("review");
    history.replaceState(history.state, "", url);
    if (toast.hasAttribute("data-show-on-load")) showToast("Sync complete", "success");
  }
  if (banner) syncNow(true);
})();
