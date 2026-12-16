const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const source = fs.readFileSync(path.join(__dirname, "../../extension/background.js"), "utf8");

// Runs background.js against a stand-in browser and returns the listeners it registered.
function load() {
  const listeners = {};
  const calls = { options: 0, submitted: [], saved: [] };
  const event = (name) => ({ addListener: (listener) => (listeners[name] = listener) });
  const chrome = {
    i18n: { getMessage: (key) => key },
    runtime: { onMessage: event("message"), onInstalled: event("installed"), onStartup: event("startup"), openOptionsPage: () => calls.options++ },
    contextMenus: { onClicked: event("menu"), create() {} },
    action: { onClicked: event("icon") },
    alarms: { onAlarm: event("alarm"), create() {}, clear() {} },
    storage: { local: {} },
    downloads: {},
  };
  let deps = null;
  const StashTracker = {
    createTracker: (given) => {
      deps = given;
      return {
        submit: async (url) => calls.submitted.push(url),
        saveHere: (...args) => calls.saved.push(args),
        pollOnce: async () => 0,
      };
    },
  };
  vm.runInNewContext(source, { chrome, StashTracker, setTimeout, clearTimeout });
  return { listeners, calls, deps, chrome };
}

test("clicking the toolbar icon opens the settings and downloads nothing", async () => {
  const { listeners, calls } = load();
  await listeners.icon({ id: 1, url: "https://x.com/home" });
  assert.equal(calls.options, 1);
  assert.deepEqual(calls.submitted, []);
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
