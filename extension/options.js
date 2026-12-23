const t = (key) => chrome.i18n.getMessage(key);
const server = document.getElementById("server");
const key = document.getElementById("key");
function say(text) {
  document.getElementById("status").textContent = text;
}

for (const element of document.querySelectorAll("[data-i18n]")) element.textContent = t(element.dataset.i18n);
document.documentElement.lang = chrome.i18n.getUILanguage();

chrome.storage.local.get("settings").then(({ settings }) => {
  server.value = settings?.serverUrl || "";
  key.value = settings?.apiKey || "";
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

// What the download button saves from YouTube. Open YouTube tabs follow at once.
const yt = (name) => document.getElementById(`yt${name}`);
const languageNames = new Intl.DisplayNames([chrome.i18n.getUILanguage()], { type: "language" });
yt("Quality").append(...StashYouTubeOptions.QUALITIES.map((quality) => new Option(`${quality} kbps`, quality)));
yt("Language").append(...StashYouTubeOptions.LANGUAGES.map((language) => new Option(languageNames.of(language), language)));

function drawYouTube(stored) {
  const options = StashYouTubeOptions.readOptions(stored, chrome.i18n.getUILanguage());
  yt("Save").value = options.save;
  yt("Quality").value = options.quality;
  yt("Subtitles").checked = options.subtitles;
  yt("Language").value = options.language;
  yt("Cover").checked = options.cover;
  yt("Scene").checked = options.scene;
  yt("QualityRow").hidden = options.save !== "mp3";
  yt("LanguageRow").hidden = !options.subtitles;
}
chrome.storage.local.get("youtube").then(({ youtube }) => drawYouTube(youtube));
document.getElementById("downloadMore").addEventListener("change", () => {
  const youtube = {
    save: yt("Save").value,
    quality: yt("Quality").value,
    subtitles: yt("Subtitles").checked,
    language: yt("Language").value,
    cover: yt("Cover").checked,
    scene: yt("Scene").checked,
  };
  drawYouTube(youtube);
  return chrome.storage.local.set({ youtube });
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

// The Download and Watch pages, the same as in the toolbar popup. What a YouTube
// download saves is part of the Download page, the notification settings of the Watch page.
StashPanel.startPanel(document.getElementById("panel"), {
  download: [document.getElementById("downloadMore")],
  watch: [document.getElementById("watchMore")],
});
StashNotifySettings.startNotifySettings();
