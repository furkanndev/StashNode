const test = require("node:test");
const assert = require("node:assert/strict");
const { findXTarget } = require("../../extension/lib/x-link.js");

const PHOTO = "https://pbs.twimg.com/media/HYabc?format=jpg";
const THUMB = "https://pbs.twimg.com/amplify_video_thumb/1/img/a.jpg";
const GIF = "https://video.twimg.com/tweet_video/HYiD.mp4";

// A hovered element in a tweet; each test overrides what differs.
const find = (over) =>
  findXTarget({
    pageUrl: "https://x.com/home",
    src: PHOTO,
    isVideoElement: false,
    tileHrefs: [],
    wrapHref: null,
    timeHrefs: ["/ana/status/100"],
    plainHrefs: [],
    inArticle: true,
    inQuote: false,
    inDialog: false,
    ...over,
  });

test("a photo with its own link names that photo of the tweet", () => {
  assert.deepEqual(find({ tileHrefs: ["/ana/status/100/photo/2"] }), {
    url: "https://x.com/ana/status/100",
    want: { index: 1 },
  });
});

test("a thumbnail outside a tweet stands for the whole post", () => {
  const over = { inArticle: false, wrapHref: "/ana/status/100/photo/1", tileHrefs: ["/ana/status/100/photo/1"] };
  assert.deepEqual(find(over), { url: "https://x.com/ana/status/100", want: null });
});

test("a video takes the tweet's timestamp link", () => {
  const video = { url: "https://x.com/ana/status/100", want: { video: true, index: null } };
  assert.deepEqual(find({ src: "blob:https://x.com/1", isVideoElement: true }), video);
  assert.deepEqual(find({ src: THUMB }), video); // the poster laid over the video
});

test("without a timestamp element the tweet's own links must agree", () => {
  const over = { src: GIF, isVideoElement: true, timeHrefs: [] };
  assert.equal(find({ ...over, plainHrefs: ["/ana/status/100", "/ana/status/100"] }).url, "https://x.com/ana/status/100");
  assert.equal(find({ ...over, plainHrefs: ["/ana/status/100", "/bob/status/200"] }), null);
  assert.equal(find(over), null);
});

test("media wrapped in a link to another tweet belongs to that tweet", () => {
  assert.deepEqual(find({ wrapHref: "/bob/status/200" }), { url: "https://x.com/bob/status/200", want: null });
});

test("media in a quoted tweet with no link of its own gets no button", () => {
  assert.equal(find({ inQuote: true }), null);
});

test("link previews and avatars are not tweet media", () => {
  assert.equal(find({ src: "https://pbs.twimg.com/card_img/1/a?format=jpg" }), null);
  assert.equal(find({ src: "https://pbs.twimg.com/profile_images/1/a.jpg" }), null);
  assert.equal(find({ wrapHref: "https://t.co/abc" }), null);
});

test("the full screen viewer follows the address bar", () => {
  const viewer = { inArticle: false, inDialog: true, timeHrefs: [] };
  assert.deepEqual(find({ ...viewer, pageUrl: "https://x.com/ana/status/100/photo/3" }), {
    url: "https://x.com/ana/status/100",
    want: { index: 2 },
  });
  assert.equal(find({ ...viewer, pageUrl: "https://x.com/compose/post" }), null);
});

test("two different tile links are not guessed between", () => {
  assert.equal(find({ tileHrefs: ["/ana/status/100/photo/1", "/ana/status/100/photo/2"] }), null);
});

test("links to other sites are ignored", () => {
  assert.equal(find({ tileHrefs: ["https://evil.example/ana/status/100/photo/1"], timeHrefs: [] }), null);
});
