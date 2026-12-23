const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const source = fs.readFileSync(path.join(__dirname, "../../extension/background.js"), "utf8");

const StashApi = require("../../extension/lib/api.js");
const StashProfileLink = require("../../extension/lib/profile-link.js");
const StashYouTubeOptions = require("../../extension/lib/youtube-options.js");
const StashWatchNotify = require("../../extension/lib/watch-notify.js");

// Runs background.js against a stand-in browser and returns the listeners it registered.
// `storage` survives between loads, like the real one when the worker restarts.
function load({ refuse = false, URL = globalThis.URL, storage = {}, fetch = async () => { throw new Error("offline"); } } = {}) {
  const listeners = {};
  const calls = { options: 0, submitted: [], wants: [], menus: [], saved: [], shown: [], cleared: [], tabs: [], alarms: [], fetched: [] };
  const event = (name) => ({ addListener: (listener) => (listeners[name] = listener) });
  const chrome = {
    i18n: { getUILanguage: () => "tr", getMessage: (key, subs) => (subs ? `${key}:${subs.join(",")}` : key) },
    runtime: { onMessage: event("message"), onInstalled: event("installed"), onStartup: event("startup"), openOptionsPage: () => calls.options++ },
    contextMenus: { onClicked: event("menu"), create: (item) => calls.menus.push(item) },
    action: { onClicked: event("icon") },
    alarms: { onAlarm: event("alarm"), create: (name, info) => calls.alarms.push([name, info]), clear() {}, get: async () => undefined },
    storage: {
      onChanged: event("storage"),
      local: {
        get: async (keys) => Object.fromEntries([keys].flat().filter((k) => k in storage).map((k) => [k, structuredClone(storage[k])])),
        set: async (values) => Object.assign(storage, structuredClone(values)),
        remove: async (key) => delete storage[key],
      },
    },
    notifications: {
      create: (id, options) => calls.shown.push(typeof id === "string" ? { id, ...options } : { ...id }),
      clear: (id) => calls.cleared.push(id),
      onClicked: event("notification"),
    },
    tabs: { create: (info) => calls.tabs.push(info.url), sendMessage: () => Promise.resolve() },
    downloads: {},
  };
  const recordingFetch = async (url, init = {}) => {
    calls.fetched.push([init.method || "GET", url]);
    return fetch(url, init);
  };
  let deps = null;
  const StashTracker = {
    createTracker: (given) => {
      deps = given;
      return {
        submit: async (url, tabId, want) => {
          calls.submitted.push(url);
          calls.wants.push(want?.format ?? null);
          return !refuse;
        },
        saveHere: (...args) => calls.saved.push(args),
        pollOnce: async () => 0,
      };
    },
  };
  vm.runInNewContext(source, {
    chrome, StashTracker, StashApi, StashProfileLink, StashWatchNotify, StashYouTubeOptions,
    URL, setTimeout, clearTimeout, AbortSignal, fetch: recordingFetch,
  });
  return { listeners, calls, deps, chrome, storage };
}

const json = (body, status = 200) => ({ ok: status < 400, status, json: async () => body });
const SETTINGS = { settings: { serverUrl: "https://srv", apiKey: "" } };
const nowIso = () => new Date().toISOString();
const watchBody = (profiles = [], cookies = { instagram: false, x: true, tiktok: false }) => ({ enabled: true, channels: [], cookies, profiles });
const settle = () => new Promise((resolve) => setTimeout(resolve, 0));
const ask = (listeners, message) =>
  new Promise((resolve) => {
    // Cloned into this realm: objects made inside the vm context have other prototypes.
    const keep = listeners.message(message, { tab: { id: 1 } }, (answer) => resolve(structuredClone(answer)));
    assert.equal(keep, true, "keeps the channel open for the answer");
  });

test("the toolbar icon opens the watch list popup, not the settings", () => {
  const { listeners } = load();
  assert.equal(listeners.icon, undefined);
});

