// The two tabs shown in the toolbar popup and on the settings page. Download: which sites get
// the download button in this browser. Watch: what the StashNode server watches, and the list.
(() => {
  if (typeof module !== "undefined") globalThis.STASH_SITES ??= require("./sites.js").STASH_SITES;

  const TABS = ["download", "watch"];
  const WATCHED = [
    { id: "instagram", name: "Instagram" },
    { id: "x", name: "X" },
    { id: "tiktok", name: "TikTok" },
    { id: "youtube", name: "YouTube" },
  ];

  // `platforms` is the server's answer; watch is null when there is nothing to switch.
  function panelView({ tab, sites, settings, platforms }) {
    return {
      tab: TABS.includes(tab) ? tab : TABS[0],
      download: STASH_SITES.map(({ id, name }) => ({ id, name, on: isSiteEnabled(sites, id) })),
      watch: settings?.serverUrl && platforms ? WATCHED.map(({ id, name }) => ({ id, name, on: platforms[id] === true })) : null,
    };
  }

  // The switch has already moved when this runs; it moves back when the change did not go through.
  async function flipSwitch(toggle, send, say) {
    toggle.disabled = true;
    say("");
    try {
      await send(toggle.checked);
      return true;
    } catch (error) {
      toggle.checked = !toggle.checked;
      say(error.message);
      return false;
    } finally {
      toggle.disabled = false;
    }
  }

  // Adds the account whose profile link is in the box; the box keeps a link that was not taken.
  async function addLink(input, send, say, t) {
    const text = input.value.trim();
    if (!text || input.readOnly) return false;
    if (!StashProfileLink.profileFromUrl(text)) {
      say(t("watchBadLink"), false);
      return false;
    }
    input.readOnly = true;
    say("", true);
    try {
      const profile = await send(text);
      input.value = "";
      say(`${t("watchAdded")}: ${profile.display_name || `@${profile.username}`}`, true);
      return true;
    } catch (error) {
      say(error.status === 409 ? t("watchAlready") : error.message, false);
      return false;
    } finally {
      input.readOnly = false;
    }
  }

  function el(tag, attributes = {}, ...children) {
    const element = document.createElement(tag);
    for (const [name, value] of Object.entries(attributes)) element.setAttribute(name, value);
    element.append(...children);
    return element;
  }

  // Rows are made once and only updated, so a refresh never takes the focus from a switch.
  function switchList(onFlip) {
    const box = el("div", { class: "switches" });
    const toggles = new Map();
    function draw(rows) {
      for (const { id, name, on } of rows) {
        if (!toggles.has(id)) {
          const toggle = el("input", { type: "checkbox", role: "switch" });
          toggle.addEventListener("change", () => onFlip(id, toggle));
          toggles.set(id, toggle);
          box.append(el("label", {}, name, toggle));
        }
        const toggle = toggles.get(id);
        if (!toggle.disabled) toggle.checked = on;
      }
    }
    return { box, draw };
  }

  // `more` adds a page's own elements below what every panel has: { watch: [element] }.
  async function startPanel(root, more = {}) {
    const t = (key) => chrome.i18n.getMessage(key);
    const { panelTab } = await chrome.storage.local.get("panelTab");

    const downloads = switchList(async (id, toggle) => {
      const { sites = {} } = await chrome.storage.local.get("sites");
      await chrome.storage.local.set({ sites: { ...sites, [id]: toggle.checked } });
    });
    const watching = switchList(async (id, toggle) => {
      const send = (enabled) =>
        list.call(`/watch/platforms/${id}`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ enabled }),
        });
      const said = root.querySelector('[data-watch="message"]');
      // Everything that shows the watch list redraws on this, the page buttons included.
      if (await flipSwitch(toggle, send, (text) => (said.textContent = text))) {
        await chrome.storage.local.set({ watchChanged: Date.now() });
      }
    });

    const link = el("input", { type: "text", inputmode: "url", autocomplete: "off", spellcheck: "false", placeholder: t("watchPaste"), "aria-label": t("watchPaste") });
    const added = el("p", { role: "status" });
    const adding = el("form", { class: "add", hidden: "" }, link, added);
    const add = async () => {
      const send = (url) =>
        list.call("/watch/profiles", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ url }),
        });
      const say = (text, ok) => {
        added.className = ok ? "ok" : "bad";
        added.textContent = text;
      };
      if (await addLink(link, send, say, t)) await chrome.storage.local.set({ watchChanged: Date.now() });
    };
    // A pasted link is added at once; a typed one with Enter.
    link.addEventListener("input", (event) => {
      if (/^insertFrom(Paste|Drop)/.test(event.inputType || "")) add();
      else added.textContent = "";
    });
    adding.addEventListener("submit", (event) => {
      event.preventDefault();
      add();
    });

    const setup = el("button", { type: "button", class: "primary", "data-watch": "setup", hidden: "" }, t("optionsLink"));
    setup.addEventListener("click", () => chrome.runtime.openOptionsPage());
    const switches = el("div", { hidden: "" }, el("p", { class: "hint" }, t("panelWatchHint")), watching.box);
    const bodies = {
      download: [el("p", { class: "hint" }, t("panelDownloadHint")), downloads.box],
      watch: [
        el("p", { "data-watch": "setupText", class: "hint", hidden: "" }, t("watchSetup")),
        setup,
        el("p", { "data-watch": "error", class: "bad", role: "status", hidden: "" }),
        switches,
        adding,
        el("p", { "data-watch": "message", class: "bad", role: "status" }),
        el("p", { "data-watch": "empty", class: "hint", hidden: "" }, t("watchEmpty")),
        el("ul", { "data-watch": "list", class: "watch-list" }),
      ],
    };
    for (const [name, elements] of Object.entries(more)) {
      bodies[name].push(...elements);
      for (const element of elements) element.hidden = false;
    }
    const labels = { download: t("panelDownload"), watch: t("panelWatch") };
    const tabs = TABS.map((name) =>
      el("button", { type: "button", role: "tab", id: `tab-${name}`, "aria-controls": `panel-${name}` }, labels[name]),
    );
    const panels = TABS.map((name) =>
      el("section", { role: "tabpanel", id: `panel-${name}`, "aria-labelledby": `tab-${name}` }, ...bodies[name]),
    );

    function show(name) {
      TABS.forEach((other, index) => {
        tabs[index].setAttribute("aria-selected", String(other === name));
        tabs[index].tabIndex = other === name ? 0 : -1;
        panels[index].hidden = other !== name;
      });
    }
    function choose(index) {
      show(TABS[index]);
      tabs[index].focus();
      chrome.storage.local.set({ panelTab: TABS[index] });
    }
    tabs.forEach((tab, index) => {
      tab.addEventListener("click", () => choose(index));
      tab.addEventListener("keydown", (event) => {
        const next = { ArrowRight: index + 1, ArrowLeft: index - 1, Home: 0, End: TABS.length - 1 }[event.key];
        if (next === undefined) return;
        event.preventDefault();
        choose((next + TABS.length) % TABS.length);
      });
    });

    const drawDownloads = async () => {
      const { sites } = await chrome.storage.local.get("sites");
      downloads.draw(panelView({ sites }).download);
    };
    root.append(el("div", { role: "tablist" }, ...tabs), ...panels);
    show(panelView({ tab: panelTab }).tab);
    await drawDownloads();
    chrome.storage.onChanged.addListener((changes, area) => {
      if (area === "local" && changes.sites) drawDownloads();
    });

    const list = StashWatchList.startWatchList(root, ({ settings, response }) => {
      const { watch } = panelView({ settings, platforms: response?.platforms });
      switches.hidden = !watch;
      adding.hidden = !settings?.serverUrl;
      if (watch) watching.draw(watch);
    });
  }

  globalThis.StashPanel = { panelView, flipSwitch, addLink, startPanel };
  if (typeof module !== "undefined") {
    globalThis.isSiteEnabled ??= require("./sites.js").isSiteEnabled;
    globalThis.StashProfileLink ??= require("./profile-link.js");
    module.exports = globalThis.StashPanel;
  }
})();
