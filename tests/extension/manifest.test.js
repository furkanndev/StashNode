const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const root = path.join(__dirname, "../../extension");
const read = (name) => fs.readFileSync(path.join(root, name), "utf8");
const json = (name) => JSON.parse(read(name));

test("every file the manifest and pages name exists", () => {
  const manifest = json("manifest.json");
  const named = [
    manifest.background.service_worker,
    manifest.options_ui.page,
    manifest.action.default_popup,
    ...Object.values(manifest.icons),
    ...manifest.content_scripts.flatMap((s) => [...s.js, ...(s.css || [])]),
    ...[...read("options.html").matchAll(/src="([^"]+)"/g)].map((m) => m[1]),
    ...[...read("popup.html").matchAll(/src="([^"]+)"/g)].map((m) => m[1]),
    ...[...read("background.js").matchAll(/"(lib\/[^"]+\.js)"/g)].map((m) => m[1]),
    ...["options.html", "popup.html"].flatMap((page) => [...read(page).matchAll(/href="([^"#]+)"/g)].map((m) => m[1])),
  ];
  for (const file of named) assert.ok(fs.existsSync(path.join(root, file)), file);
});

test("both languages define every message the code asks for", () => {
  const tr = Object.keys(json("_locales/tr/messages.json")).sort();
  assert.deepEqual(Object.keys(json("_locales/en/messages.json")).sort(), tr);

  const sources = ["manifest.json", "background.js", "options.js", "options.html", "content/button.js", "lib/tracker.js", "content/watch-button.js", "popup.js", "popup.html", "lib/watch-list.js", "lib/panel.js", "lib/notify-settings.js", "content/youtube.js", "lib/youtube-options.js"]
    .map(read)
    .join("\n");
  const used = [
    ...sources.matchAll(/__MSG_(\w+)__/g),
    ...sources.matchAll(/(?:getMessage|\bt)\("(\w+)"/g),
    ...sources.matchAll(/data-i18n="(\w+)"/g),
    ...sources.matchAll(/"(err[A-Z]\w+)"/g),
    ...read("lib/watch-list.js").matchAll(/: "(watch[A-Z]\w+)"/g), // the status texts
  ].map((m) => m[1]);
  assert.ok(used.length > 10);
  for (const key of used) assert.ok(tr.includes(key), key);
});

// Firefox has no extension service workers: it loads the same files as a background page.
test("Firefox gets the same background files and an id", () => {
  const manifest = json("manifest.json");
  const imported = [...read("background.js").matchAll(/"(lib\/[^"]+\.js)"/g)].map((m) => m[1]);
  assert.deepEqual(manifest.background.scripts, [...imported, manifest.background.service_worker]);
  assert.match(manifest.browser_specific_settings.gecko.id, /^[\w.-]+@[\w.-]+$/);
});

// It must be in place before Instagram's own code asks for anything, and see the page's requests.
test("the Instagram media watcher runs inside the page, from the start", () => {
  const manifest = json("manifest.json");
  const watcher = manifest.content_scripts.find((s) => s.js.includes("content/instagram-media.js"));
  assert.deepEqual(watcher, {
    matches: ["https://www.instagram.com/*"],
    js: ["content/instagram-media.js"],
    world: "MAIN",
    run_at: "document_start",
  });
  const button = manifest.content_scripts.find((s) => s.js.includes("content/instagram.js"));
  assert.ok(button.js.indexOf("lib/instagram-story.js") < button.js.indexOf("content/instagram.js"));
  assert.equal(button.world, undefined); // the button needs the extension's own APIs
});

test("version is 0.13.0", () => {
  assert.equal(json("manifest.json").version, "0.13.0");
});

test("the settings page has the desktop notification switch", () => {
  const page = read("options.html");
  assert.match(page, /id="watchNotify"/);
  assert.match(page, /data-i18n="optWatch"/);
  assert.match(page, /data-i18n="optWatchNotify"/);
  assert.match(page, /data-i18n="optWatchHint"/);
});

test("the server connection comes first on the settings page", () => {
  const page = read("options.html");
  const places = ['data-i18n="optConnection"', 'id="form"', 'id="status"', 'id="panel"'].map((part) => page.indexOf(part));
  assert.ok(places.every((place) => place > 0));
  assert.deepEqual(places, [...places].sort((a, b) => a - b));
});

// Everything under the tabs belongs to one of them: options.js hands this part to the Watch page.
test("all notification settings are on the Watch page", () => {
  const page = read("options.html");
  const start = page.indexOf('<div id="watchMore" hidden>');
  const more = page.slice(start, page.indexOf("<!-- /watchMore -->"));
  assert.ok(start > page.indexOf('id="panel"'));
  for (const id of ["watchNotify", "notifyLogin", "notifyTelegram", "notifyNtfy", "notifyTest"]) assert.match(more, new RegExp(`id="${id}"`), id);
  assert.match(read("options.js"), /startPanel\([^;]*\bdownload: \[document\.getElementById\("downloadMore"\)\],\s*watch: \[document\.getElementById\("watchMore"\)\]/);
});

test("the popup and the settings page show the same two tabs", () => {
  for (const page of ["popup.html", "options.html"]) {
    const html = read(page);
    assert.match(html, /<div id="panel"><\/div>/, page);
    assert.match(html, /href="lib\/panel.css"/, page);
    const scripts = [...html.matchAll(/src="([^"]+)"/g)].map((m) => m[1]);
    const needed = ["lib/api.js", "lib/sites.js", "lib/profile-link.js", "lib/watch-list.js", "lib/panel.js"];
    assert.deepEqual(scripts.slice(0, 5), needed, page);
  }
  const panel = read("lib/panel.js");
  for (const role of ["setup", "setupText", "list", "empty", "error", "message"]) assert.match(panel, new RegExp(`"data-watch": "${role}"`), role);
});

test("every watched site has the watch button and what it needs", () => {
  const { content_scripts: scripts } = json("manifest.json");
  for (const host of ["www.instagram.com", "x.com", "www.tiktok.com", "www.youtube.com"]) {
    const entry = scripts.find((s) => s.matches.includes(`https://${host}/*`) && s.js.includes("content/watch-button.js"));
    assert.ok(entry, host);
    assert.ok(entry.js.indexOf("lib/profile-link.js") < entry.js.indexOf("content/watch-button.js"), host);
    assert.ok(entry.css.includes("content/watch-button.css"), host);
  }
});

test("the youtube settings are on the Download page", () => {
  const page = read("options.html");
  const part = page.slice(page.indexOf('id="downloadMore"'), page.indexOf("<!-- /downloadMore -->"));
  for (const id of ["ytSave", "ytQuality", "ytSubtitles", "ytLanguage", "ytCover", "ytScene"]) assert.ok(part.includes(`id="${id}"`), id);
  assert.ok(page.indexOf("lib/youtube-options.js") < page.indexOf('src="options.js"'));
});

test("the youtube page has what its button needs", () => {
  const { js } = json("manifest.json").content_scripts.find((s) => s.js.includes("content/youtube.js"));
  assert.ok(js.indexOf("lib/api.js") < js.indexOf("lib/youtube-options.js"));
  assert.ok(js.indexOf("lib/youtube-options.js") < js.indexOf("content/youtube.js"));
});
