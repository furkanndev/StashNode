const test = require("node:test");
const assert = require("node:assert/strict");
const { findInstagramLink, findInstagramSlide } = require("../../extension/lib/instagram-link.js");

const IG = "https://www.instagram.com";

function find(overrides) {
  return findInstagramLink({
    linkHref: null,
    inArticle: false,
    timeHrefs: [],
    coversCenterX: true,
    coversCenterY: true,
    ...overrides,
  });
}

const cases = [
  ["grid thumbnail beats page url", { pageUrl: IG + "/p/AAA/", linkHref: "/p/BBB/" }, IG + "/p/BBB/"],
  ["feed post uses timestamp link", { pageUrl: IG + "/", inArticle: true, timeHrefs: ["/p/AAA/", "/p/AAA/c/123/"] }, IG + "/p/AAA/"],
  ["profile-prefixed link is understood", { pageUrl: IG + "/ali/", linkHref: "/ali/reel/DDD/" }, IG + "/reel/DDD/"],
  ["ambiguous article gives null", { pageUrl: IG + "/", inArticle: true, timeHrefs: ["/p/AAA/", "/p/BBB/"] }, null],
  ["feed without permalink gives null", { pageUrl: IG + "/", inArticle: true }, null],
  ["reels page, centered", { pageUrl: IG + "/reels/CCC/?igsh=x" }, IG + "/reel/CCC/"],
  ["reels page, neighbor video", { pageUrl: IG + "/reels/CCC/", coversCenterY: false }, null],
  ["story with id", { pageUrl: IG + "/stories/ali/123/" }, IG + "/stories/ali/123/"],
  ["highlight", { pageUrl: IG + "/stories/highlights/987/" }, IG + "/stories/highlights/987/"],
  ["story without id gives null", { pageUrl: IG + "/stories/ali/" }, null],
  ["neighbor story preview", { pageUrl: IG + "/stories/ali/123/", coversCenterX: false }, null],
  ["audio page gives null", { pageUrl: IG + "/reels/audio/55/" }, null],
  ["link to another site is ignored", { pageUrl: IG + "/", linkHref: "https://evil.example/p/AAA/" }, null],
];

for (const [name, input, expected] of cases) {
  test(name, () => assert.equal(find(input), expected));
}

const cdn = (id) => `https://scontent.cdninstagram.com/v/a.jpg?ig_cache_key=${encodeURIComponent(btoa(id) + ".3-ccb7-5")}&oh=1`;

test("a photo is identified by the media id in its address", () => {
  assert.deepEqual(findInstagramSlide({ src: cdn("4042565898584145384"), isVideo: false }), {
    mediaId: "4042565898584145384",
  });
});

test("a video slide is identified by its position", () => {
  assert.deepEqual(findInstagramSlide({ src: "blob:x", isVideo: true, transform: "translateX(2245px);", width: 449 }), {
    video: true,
    index: 5,
  });
});

test("a video outside a carousel has no position", () => {
  assert.deepEqual(findInstagramSlide({ src: "blob:x", isVideo: true }), { video: true, index: null });
});

test("a photo without an id names no slide", () => {
  assert.equal(findInstagramSlide({ src: "https://x.example/a.jpg", isVideo: false }), null);
  assert.equal(findInstagramSlide({ src: "https://x.example/a.jpg?ig_cache_key=%%%", isVideo: false }), null);
});
