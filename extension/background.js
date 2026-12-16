// Background: the only part of the extension that talks to the server. A service worker in
// Chromium; Firefox runs the files listed in the manifest as a page instead.
if (typeof importScripts === "function") importScripts("lib/api.js", "lib/tracker.js");

const ALARM = "stashnode-poll";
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

async function submit(url, tabId, want) {
  if (!url) return;
  await tracker.submit(url, tabId, want);
  // Set before polling: a hanging request must not leave the job without a wake-up.
  chrome.alarms.create(ALARM, { periodInMinutes: 0.5 });
  await poll();
}

chrome.runtime.onMessage.addListener((message, sender) => {
  if (message?.type === "download") submit(message.url, sender.tab?.id, message.want);
  // Files the page found itself (Instagram stories): saved here, the server is not involved.
  if (message?.type === "save") {
    tracker.saveHere(message.url, sender.tab?.id, message.want, message.files, message.detail);
  }
  if (message?.type === "control") {
    tracker.control(message.url, sender.tab?.id, message.want, message.action).then(poll);
  }
});

chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.create({ id: "stashnode", title: t("menuDownload"), contexts: ["link", "page"] });
});

chrome.contextMenus.onClicked.addListener((info, tab) => submit(info.linkUrl || info.pageUrl, tab?.id));

chrome.action.onClicked.addListener(() => chrome.runtime.openOptionsPage());

chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === ALARM) poll();
});

chrome.runtime.onStartup.addListener(() => poll());

poll();
