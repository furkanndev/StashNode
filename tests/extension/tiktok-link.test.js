const test = require("node:test");
const assert = require("node:assert/strict");
const { findTikTokTarget } = require("../../extension/lib/tiktok-link.js");

const find = (over) =>
  findTikTokTarget({
    pageUrl: "https://www.tiktok.com/foryou",
    linkHref: null,
    wrapperId: null,
    authorHref: null,
    slideIndex: null,
    coversCenterY: true,
    ...over,
  });
const post = (url, want = null) => ({ url, want });

test("the player names the video, with the author when the page shows one", () => {
  const wrapperId = "xgwrapper-0-7685766760280165640";
  assert.deepEqual(find({ wrapperId }), post("https://www.tiktok.com/@/video/7685766760280165640"));
  assert.deepEqual(
    find({ wrapperId, authorHref: "/@ana.b_1" }),
    post("https://www.tiktok.com/@ana.b_1/video/7685766760280165640"),
  );
});

test("a thumbnail stands for the post it links to", () => {
  assert.deepEqual(
    find({ linkHref: "https://www.tiktok.com/@ana/video/7714103616696667423", wrapperId: "xgwrapper-0-7685766760280165640" }),
    post("https://www.tiktok.com/@ana/video/7714103616696667423"),
  );
  assert.deepEqual(
    find({ linkHref: "/@ana/photo/7715596235788307725?lang=tr" }),
    post("https://www.tiktok.com/@ana/photo/7715596235788307725"),
  );
});

test("a slide of the photo post in the address bar", () => {
  const pageUrl = "https://www.tiktok.com/@ana/photo/7715596235788307725";
  assert.deepEqual(
    find({ pageUrl, slideIndex: "2", authorHref: "/@ana" }),
    post("https://www.tiktok.com/@ana/photo/7715596235788307725", { index: 2 }),
  );
  assert.equal(find({ pageUrl, slideIndex: "0", coversCenterY: false }), null);
  assert.equal(find({ pageUrl, slideIndex: "0", authorHref: "/@other" }), null);
});

test("the address bar is not used for anything else", () => {
  assert.equal(find({ pageUrl: "https://www.tiktok.com/@ana/video/7714103616696667423" }), null);
  assert.equal(find({ pageUrl: "https://www.tiktok.com/@ana/photo/7715596235788307725" }), null);
  assert.equal(find({ slideIndex: "0" }), null);
});

test("other links and other sites are ignored", () => {
  assert.equal(find({ linkHref: "/@ana" }), null);
  assert.equal(find({ linkHref: "https://evil.example/@ana/video/7714103616696667423" }), null);
  assert.equal(find({ wrapperId: "xgwrapper-0-abc" }), null);
});
