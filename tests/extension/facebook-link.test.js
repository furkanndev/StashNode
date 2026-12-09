const test = require("node:test");
const assert = require("node:assert/strict");
const { findFacebookTarget } = require("../../extension/lib/facebook-link.js");

const find = (over) =>
  findFacebookTarget({
    pageUrl: "https://www.facebook.com/",
    linkHref: null,
    postHrefs: [],
    isVideo: true,
    coversCenter: true,
    ...over,
  });
const url = (path) => ({ url: `https://www.facebook.com${path}`, want: null });

test("a thumbnail stands for what it links to", () => {
  assert.deepEqual(find({ linkHref: "/reel/1352331576418996/?s=ifu" }), url("/reel/1352331576418996"));
  assert.deepEqual(find({ linkHref: "/watch/?v=977485935086786" }), url("/watch/?v=977485935086786"));
  assert.deepEqual(
    find({ linkHref: "https://www.facebook.com/facebook/videos/love-it-when/2557618538098702/" }),
    url("/watch/?v=2557618538098702"),
  );
  assert.deepEqual(
    find({ linkHref: "/photo/?fbid=1586883093483705&set=a.736550605183629", isVideo: false }),
    url("/photo/?fbid=1586883093483705"),
  );
});

test("a video in a post uses the post's one video link", () => {
  const postHrefs = ["/ana", "/ana/posts/pfbid0abc?__cft__=1", "/ana/videos/977485935086786/"];
  assert.deepEqual(find({ postHrefs }), url("/watch/?v=977485935086786"));
});

test("without a video link, the post's one address", () => {
  assert.deepEqual(find({ postHrefs: ["/ana/posts/pfbid0abc?x=1", "/ana/posts/pfbid0abc"] }), url("/ana/posts/pfbid0abc"));
  assert.deepEqual(find({ postHrefs: ["/groups/12/posts/34/"] }), url("/groups/12/posts/34"));
  assert.deepEqual(
    find({ postHrefs: ["/permalink.php?story_fbid=pfbid0abc&id=100064860875397"] }),
    url("/permalink.php?story_fbid=pfbid0abc&id=100064860875397"),
  );
});

test("two different videos or posts are not guessed between", () => {
  assert.equal(find({ postHrefs: ["/reel/111", "/reel/222"] }), null);
  assert.equal(find({ postHrefs: ["/ana/posts/aaa", "/ana/posts/bbb"] }), null);
});

test("links in comments point at a comment, not at the video", () => {
  assert.equal(find({ postHrefs: ["/ana/posts/aaa?comment_id=5"] }), null);
});

test("the address bar names what is in the middle of the screen", () => {
  const video = { pageUrl: "https://www.facebook.com/facebook/videos/977485935086786/" };
  assert.deepEqual(find(video), url("/watch/?v=977485935086786"));
  assert.equal(find({ ...video, coversCenter: false }), null);
  assert.equal(find({ ...video, isVideo: false }), null); // an avatar or a blurred backdrop
  const photo = { pageUrl: "https://www.facebook.com/photo/?fbid=10162533193151729&set=a.1", isVideo: false };
  assert.deepEqual(find(photo), url("/photo/?fbid=10162533193151729"));
  assert.equal(find({ ...photo, isVideo: true }), null);
});

test("pictures in a post without their own link get no button", () => {
  assert.equal(find({ isVideo: false, postHrefs: ["/ana/posts/aaa"] }), null);
});

test("other pages and other sites are ignored", () => {
  assert.equal(find({}), null);
  assert.equal(find({ linkHref: "/ana" }), null);
  assert.equal(find({ linkHref: "https://evil.example/reel/123" }), null);
});
