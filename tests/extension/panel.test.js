const test = require("node:test");
const assert = require("node:assert/strict");
const { panelView, flipSwitch } = require("../../extension/lib/panel.js");

const settings = { serverUrl: "https://srv", apiKey: "" };
const platforms = { instagram: true, x: false, tiktok: true, youtube: true };
const names = (rows) => rows.map((row) => row.name);

test("the download tab comes first, and an unknown one falls back to it", () => {
  assert.equal(panelView({}).tab, "download");
  assert.equal(panelView({ tab: "eski" }).tab, "download");
  assert.equal(panelView({ tab: "watch" }).tab, "watch");
});

test("every site can be switched for downloads, on until switched off", () => {
  const { download } = panelView({ sites: { x: false } });
  assert.deepEqual(names(download).sort(), ["Facebook", "Instagram", "TikTok", "X", "YouTube"]);
  assert.deepEqual(download.filter((row) => !row.on).map((row) => row.id), ["x"]);
});

test("the watch switches show the server's state", () => {
  const { watch } = panelView({ settings, platforms });
  assert.deepEqual(watch, [
    { id: "instagram", name: "Instagram", on: true },
    { id: "x", name: "X", on: false },
    { id: "tiktok", name: "TikTok", on: true },
    { id: "youtube", name: "YouTube", on: true },
  ]);
});

test("no watch switches without a server or with one that has none", () => {
  assert.equal(panelView({ settings: {}, platforms }).watch, null);
  assert.equal(panelView({ settings: undefined, platforms }).watch, null);
  assert.equal(panelView({ settings, platforms: undefined }).watch, null);
});

test("a switch the server did not take goes back and says why", async () => {
  const toggle = { checked: false, disabled: false };
  const said = [];
  const done = await flipSwitch(toggle, async (on) => {
    assert.deepEqual([on, toggle.disabled], [false, true]);
    throw new Error("errUnreachable");
  }, (text) => said.push(text));
  assert.equal(done, false);
  assert.deepEqual(toggle, { checked: true, disabled: false });
  assert.deepEqual(said, ["", "errUnreachable"]);
});

test("a switch the server took stays", async () => {
  const toggle = { checked: false, disabled: false };
  const said = [];
  assert.equal(await flipSwitch(toggle, async () => {}, (text) => said.push(text)), true);
  assert.deepEqual(toggle, { checked: false, disabled: false });
  assert.deepEqual(said, [""]);
});
