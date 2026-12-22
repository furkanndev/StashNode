const test = require("node:test");
const assert = require("node:assert/strict");
const { popupView } = require("../../extension/lib/watch-list.js");

const settings = { serverUrl: "https://srv", apiKey: "" };

test("no server address asks for setup", () => {
  assert.deepEqual(popupView({ settings: {} }), { kind: "setup" });
  assert.deepEqual(popupView({ settings: undefined }), { kind: "setup" });
});

test("an error is shown as text", () => {
  assert.deepEqual(popupView({ settings, error: "errAuth" }), { kind: "error", message: "errAuth" });
});

test("an empty list says how to add one", () => {
  assert.deepEqual(popupView({ settings, response: { profiles: [] } }), { kind: "empty" });
});

test("profiles are listed", () => {
  assert.deepEqual(popupView({ settings, response: { profiles: [{ id: 1 }] } }), { kind: "list" });
});