test("first watch poll shows nothing and stores the cursor", async () => {
  const { listeners, calls, storage } = load({
    storage: { ...SETTINGS },
    fetch: async () => json({ last_id: 41, notifications: [] }),
  });
  await listeners.alarm({ name: "stashnode-watch" });
  await settle();
  assert.deepEqual(calls.fetched, [["GET", "https://srv/watch/notifications"]]);
  assert.deepEqual(calls.shown, []);
  assert.deepEqual(storage.watchCursor, { server: "https://srv", id: 41 });
});

test("new watch notifications are shown and their links kept", async () => {
  const notifications = [1, 2].map((n) => ({ title: `t${n}`, body: `b${n}`, click_url: `https://e/${n}`, image_url: null, first_seen_at: nowIso() }));
  const { listeners, calls, storage } = load({
    storage: { ...SETTINGS, watchCursor: { server: "https://srv", id: 41 } },
    fetch: async () => json({ last_id: 43, notifications }),
  });
  await listeners.alarm({ name: "stashnode-watch" });
  await settle();
  assert.deepEqual(calls.fetched, [["GET", "https://srv/watch/notifications?after=41"]]);
  assert.deepEqual(calls.shown.map((n) => [n.title, n.message, n.iconUrl]), [["t1", "b1", "icons/128.png"], ["t2", "b2", "icons/128.png"]]);
  assert.deepEqual(Object.values(storage.watchLinks), ["https://e/1", "https://e/2"]);
  assert.deepEqual(storage.watchCursor, { server: "https://srv", id: 43 });
});

test("more than five notifications end with a count that opens the web page", async () => {
  const notifications = [1, 2, 3, 4, 5, 6, 7].map((n) => ({ title: `t${n}`, body: `b${n}`, click_url: `https://e/${n}`, image_url: null, first_seen_at: nowIso() }));
  const { listeners, calls, storage } = load({
    storage: { ...SETTINGS, watchCursor: { server: "https://srv", id: 1 } },
    fetch: async () => json({ last_id: 8, notifications }),
  });
  await listeners.alarm({ name: "stashnode-watch" });
  await settle();
  assert.equal(calls.shown.length, 5);
  assert.equal(calls.shown[4].message, "watchMore:3");
  assert.equal(storage.watchLinks[calls.shown[4].id], "https://srv/");
});

test("clicking a watch notification opens its link after a restart", async () => {
  const storage = { ...SETTINGS, watchCursor: { server: "https://srv", id: 1 } };
  const first = load({
    storage,
    fetch: async () => json({ last_id: 2, notifications: [{ title: "t", body: "b", click_url: "https://e/9", image_url: null, first_seen_at: nowIso() }] }),
  });
  await first.listeners.alarm({ name: "stashnode-watch" });
  await settle();
  const id = first.calls.shown[0].id;
  const second = load({ storage });
  await second.listeners.notification(id);
  await settle();
  assert.deepEqual(second.calls.tabs, ["https://e/9"]);
  assert.deepEqual(second.calls.cleared, [id]);
});

test("a failed watch poll keeps the cursor", async () => {
  for (const fetch of [async () => json({ detail: "x" }, 500), async () => { throw new Error("down"); }]) {
    const { listeners, calls, storage } = load({ storage: { ...SETTINGS, watchCursor: { server: "https://srv", id: 7 } }, fetch });
    await listeners.alarm({ name: "stashnode-watch" });
    await settle();
    assert.deepEqual(storage.watchCursor, { server: "https://srv", id: 7 });
    assert.deepEqual(calls.shown, []);
  }
});

test("no polling when desktop notifications are off", async () => {
  const { listeners, calls } = load({ storage: { ...SETTINGS, watchNotify: false }, fetch: async () => json({ last_id: 1, notifications: [] }) });
  await listeners.alarm({ name: "stashnode-watch" });
  await settle();
  assert.deepEqual(calls.fetched, []);
});

