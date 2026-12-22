const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { profileFromUrl, sameProfile } = require("../../extension/lib/profile-link.js");

// The same examples the server's tests use: both sides must agree on what a profile is.
const examples = JSON.parse(fs.readFileSync(path.join(__dirname, "../profile-links.json"), "utf8"));

test("every valid example is a profile", () => {
  for (const [url, platform, username] of examples.valid) {
    assert.deepEqual(profileFromUrl(url), { platform, username }, url);
  }
});

test("every invalid example is not", () => {
  for (const url of examples.invalid) assert.equal(profileFromUrl(url), null, url);
});

test("sameProfile ignores how the link was written", () => {
  assert.ok(sameProfile(profileFromUrl("https://twitter.com/Mehmet"), { platform: "x", username: "mehmet" }));
  assert.ok(!sameProfile(profileFromUrl("https://x.com/mehmet"), { platform: "tiktok", username: "mehmet" }));
  assert.ok(!sameProfile(null, { platform: "x", username: "mehmet" }));
});
