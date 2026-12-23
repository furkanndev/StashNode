// Telegram and ntfy settings on the Watch page. They live on the StashNode server, behind its
// settings password. The password is never stored; the session it opens is kept in the browser's
// memory only, and only for the server that gave it.
(() => {
  if (typeof module !== "undefined") globalThis.StashApi ??= require("./api.js");

  const NAMES = { ntfy: "ntfy", telegram: "Telegram" };

  function isOpenHttp(serverUrl) {
    if (!/^http:/i.test(serverUrl || "")) return false;
    return !["localhost", "127.0.0.1", "[::1]"].includes(new URL(serverUrl).hostname);
  }

  function sentText(results, t) {
    const entries = Object.entries(results);
    if (!entries.length) return { text: t("notifyNone"), ok: false };
    const parts = entries.map(([name, error]) => `${NAMES[name] || name}: ${error === null ? t("notifySent") : `${t("notifyFailed")} (${error})`}`);
    return { text: parts.join(", "), ok: entries.every(([, error]) => error === null) };
  }

  function createClient({ t, settings, session, fetch }) {
    async function request(path, method = "GET", body) {
      const { serverUrl, apiKey } = await settings();
      const open = await session.get();
      const headers = { ...StashApi.authHeaders(apiKey) };
      if (open?.serverUrl === serverUrl) headers["X-Settings-Token"] = open.token;
      if (body !== undefined) headers["Content-Type"] = "application/json";
      let response;
      try {
        response = await fetch(`${serverUrl}${path}`, {
          method,
          headers,
          body: body === undefined ? undefined : JSON.stringify(body),
          signal: AbortSignal.timeout(30000),
        });
      } catch {
        throw new Error(t("errUnreachable"));
      }
      const answer = await response.json().catch(() => null);
      if (response.ok && answer !== null) return answer;
      const detail = typeof answer?.detail === "string" ? answer.detail : `HTTP ${response.status}`;
      throw Object.assign(new Error(detail), { status: response.status });
    }

    async function signIn(password, passwordSet) {
      const { serverUrl } = await settings();
      const { token } = await request(passwordSet ? "/settings/login" : "/settings/password", "POST", { password });
      await session.set({ serverUrl, token });
    }

    // What the page should show. Only a wrong API key makes /settings/status answer 401.
    async function state() {
      const { serverUrl } = (await settings()) || {};
      if (!serverUrl) return { kind: "setup" };
      try {
        const { password_set: passwordSet } = await request("/settings/status");
        if (passwordSet && (await session.get())?.serverUrl === serverUrl) {
          try {
            return { kind: "open", saved: await request("/settings") };
          } catch (error) {
            if (error.status !== 401) throw error;
            await session.clear();
          }
        }
        return { kind: "password", passwordSet };
      } catch (error) {
        return { kind: "error", message: error.status === 401 ? t("errAuth") : error.message };
      }
    }

    return { request, signIn, state };
  }

  function startNotifySettings() {
    const t = (key) => chrome.i18n.getMessage(key);
    const $ = (id) => document.getElementById(id);
    const settings = async () => (await chrome.storage.local.get("settings")).settings;
    const session = {
      get: async () => (await chrome.storage.session.get("settingsSession")).settingsSession,
      set: (value) => chrome.storage.session.set({ settingsSession: value }),
      clear: () => chrome.storage.session.remove("settingsSession"),
    };
    const client = createClient({ t, settings, session, fetch: (...args) => fetch(...args) });
    let filledFor = null; // the server whose values are in the boxes
    let passwordSet = true;
    let latest = 0;

    function tell(element, text, ok = true) {
      element.textContent = text;
      element.className = ok ? "ok" : "bad";
    }

    function draw(saved) {
      for (const group of ["telegram", "ntfy"]) {
        const { source } = saved[group];
        $(`${group}Source`).textContent = source === "web" ? t("notifyWeb") : source === "env" ? t("notifyEnv") : "";
        $(`${group}Remove`).hidden = source !== "web";
      }
      $("telegramToken").placeholder = saved.telegram.token_saved ? t("notifySecret") : "";
      $("ntfyToken").placeholder = saved.ntfy.token_saved ? t("notifySecret") : "";
    }

    // Only the named group is refilled, so saving one form keeps what is typed in the other.
    function fill(saved, groups) {
      if (groups.includes("telegram")) {
        $("telegramToken").value = "";
        $("telegramChat").value = saved.telegram.chat_id || "";
        $("telegramChats").replaceChildren();
      }
      if (groups.includes("ntfy")) {
        $("ntfyUrl").value = saved.ntfy.url || "https://ntfy.sh";
        $("ntfyTopic").value = saved.ntfy.topic || "";
        $("ntfyToken").value = "";
      }
      draw(saved);
    }

    async function refresh() {
      const mine = ++latest;
      const { serverUrl } = (await settings()) || {};
      const now = await client.state();
      if (mine !== latest) return;
      $("notify").hidden = now.kind === "setup";
      $("notifyLogin").hidden = now.kind !== "password";
      $("notifyForms").hidden = now.kind !== "open";
      tell($("notifyStatus"), now.message || "", false);
      if (now.kind === "password") {
        passwordSet = now.passwordSet;
        $("notifyAsk").textContent = t(passwordSet ? "notifyPassAsk" : "notifyPassNew");
        $("notifyHttp").hidden = !isOpenHttp(serverUrl);
        $("notifyRepeat").hidden = passwordSet;
        $("notifyPassword2").required = !passwordSet;
        $("notifyPassword").autocomplete = passwordSet ? "current-password" : "new-password";
        $("notifyEnter").textContent = t(passwordSet ? "notifySignIn" : "notifySet");
      }
      if (now.kind === "open") {
        // Signing in again after the session ended keeps what was typed but not saved.
        fill(now.saved, filledFor === serverUrl ? [] : ["telegram", "ntfy"]);
        filledFor = serverUrl;
      }
      return now;
    }

    // Runs one action of the open settings; an ended session leads back to the password.
    async function run(button, status, action) {
      button.disabled = true;
      tell(status, "");
      try {
        await action();
      } catch (error) {
        if (error.status === 401) {
          if ((await refresh())?.kind === "password") tell($("notifyStatus"), t("notifyEnded"), false);
        } else {
          tell(status, error.message, false);
        }
      }
      button.disabled = false;
    }

    function form(group, values) {
      const status = $(`${group}Status`);
      $(`notify${group === "ntfy" ? "Ntfy" : "Telegram"}`).addEventListener("submit", (event) => {
        event.preventDefault();
        run(event.target.querySelector('[type="submit"]'), status, async () => {
          const hadToken = $(`${group}Token`).placeholder !== "";
          const saved = await client.request(`/settings/${group}`, "PUT", values());
          fill(saved, [group]);
          tell($("notifyTestStatus"), ""); // it may still say that nothing is saved
          tell(status, t(hadToken && !saved[group].token_saved ? "notifyTokenGone" : "notifySaved"));
        });
      });
      // Asks on the button itself, like the watch list.
      const remove = $(`${group}Remove`);
      let armed = null;
      const disarm = () => {
        clearTimeout(armed);
        armed = null;
        remove.textContent = t("watchRemove");
      };
      remove.addEventListener("click", () => {
        if (!armed) {
          remove.textContent = t("notifyRemoveAsk");
          armed = setTimeout(disarm, 4000);
          return;
        }
        disarm();
        run(remove, status, async () => {
          fill(await client.request(`/settings/${group}`, "DELETE"), [group]);
          tell(status, t("notifyRemoved"));
        });
      });
    }
    form("telegram", () => ({ bot_token: $("telegramToken").value, chat_id: $("telegramChat").value }));
    form("ntfy", () => ({ url: $("ntfyUrl").value, topic: $("ntfyTopic").value, token: $("ntfyToken").value }));

    $("telegramFind").addEventListener("click", () =>
      run($("telegramFind"), $("telegramStatus"), async () => {
        const { chats } = await client.request("/settings/telegram/chats", "POST", { bot_token: $("telegramToken").value });
        $("telegramChats").replaceChildren(
          ...chats.map((chat) => {
            const pick = document.createElement("button");
            pick.type = "button";
            pick.className = "plain";
            pick.textContent = `${chat.name} (${chat.id})`;
            pick.addEventListener("click", () => ($("telegramChat").value = chat.id));
            return pick;
          }),
        );
        tell($("telegramStatus"), t(chats.length ? "notifyChatsPick" : "notifyChatsNone"), chats.length > 0);
      }),
    );

    $("notifyTest").addEventListener("click", () =>
      run($("notifyTest"), $("notifyTestStatus"), async () => {
        const { results } = await client.request("/watch/test-notification", "POST");
        const { text, ok } = sentText(results, t);
        tell($("notifyTestStatus"), text, ok);
      }),
    );

    $("notifyLogin").addEventListener("submit", async (event) => {
      event.preventDefault();
      const password = $("notifyPassword").value;
      if (!passwordSet && password !== $("notifyPassword2").value) return tell($("notifyStatus"), t("notifyMismatch"), false);
      $("notifyEnter").disabled = true;
      try {
        await client.signIn(password, passwordSet);
        $("notifyPassword").value = $("notifyPassword2").value = "";
        await refresh();
      } catch (error) {
        if (error.status === 409) await refresh(); // someone chose the password meanwhile
        tell($("notifyStatus"), error.message, false);
      }
      $("notifyEnter").disabled = false;
    });

    $("notifySignOut").addEventListener("click", async () => {
      await session.clear();
      filledFor = null;
      await refresh();
    });

    chrome.storage.onChanged.addListener((changes, area) => {
      if (area === "local" && changes.settings) refresh();
    });
    refresh();
  }

  globalThis.StashNotifySettings = { createClient, sentText, isOpenHttp, startNotifySettings };
  if (typeof module !== "undefined") module.exports = globalThis.StashNotifySettings;
})();