test("watch-status matches a profile written differently", async () => {
  const { listeners } = load({
    storage: { ...SETTINGS },
    fetch: async () => json(watchBody([{ id: 3, platform: "x", username: "mehmet" }])),
  });
  assert.deepEqual(await ask(listeners, { type: "watch-status", url: "https://twitter.com/Mehmet" }), { visible: true, watched: true, note: null });
});

test("watch-status is hidden off profiles, without a server, or when it does not answer", async () => {
  const offline = load({ storage: { ...SETTINGS } });
  const hidden = { visible: false, watched: false, note: null };
  assert.deepEqual(await ask(offline.listeners, { type: "watch-status", url: "https://x.com/mehmet" }), hidden);
  const noServer = load({ fetch: async () => json(watchBody()) });
  assert.deepEqual(await ask(noServer.listeners, { type: "watch-status", url: "https://x.com/mehmet" }), hidden);
  const online = load({ storage: { ...SETTINGS }, fetch: async () => json(watchBody()) });
  assert.deepEqual(await ask(online.listeners, { type: "watch-status", url: "https://x.com/mehmet/status/1" }), hidden);
});

test("only instagram without a watch cookie carries a note", async () => {
  const { listeners } = load({ storage: { ...SETTINGS }, fetch: async () => json(watchBody([], { instagram: false, x: false, tiktok: false })) });
  assert.equal((await ask(listeners, { type: "watch-status", url: "https://www.instagram.com/ayse/" })).note, "noteStories");
  assert.equal((await ask(listeners, { type: "watch-status", url: "https://x.com/m" })).note, null);
  assert.equal((await ask(listeners, { type: "watch-status", url: "https://www.tiktok.com/@z" })).note, null);
});

test("the button follows the server's platform switches", async () => {
  const platforms = { instagram: true, x: false, tiktok: true, youtube: true };
  const visible = async (body, url) => {
    const { listeners } = load({ storage: { ...SETTINGS, sites: { tiktok: false } }, fetch: async () => json(body) });
    return (await ask(listeners, { type: "watch-status", url })).visible;
  };
  const now = { ...watchBody(), platforms };
  assert.equal(await visible(now, "https://x.com/m"), false);
  assert.equal(await visible(now, "https://www.tiktok.com/@z"), true);
  assert.equal(await visible(now, "https://www.youtube.com/@nasa/videos"), true);
  // A server from before the switches: everything it could watch, which YouTube was not.
  assert.equal(await visible(watchBody(), "https://x.com/m"), true);
  assert.equal(await visible(watchBody(), "https://www.youtube.com/@nasa"), false);
});

test("watch-toggle adds and removes", async () => {
  let profiles = [];
  const fetch = async (url, init = {}) => {
    if (url === "https://srv/watch/profiles" && init.method === "POST") {
      assert.deepEqual(JSON.parse(init.body), { url: "https://www.tiktok.com/@zeynep" });
      profiles = [{ id: 5, platform: "tiktok", username: "zeynep" }];
      return json(profiles[0], 201);
    }
    if (url === "https://srv/watch/profiles/5" && init.method === "DELETE") {
      profiles = [];
      return json({ deleted: true });
    }
    return json(watchBody(profiles));
  };
  const { listeners, calls } = load({ storage: { ...SETTINGS }, fetch });
  const url = "https://www.tiktok.com/@zeynep";
  assert.equal((await ask(listeners, { type: "watch-status", url })).watched, false);
  assert.equal((await ask(listeners, { type: "watch-toggle", url })).watched, true);
  assert.equal((await ask(listeners, { type: "watch-status", url })).watched, true);
  assert.equal((await ask(listeners, { type: "watch-toggle", url })).watched, false);
  assert.ok(calls.fetched.some(([method]) => method === "DELETE"));
});

test("a failed toggle answers with the error and notifies", async () => {
  const fetch = async (url, init = {}) => (init.method === "POST" ? json({ detail: "Geçersiz veya eksik API anahtarı." }, 401) : json(watchBody()));
  const { listeners, calls } = load({ storage: { ...SETTINGS }, fetch });
  const answer = await ask(listeners, { type: "watch-toggle", url: "https://x.com/m" });
  assert.equal(answer.error, "Geçersiz veya eksik API anahtarı.");
  assert.ok(calls.shown.some((n) => n.message.includes("errWatch")));
});

