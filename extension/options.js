const t = (key) => chrome.i18n.getMessage(key);
const server = document.getElementById("server");
const key = document.getElementById("key");
function say(text) {
  document.getElementById("status").textContent = text;
}

for (const element of document.querySelectorAll("[data-i18n]")) element.textContent = t(element.dataset.i18n);

chrome.storage.local.get("settings").then(({ settings }) => {
  server.value = settings?.serverUrl || "";
  key.value = settings?.apiKey || "";
});

// One switch per site, saved the moment it is flipped.
chrome.storage.local.get("sites").then(({ sites = {} }) => {
  for (const site of STASH_SITES) {
    const row = document.createElement("label");
    const toggle = document.createElement("input");
    toggle.type = "checkbox";
    toggle.setAttribute("role", "switch");
    toggle.checked = isSiteEnabled(sites, site.id);
    toggle.addEventListener("change", () => {
      sites[site.id] = toggle.checked;
      chrome.storage.local.set({ sites });
    });
    row.append(site.name, toggle);
    document.getElementById("sites").append(row);
  }
});

// Desktop notifications for profile watch. Switching them back on starts from now: what came
// in while they were off is not shown.
const watchNotify = document.getElementById("watchNotify");
chrome.storage.local.get("watchNotify").then((stored) => {
  watchNotify.checked = stored.watchNotify !== false;
});
watchNotify.addEventListener("change", async () => {
  await chrome.storage.local.set({ watchNotify: watchNotify.checked });
  if (watchNotify.checked) await chrome.storage.local.remove("watchCursor");
});

// Asks for access to this one server (must run inside a click), then saves.
async function save() {
  const serverUrl = StashApi.normalizeServerUrl(server.value);
  if (!serverUrl) return say(t("optBadAddress"));
  const granted = await chrome.permissions.request({ origins: [StashApi.originPattern(serverUrl)] });
  if (!granted) return say(t("optNoPermission"));
  const settings = { serverUrl, apiKey: key.value.trim() };
  await chrome.storage.local.set({ settings });
  say(t("optSaved"));
  return settings;
}

document.getElementById("form").addEventListener("submit", (event) => {
  event.preventDefault();
  save();
});

document.getElementById("test").addEventListener("click", async () => {
  const settings = await save();
  if (!settings) return;
  say(t("optTesting"));
  try {
    const health = await fetch(`${settings.serverUrl}/health`).then((r) => r.json());
    if (health.app !== "StashNode") return say(t("errUnreachable"));
    const jobs = await fetch(`${settings.serverUrl}/jobs?limit=1`, { headers: StashApi.authHeaders(settings.apiKey) });
    if (jobs.status === 401) return say(t("errAuth"));
    say(`${t("optOk")} v${health.version}`);
  } catch {
    say(t("errUnreachable"));
  }
});

// The accounts on the server's watch list, the same list as the toolbar popup.
StashWatchList.startWatchList(document.getElementById("watchList"));
