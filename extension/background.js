// Background: the only part of the extension that talks to the server. A service worker in
// Chromium; Firefox runs the files listed in the manifest as a page instead.
if (typeof importScripts === "function") {
  importScripts("lib/api.js", "lib/tracker.js", "lib/youtube-options.js", "lib/watch-notify.js");
}

const ALARM = "stashnode-poll";
const WATCH_ALARM = "stashnode-watch";
const WATCH_LINKS_KEPT = 50;
// One thing of a YouTube video, whatever the settings save.
const YOUTUBE_MENU = { mp3: "menuMp3", subtitles: "menuSubtitles", thumbnail: "menuCover" };
const t = (key) => chrome.i18n.getMessage(key);

function notify(message) {
  chrome.notifications.create({ type: "basic", iconUrl: "icons/128.png", title: "StashNode", message });
}

const store = {
  async get() {
    const { settings = { serverUrl: "", apiKey: "" }, pending = {} } = await chrome.storage.local.get([
      "settings",
      "pending",
    ]);
    return { settings, pending };
  },
  setPending: (pending) => chrome.storage.local.set({ pending }),
};

// Resolves once the file is on disk. downloads.download() alone succeeds even when the
// server then refuses the file; asking repeatedly also keeps the worker awake.
// Answers true only for a download seen to complete: the server then deletes its copy. False
// when it was cancelled, here or in the browser's own window, or vanished from the list.
async function download({ url, filename, headers }, onProgress, onStart) {
  // Firefox refuses data: addresses here; Chromium's worker cannot make blob: ones.
  const blob = url.startsWith("data:") && URL.createObjectURL ? await (await fetch(url)).blob() : null;
  const source = blob ? URL.createObjectURL(blob) : url;
  try {
    return await downloadFrom(source, { filename, headers }, onProgress, onStart);
  } finally {
    if (blob) URL.revokeObjectURL(source);
  }
}

async function downloadFrom(url, { filename, headers }, onProgress, onStart) {
  const id = await chrome.downloads.download({
    url,
    filename,
    conflictAction: "uniquify",
    headers: Object.entries(headers).map(([name, value]) => ({ name, value })),
  });
  onStart?.(id);
  for (;;) {
    const [item] = await chrome.downloads.search({ id });
    if (!item) return false;
    if (item.state === "complete") return true;
    if (item.error === "USER_CANCELED") return false;
    if (item.state === "interrupted") throw new Error(item.error);
    // totalBytes is -1 or 0 while the size is unknown.
    onProgress?.(item.totalBytes > 0 ? Math.floor((item.bytesReceived / item.totalBytes) * 100) : null);
    await new Promise((resolve) => setTimeout(resolve, 500));
  }
}

// A download that has just ended can no longer be paused or cancelled; that is fine.
const transfer = Object.fromEntries(
  ["pause", "resume", "cancel"].map((action) => [action, (id) => chrome.downloads[action](id).catch(() => {})]),
);

function report({ url, tabId, want, state, errorKey, detail, progress }) {
  if (tabId != null) chrome.tabs.sendMessage(tabId, { type: "state", url, want, state, progress }).catch(() => {});
  if (state === "error") notify(detail ? `${t(errorKey)}\n${detail}` : t(errorKey));
  if (errorKey === "errNoSettings") chrome.runtime.openOptionsPage();
}

const tracker = StashTracker.createTracker({
  fetch: (url, init) => fetch(url, { ...init, signal: AbortSignal.timeout(15000) }),
  store,
  download,
  transfer,
  report,
  now: () => Date.now(),
});

let timer = null;

// Poll every second while awake; the alarm wakes the worker if the browser stops it.
async function poll() {
  clearTimeout(timer);
  const left = await tracker.pollOnce();
  if (left) {
    chrome.alarms.create(ALARM, { periodInMinutes: 0.5 });
    clearTimeout(timer);
    timer = setTimeout(poll, 1000);
  } else {
    chrome.alarms.clear(ALARM);
  }
}

async function youtubeOptions() {
  const { youtube } = await chrome.storage.local.get("youtube");
  return StashYouTubeOptions.readOptions(youtube, chrome.i18n.getUILanguage());
}

// A download as the settings say: a YouTube video can bring its subtitles and cover along.
// `want` is what was picked on the page's button; the right-click menu names nothing.
async function submitAsSet(url, tabId, want = null) {
  if (!url || !StashYouTubeOptions.isYouTube(url)) return submit(url, tabId, [want]);
  return submit(url, tabId, StashYouTubeOptions.wantsFor(await youtubeOptions(), want));
}

