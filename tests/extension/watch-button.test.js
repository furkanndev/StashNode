const test = require("node:test");
const assert = require("node:assert/strict");
const { watchButtonState } = require("../../extension/content/watch-button.js");

const free = { visible: true, watched: false, note: null };
const hidden = { show: false, label: "watchFollow", note: null };

test("shown on a profile that is not watched", () => {
  assert.deepEqual(watchButtonState("https://x.com/mehmet", true, free), { show: true, label: "watchFollow", note: null });
});

test("a watched profile says so and carries the note", () => {
  assert.deepEqual(watchButtonState("https://www.instagram.com/ayse/", true, { visible: true, watched: true, note: "noteStories" }), {
    show: true,
    label: "watchFollowing",
    note: "noteStories",
  });
});

test("hidden on post, reel, story and tweet pages", () => {
  for (const url of [
    "https://www.instagram.com/ayse/p/C8abc/",
    "https://www.instagram.com/reel/C8abc/",
    "https://www.instagram.com/stories/ayse/1/",
    "https://x.com/m/status/1",
    "https://www.tiktok.com/@z/video/1",
    "https://www.instagram.com/",
  ]) {
    assert.deepEqual(watchButtonState(url, true, free), hidden, url);
  }
});

test("hidden when the site is switched off", () => {
  assert.deepEqual(watchButtonState("https://x.com/mehmet", false, free), hidden);
});

test("hidden when the server did not answer", () => {
  assert.deepEqual(watchButtonState("https://x.com/mehmet", true, null), hidden);
  assert.deepEqual(watchButtonState("https://x.com/mehmet", true, { visible: false, watched: false, note: null }), hidden);
});

test("moving from a profile to a post hides it, and back shows it", () => {
  const status = { visible: true, watched: true, note: null };
  assert.equal(watchButtonState("https://www.tiktok.com/@z", true, status).show, true);
  assert.equal(watchButtonState("https://www.tiktok.com/@z/video/1", true, status).show, false);
  assert.equal(watchButtonState("https://www.tiktok.com/@z", true, status).show, true);
});

test("busy while a request runs", () => {
  assert.equal(watchButtonState("https://x.com/mehmet", true, free, true).label, "watchBusy");
});
