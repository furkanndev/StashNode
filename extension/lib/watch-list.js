// The watch list in the Watch tab (lib/panel.js). Talks to the
// StashNode server only. Elements are found by data-watch="<role>" inside the given root.
(() => {
  function popupView({ settings, response, error }) {
    if (!settings?.serverUrl) return { kind: "setup" };
    if (error) return { kind: "error", message: error };
    return { kind: (response?.profiles || []).length ? "list" : "empty" };
  }

  // onState gets every answer of the server (or none), for the switches above the list.
  function startWatchList(root, onState = () => {}) {
    const t = (key) => chrome.i18n.getMessage(key);
    const $ = (role) => root.querySelector(`[data-watch="${role}"]`);
    const PLATFORMS = { instagram: "Instagram", x: "X", tiktok: "TikTok", youtube: "YouTube" };
    const KINDS = { posts: "watchPosts", stories: "watchStories", avatar: "watchAvatar" };
    const STATUS = { ok: "watchOk", off: "watchOff", login_required: "watchLoginRequired", error: "watchFailing", waiting: "watchWaiting", paused: "watchPaused" };
    let settings = null;
    let timer = null;

    async function call(path, init = {}) {
      let response;
      try {
        response = await fetch(`${settings.serverUrl}${path}`, {
          ...init,
          headers: { ...StashApi.authHeaders(settings.apiKey), ...(init.headers || {}) },
          signal: AbortSignal.timeout(15000),
        });
      } catch {
        throw new Error(t("errUnreachable"));
      }
      if (response.status === 401) throw new Error(t("errAuth"));
      const body = await response.json().catch(() => null);
      if (!response.ok) {
        const detail = typeof body?.detail === "string" ? body.detail : `HTTP ${response.status}`;
        throw Object.assign(new Error(detail), { status: response.status });
      }
      return body;
    }

    function ago(iso) {
      if (!iso) return t("watchNever");
      const minutes = Math.max(0, Math.round((Date.now() - Date.parse(iso)) / 60000));
      if (minutes < 60) return `${minutes} ${t("watchMinutes")}`;
      if (minutes < 48 * 60) return `${Math.round(minutes / 60)} ${t("watchHours")}`;
      return `${Math.round(minutes / 1440)} ${t("watchDays")}`;
    }

    function link(url, text) {
      const a = document.createElement("a");
      a.textContent = text;
      if (/^https:\/\//.test(url || "")) {
        a.href = url;
        a.target = "_blank";
        a.rel = "noopener noreferrer";
      }
      return a;
    }

    function button(label, onClick) {
      const b = document.createElement("button");
      b.type = "button";
      b.textContent = label;
      b.addEventListener("click", async () => {
        b.disabled = true;
        $("message").textContent = "";
        try {
          if ((await onClick()) === false) {
            b.disabled = false;
            return; // only asked to confirm
          }
          await chrome.storage.local.set({ watchChanged: Date.now() });
        } catch (error) {
          $("message").textContent = error.message;
        }
        b.disabled = false;
        load();
      });
      return b;
    }

    // Asks on the button itself: confirm() is unreliable inside a toolbar popup (Firefox).
    function removeButton(remove) {
      let armed = null;
      const b = button(t("watchRemove"), async () => {
        if (!armed) {
          b.textContent = t("watchRemoveAsk");
          armed = setTimeout(() => {
            armed = null;
            b.textContent = t("watchRemove");
          }, 4000);
          return false;
        }
        clearTimeout(armed);
        armed = null;
        await remove();
      });
      return b;
    }

    function row(profile) {
      const item = document.createElement("li");
      const title = document.createElement("div");
      title.className = "title";
      title.append(link(profile.profile_url, profile.display_name || `@${profile.username}`), ` · ${PLATFORMS[profile.platform] || profile.platform}`);
      item.append(title);
      for (const feed of profile.feeds) {
        const line = document.createElement("div");
        line.className = feed.status === "ok" ? "ok" : feed.status === "error" || feed.status === "login_required" ? "bad" : "muted";
        line.textContent = `${t(KINDS[feed.kind] || "watchPosts")}: ${t(STATUS[feed.status] || "watchWaiting")}`;
        item.append(line);
      }
      if (profile.last_item) {
        const last = document.createElement("div");
        last.className = "muted";
        last.append(link(profile.last_item.url, `${t("watchLastFound")}: ${ago(profile.last_item.first_seen_at)}`));
        item.append(last);
      }
      const base = `/watch/profiles/${profile.id}`;
      const actions = document.createElement("div");
      actions.className = "actions";
      actions.append(
        button(t("watchCheck"), () => call(`${base}/check`, { method: "POST" })),
        button(profile.paused ? t("watchResume") : t("watchPause"), () =>
          call(`${base}/${profile.paused ? "resume" : "pause"}`, { method: "POST" }),
        ),
        removeButton(() => call(base, { method: "DELETE" })),
      );
      item.append(actions);
      return item;
    }

    async function load() {
      clearTimeout(timer);
      ({ settings } = await chrome.storage.local.get("settings"));
      let response = null;
      let error = null;
      if (settings?.serverUrl) {
        try {
          response = await call("/watch");
        } catch (caught) {
          error = caught.message;
        }
      }
      const view = popupView({ settings, response, error });
      for (const role of ["setup", "setupText"]) if ($(role)) $(role).hidden = view.kind !== "setup";
      $("empty").hidden = view.kind !== "empty";
      $("error").hidden = view.kind !== "error";
      $("error").textContent = view.message || "";
      $("list").replaceChildren(...(view.kind === "list" ? response.profiles.map(row) : []));
      onState({ settings, response });
      if (view.kind !== "setup") timer = setTimeout(load, 30000);
    }

    // Follows changes made elsewhere: the box above, the other list, or new server settings.
    chrome.storage.onChanged.addListener((changes, area) => {
      if (area === "local" && (changes.watchChanged || changes.settings)) load();
    });
    load();
    return { call, load };
  }

  globalThis.StashWatchList = { popupView, startWatchList };
  if (typeof module !== "undefined") module.exports = globalThis.StashWatchList;
})();
