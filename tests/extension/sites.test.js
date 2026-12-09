const test = require("node:test");
const assert = require("node:assert/strict");
const { STASH_SITES, siteOf, isSiteEnabled } = require("../../extension/lib/sites.js");

test("each supported host has a name", () => {
  assert.deepEqual(STASH_SITES.map((site) => site.id), ["instagram", "youtube", "x", "tiktok", "facebook"]);
  assert.equal(siteOf("www.instagram.com"), "instagram");
  assert.equal(siteOf("x.com"), "x");
  assert.equal(siteOf("www.facebook.com"), "facebook");
  assert.equal(siteOf("example.com"), null);
});

test("a site is on until it is switched off", () => {
  assert.equal(isSiteEnabled(undefined, "x"), true);
  assert.equal(isSiteEnabled({ youtube: false }, "x"), true);
  assert.equal(isSiteEnabled({ x: false }, "x"), false);
  assert.equal(isSiteEnabled({ x: true }, "x"), true);
});