test("the watch alarm is set when the extension is installed", async () => {
  const { listeners, calls } = load({ storage: { ...SETTINGS }, fetch: async () => json({ last_id: 0, notifications: [] }) });
  await listeners.installed({});
  await settle();
  assert.ok(calls.alarms.some(([name, info]) => name === "stashnode-watch" && info.periodInMinutes === 5));
});

test("the right-click menu still downloads", async () => {
  const { listeners, calls } = load();
  await listeners.menu({ pageUrl: "https://x.com/home" }, { id: 1 });
  assert.deepEqual(calls.submitted, ["https://x.com/home"]);
});

// Saying "saved" makes the server delete its copy, so only a completed download may say it.
test("only a download seen to complete counts as saved", async () => {
  const outcome = async (items) => {
    const { deps, chrome } = load();
    chrome.downloads.download = async () => 1;
    chrome.downloads.search = async () => items;
    return deps.download({ url: "u", filename: "f", headers: {} });
  };
  assert.equal(await outcome([{ state: "complete" }]), true);
  assert.equal(await outcome([]), false); // erased from the list, e.g. taken over by another extension
});

test("files a page found are saved here, not sent to the server", async () => {
  const { listeners, calls } = load();
  const files = [{ url: "https://scontent.cdninstagram.com/a.mp4", name: "a.mp4" }];
  await listeners.message({ type: "save", url: "https://www.instagram.com/stories/ana/1/", want: null, files }, { tab: { id: 4 } });
  assert.deepEqual(calls.saved, [["https://www.instagram.com/stories/ana/1/", 4, null, files, undefined]]);
  assert.deepEqual(calls.submitted, []);
});

test("a startup poll and an alarm poll at the same moment show each notification once", async () => {
  const notifications = [1, 2].map((n) => ({ title: `t${n}`, body: `b${n}`, click_url: `https://e/${n}`, image_url: null, first_seen_at: nowIso() }));
  const slow = () => new Promise((resolve) => setTimeout(() => resolve(json({ last_id: 43, notifications })), 30));
  const { listeners, calls } = load({ storage: { ...SETTINGS, watchCursor: { server: "https://srv", id: 41 } }, fetch: slow });
  await Promise.all([listeners.startup(), listeners.alarm({ name: "stashnode-watch" })]);
  await new Promise((resolve) => setTimeout(resolve, 80));
  assert.equal(calls.fetched.filter(([, url]) => url.includes("notifications")).length, 1);
  assert.deepEqual(calls.shown.map((n) => n.title), ["t1", "t2"]);
});

test("a toggle from a stale label changes nothing and answers the real state", async () => {
  const fetch = async (url, init = {}) => {
    assert.ok(!init.method || init.method === "GET", `no ${init.method}`);
    return json(watchBody([]));
  };
  const { listeners, calls, storage } = load({ storage: { ...SETTINGS }, fetch });
  const answer = await ask(listeners, { type: "watch-toggle", url: "https://x.com/m", watched: true });
  assert.deepEqual(answer, { visible: true, watched: false, note: null });
  assert.ok(calls.fetched.every(([method]) => method === "GET"));
  assert.equal(storage.watchChanged, undefined);
});

test("a real toggle tells other tabs, and a change from the popup drops the cache", async () => {
  let profiles = [];
  const fetch = async (url, init = {}) => {
    if (init.method === "POST") {
      profiles = [{ id: 5, platform: "x", username: "m" }];
      return json(profiles[0], 201);
    }
    return json(watchBody(profiles));
  };
  const { listeners, calls, storage } = load({ storage: { ...SETTINGS }, fetch });
  await ask(listeners, { type: "watch-toggle", url: "https://x.com/m", watched: false });
  assert.equal(typeof storage.watchChanged, "number");
  // The popup removed it behind the cache's back.
  profiles = [];
  const before = calls.fetched.length;
  listeners.storage({ watchChanged: { newValue: Date.now() } }, "local");
  assert.equal((await ask(listeners, { type: "watch-status", url: "https://x.com/m" })).watched, false);
  assert.equal(calls.fetched.length, before + 1);
});

