const test = require("node:test");
const assert = require("node:assert/strict");
const { panelView, pageAccount, flipSwitch, addLink } = require("../../extension/lib/panel.js");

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

const box = (value) => ({ value, readOnly: false });
const t = (key) => key;

test("a pasted profile link is sent as it is and the box is emptied", async () => {
  const input = box("  https://x.com/ORNEK?s=20 ");
  const said = [];
  const done = await addLink(input, async (url) => {
    assert.deepEqual([url, input.readOnly], ["https://x.com/ORNEK?s=20", true]);
    return { username: "ornek", display_name: "@ornek" };
  }, (...args) => said.push(args), t);
  assert.equal(done, true);
  assert.deepEqual(input, { value: "", readOnly: false });
  assert.deepEqual(said, [["", true], ["watchAdded: @ornek", true]]);
});

test("a link that is no profile never reaches the server", async () => {
  for (const text of ["https://x.com/ornek/status/1", "https://example.com/ornek", "merhaba"]) {
    const input = box(text);
    const said = [];
    assert.equal(await addLink(input, () => assert.fail("sent"), (...args) => said.push(args), t), false);
    assert.deepEqual(said, [["watchBadLink", false]]);
    assert.equal(input.value, text);
  }
});

test("an empty box or one still being added does nothing", async () => {
  const never = () => assert.fail("called");
  assert.equal(await addLink(box("  "), never, never, t), false);
  assert.equal(await addLink({ value: "https://x.com/ornek", readOnly: true }, never, never, t), false);
});

test("a refused link stays in the box, with the reason", async () => {
  for (const [error, text] of [
    [Object.assign(new Error("Bu hesap zaten takipte."), { status: 409 }), "watchAlready"],
    [new Error("errUnreachable"), "errUnreachable"],
  ]) {
    const input = box("https://x.com/ornek");
    const said = [];
    assert.equal(await addLink(input, async () => { throw error; }, (...args) => said.push(args), t), false);
    assert.deepEqual(input, { value: "https://x.com/ornek", readOnly: false });
    assert.deepEqual(said.at(-1), [text, false]);
  }
});

test("the open page's account can be watched, and says when it already is", () => {
  const response = { platforms: { instagram: true, x: true, tiktok: true, youtube: true }, profiles: [{ id: 3, platform: "x", username: "ornek" }] };
  assert.deepEqual(pageAccount("https://twitter.com/ORNEK", response), { label: "@ornek · X", watched: true });
  assert.deepEqual(pageAccount("https://www.instagram.com/ayse/reels/", response), { label: "@ayse · Instagram", watched: false });
  assert.equal(pageAccount("https://www.youtube.com/c/Ornek", response).label, "c/ornek · YouTube");
});

test("no account to offer off profiles, without an answer, or where watching is off", () => {
  const response = { platforms, profiles: [] }; // X is off
  for (const url of ["https://www.instagram.com/reel/C8abc/", "https://www.youtube.com/watch?v=blvm-NcYuoA", "https://example.com/ornek", "", null, undefined]) {
    assert.equal(pageAccount(url, response), null, String(url));
  }
  assert.equal(pageAccount("https://www.tiktok.com/@z", null), null);
  assert.equal(pageAccount("https://x.com/ornek", response), null);
  // A server from before the switches: everything it could watch, which YouTube was not.
  assert.equal(pageAccount("https://x.com/ornek", { profiles: [] }).watched, false);
  assert.equal(pageAccount("https://www.youtube.com/@ornek", { profiles: [] }), null);
});
