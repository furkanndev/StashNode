const test = require("node:test");
const assert = require("node:assert/strict");
const { findCoveredMedia } = require("../../extension/lib/covered.js");

// X puts a photo in an inert box under a link, so the pointer never reports the picture.
const element = (left, top, width, height, children = []) => ({
  getBoundingClientRect: () => ({ left, top, width, height, right: left + width, bottom: top + height }),
  querySelectorAll: () => children,
});

test("a photo hidden from the pointer is found inside its tile", () => {
  const photo = element(90, 245, 279, 279);
  const link = element(90, 245, 279, 279);
  const tile = element(90, 245, 279, 279, [photo]);
  assert.equal(findCoveredMedia([link, tile], 200, 300), photo);
});

test("a photo scrolled out of a carousel is not found through the whole row", () => {
  const outside = element(0, 245, 279, 279); // clipped away, but its box reaches the pointer
  const row = element(73, 242, 598, 285, [outside]);
  assert.equal(findCoveredMedia([row], 100, 300), null);
});

test("a photo beside the pointer is not taken", () => {
  const other = element(400, 245, 279, 279);
  const tile = element(90, 245, 279, 279, [other]);
  assert.equal(findCoveredMedia([tile], 200, 300), null);
});

test("a thumbnail with a caption under it is found through its card", () => {
  const thumb = element(850, 110, 153, 206);
  const card = element(850, 110, 153, 299, [thumb]);
  assert.equal(findCoveredMedia([element(850, 110, 153, 206), card], 920, 200), thumb);
});