const VIDEO = "https://www.youtube.com/watch?v=dQw4w9WgXcQ";
const YOUTUBE = { youtube: { quality: "320", subtitles: true, language: "tr", cover: true } };

test("the youtube button also saves what the settings add", async () => {
  const { listeners, calls } = load({ storage: structuredClone(YOUTUBE) });
  await listeners.message({ type: "download", url: VIDEO, want: { format: "mp3:320" } }, { tab: { id: 1 } });
  await settle();
  assert.deepEqual(calls.wants, ["mp3:320", "subtitles:tr", "thumbnail"]);
});

test("a cover picked on the button is saved alone", async () => {
  const { listeners, calls } = load({ storage: structuredClone(YOUTUBE) });
  await listeners.message({ type: "download", url: VIDEO, want: { format: "thumbnail" } }, { tab: { id: 1 } });
  await settle();
  assert.deepEqual(calls.wants, ["thumbnail"]);
});

test("a video picked on the button brings what the settings add", async () => {
  const { listeners, calls } = load({ storage: structuredClone(YOUTUBE) });
  await listeners.message({ type: "download", url: VIDEO, want: null }, { tab: { id: 1 } });
  await settle();
  assert.deepEqual(calls.wants, [null, "subtitles:tr", "thumbnail"]);
});

test("nothing more is asked for when the first download is refused", async () => {
  const { listeners, calls } = load({ refuse: true, storage: structuredClone(YOUTUBE) });
  await listeners.menu({ menuItemId: "stashnode", pageUrl: VIDEO }, { id: 1 });
  assert.deepEqual(calls.wants, [null]);
});

test("other sites do not follow the youtube settings", async () => {
  const { listeners, calls } = load({ storage: structuredClone(YOUTUBE) });
  await listeners.menu({ menuItemId: "stashnode", pageUrl: "https://x.com/nasa/status/1" }, { id: 1 });
  assert.deepEqual(calls.wants, [null]);
});

test("the right-click menu saves one thing of a youtube video", async () => {
  const { listeners, calls } = load({ storage: { youtube: { language: "de" } } });
  await listeners.installed({});
  const extra = calls.menus.filter((item) => item.id !== "stashnode");
  assert.deepEqual(extra.map((item) => item.id), ["youtube-mp3", "youtube-subtitles", "youtube-thumbnail"]);
  for (const item of extra) assert.deepEqual([...item.documentUrlPatterns], ["https://www.youtube.com/*"]);
  for (const item of extra) await listeners.menu({ menuItemId: item.id, linkUrl: VIDEO }, { id: 1 });
  assert.deepEqual(calls.wants, ["mp3:192", "subtitles:de", "thumbnail"]);
});

// Firefox refuses data: addresses in downloads; Chromium's worker cannot make blob: ones.
test("a captured scene is saved in both browsers", async () => {
  const saved = async (URL) => {
    const { deps, chrome } = load({ URL, fetch: async () => ({ blob: async () => "blob" }) });
    const used = [];
    chrome.downloads.download = async (item) => used.push(item.url);
    chrome.downloads.search = async () => [{ state: "complete" }];
    await deps.download({ url: "data:image/png;base64,AA", filename: "f", headers: {} });
    return used;
  };
  assert.deepEqual(await saved({}), ["data:image/png;base64,AA"]);
  const freed = [];
  assert.deepEqual(await saved({ createObjectURL: (blob) => `blob:${blob}`, revokeObjectURL: (url) => freed.push(url) }), ["blob:blob"]);
  assert.deepEqual(freed, ["blob:blob"]);
});
