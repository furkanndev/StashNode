// "Watch" / "Watching ✓" in the corner of a profile page on Instagram, X, TikTok and
// YouTube, while the server watches that site. It only talks to the background, which asks the
// StashNode server; the site itself is never asked.
(() => {
  function watchButtonState(href, status, busy = false) {
    const profile = globalThis.StashProfileLink.profileFromUrl(href);
    if (!profile || !status?.visible) return { show: false, label: "watchFollow", note: null };
    const label = busy ? "watchBusy" : status.watched ? "watchFollowing" : "watchFollow";
    return { show: true, label, note: status.note ?? null };
  }

  globalThis.StashWatchButton = { watchButtonState };
  if (typeof module !== "undefined") {
    globalThis.StashProfileLink ??= require("../lib/profile-link.js");
    module.exports = globalThis.StashWatchButton;
    return;
  }

  const t = (key) => chrome.i18n.getMessage(key);
  const box = document.createElement("div");
  box.className = "stashnode-watch";
  box.hidden = true;
  const note = document.createElement("div");
  note.className = "stashnode-watch-note";
  const button = document.createElement("button");
  button.type = "button";
  button.className = "stashnode-watch-button";
  box.append(note, button);
  document.documentElement.append(box);

  let status = null;
  let busy = false;
  let shownUrl = null;
  let ticket = 0;

  function draw() {
    const state = watchButtonState(location.href, status, busy);
    box.hidden = !state.show;
    button.textContent = t(state.label);
    button.disabled = busy;
    note.textContent = state.note ? t(state.note) : "";
    note.hidden = !state.note;
  }

  function flash(key) {
    button.textContent = t(key);
    setTimeout(draw, 2000);
  }

  async function refresh() {
    // A new address forgets the old answer; the same one keeps it until the new one comes,
    // so a redraw after a change elsewhere does not blink.
    if (location.href !== shownUrl) status = null;
    shownUrl = location.href;
    draw();
    if (!StashProfileLink.profileFromUrl(shownUrl)) return;
    const mine = ++ticket;
    const answer = await chrome.runtime.sendMessage({ type: "watch-status", url: shownUrl }).catch(() => null);
    if (mine !== ticket) return; // the page moved on meanwhile
    status = answer;
    draw();
  }

  button.addEventListener("click", async () => {
    busy = true;
    draw();
    const url = location.href;
    const message = { type: "watch-toggle", url, watched: Boolean(status?.watched) };
    const answer = await chrome.runtime.sendMessage(message).catch(() => null);
    busy = false;
    if (!answer || answer.error) {
      draw();
      return flash("watchError");
    }
    if (location.href === url) status = answer;
    draw();
  });

  refresh();
  chrome.storage.onChanged.addListener((changes, area) => {
    // Changed in the popup or another tab, or the server was just set up.
    if (area === "local" && (changes.watchChanged || changes.settings)) refresh();
  });
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") refresh();
  });

  // These sites change the address without loading a page.
  setInterval(() => {
    if (location.href !== shownUrl) refresh();
  }, 700);
})();
