const test = require("node:test");
const assert = require("node:assert/strict");
const api = require("../../extension/lib/api.js");

test("server address is trimmed and must be http(s)", () => {
  assert.equal(api.normalizeServerUrl(" https://h:1/ "), "https://h:1");
  assert.equal(api.normalizeServerUrl("h:1"), null);
  assert.equal(api.normalizeServerUrl("ftp://h"), null);
  assert.equal(api.normalizeServerUrl(""), null);
});

test("host permission pattern has no port", () => {
  assert.equal(api.originPattern("https://192.168.1.100:18203"), "https://192.168.1.100/*");
});

test("api key is only sent when set", () => {
  assert.deepEqual(api.authHeaders(""), {});
  assert.deepEqual(api.authHeaders("k"), { "X-API-Key": "k" });
});

test("file url", () => {
  assert.equal(api.fileUrl("https://h:1", 7, 2), "https://h:1/jobs/7/files/2");
});