async function submit(url, tabId, wants) {
  if (!url) return;
  // The rest is not asked for when one is refused, or the same error would come up each time.
  for (const want of wants) if (!(await tracker.submit(url, tabId, want ?? undefined))) break;
  // Set before polling: a hanging request must not leave the job without a wake-up.
  chrome.alarms.create(ALARM, { periodInMinutes: 0.5 });
  await poll();
}

// Profile watch. Only the StashNode server is asked: never Instagram, X or TikTok themselves,
// whose sessions in this browser must not be used by anything automatic.
let watchCounter = 0;

async function watchFetch(settings, path) {
  const response = await fetch(`${settings.serverUrl}${path}`, {
    headers: StashApi.authHeaders(settings.apiKey),
    signal: AbortSignal.timeout(15000),
  });
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response.json();
}

async function pollWatch() {
  const { settings, watchNotify, watchCursor, watchLinks = {} } = await chrome.storage.local.get([
    "settings",
    "watchNotify",
    "watchCursor",
    "watchLinks",
  ]);
  if (watchNotify === false || !settings?.serverUrl) return;
  const cursor = StashWatchNotify.cursorFor(watchCursor, settings.serverUrl);
  let body;
  try {
    body = await watchFetch(settings, StashWatchNotify.feedPath(cursor));
  } catch {
    return; // tried again next time; the cursor stays
  }
  const picked = StashWatchNotify.pickNotifications(cursor, body, Date.now());
  const links = { ...watchLinks };
  const show = (title, message, url) => {
    const id = `stashnode-watch-${Date.now()}-${watchCounter++}`;
    chrome.notifications.create(id, { type: "basic", iconUrl: "icons/128.png", title, message });
    links[id] = url;
  };
  for (const item of picked.show) show(item.title, item.body, item.click_url || `${settings.serverUrl}/`);
  if (picked.more > 0) show("StashNode", chrome.i18n.getMessage("watchMore", [String(picked.more)]), `${settings.serverUrl}/`);
  const kept = Object.fromEntries(Object.entries(links).slice(-WATCH_LINKS_KEPT));
  await chrome.storage.local.set({ watchCursor: { server: settings.serverUrl, id: picked.cursor }, watchLinks: kept });
}

// The startup poll and an overdue alarm can fire together: one poll at a time, or both would
// read the same cursor and show everything twice.
let watchPolling = null;
const pollWatchOnce = () => (watchPolling ??= pollWatch().finally(() => (watchPolling = null)));

// Creating an alarm again restarts its period: only make it when it is missing.
async function ensureWatchAlarm() {
  if (!(await chrome.alarms.get(WATCH_ALARM))) {
    chrome.alarms.create(WATCH_ALARM, { periodInMinutes: StashWatchNotify.POLL_MINUTES });
  }
}

chrome.notifications.onClicked.addListener(async (id) => {
  const { watchLinks = {} } = await chrome.storage.local.get("watchLinks");
  if (!watchLinks[id]) return;
  chrome.tabs.create({ url: watchLinks[id] });
  chrome.notifications.clear(id);
});

chrome.runtime.onMessage.addListener((message, sender) => {
  if (message?.type === "download") submitAsSet(message.url, sender.tab?.id, message.want);
  // Files the page found itself (Instagram stories): saved here, the server is not involved.
  if (message?.type === "save") {
    tracker.saveHere(message.url, sender.tab?.id, message.want, message.files, message.detail);
  }
  if (message?.type === "control") {
    tracker.control(message.url, sender.tab?.id, message.want, message.action).then(poll);
  }
});

chrome.runtime.onInstalled.addListener(async () => {
  chrome.contextMenus.create({ id: "stashnode", title: t("menuDownload"), contexts: ["link", "page"] });
  for (const [kind, title] of Object.entries(YOUTUBE_MENU)) {
    chrome.contextMenus.create({
      id: `youtube-${kind}`,
      title: t(title),
      contexts: ["link", "page"],
      documentUrlPatterns: ["https://www.youtube.com/*"],
    });
  }
  await ensureWatchAlarm();
  await pollWatchOnce();
});

chrome.contextMenus.onClicked.addListener(async (info, tab) => {
  const url = info.linkUrl || info.pageUrl;
  const kind = /^youtube-(.+)$/.exec(info.menuItemId)?.[1];
  if (!kind) return submitAsSet(url, tab?.id);
  return submit(url, tab?.id, [StashYouTubeOptions.wantFor(kind, await youtubeOptions())]);
});

chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === ALARM) return poll();
  if (alarm.name === WATCH_ALARM) return pollWatchOnce();
});

chrome.runtime.onStartup.addListener(async () => {
  poll();
  await ensureWatchAlarm();
  await pollWatchOnce();
});

poll();
ensureWatchAlarm();
