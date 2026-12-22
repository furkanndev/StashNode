const test = require("node:test");
const assert = require("node:assert/strict");
const { MAX_SHOWN, POLL_MINUTES, cursorFor, feedPath, pickNotifications } = require("../../extension/lib/watch-notify.js");

const NOW = Date.parse("2026-12-22T12:00:00Z");
const hoursAgo = (hours) => new Date(NOW - hours * 3600 * 1000).toISOString();
const note = (n, hours = 1) => ({ title: `t${n}`, body: `b${n}`, click_url: `https://e/${n}`, image_url: null, first_seen_at: hoursAgo(hours) });
const shown = (n) => ({ title: `t${n}`, body: `b${n}`, click_url: `https://e/${n}` });

test("constants", () => {
  assert.equal(MAX_SHOWN, 5);
  assert.equal(POLL_MINUTES, 5);
});

test("first poll only remembers where it is", () => {
  assert.deepEqual(pickNotifications(null, { last_id: 9, notifications: [note(1)] }, NOW), { cursor: 9, show: [], more: 0 });
});

test("new notifications are shown", () => {
  assert.deepEqual(pickNotifications(3, { last_id: 5, notifications: [note(1), note(2)] }, NOW), {
    cursor: 5,
    show: [shown(1), shown(2)],
    more: 0,
  });
});

test("notifications older than a day are skipped", () => {
  assert.deepEqual(pickNotifications(3, { last_id: 7, notifications: [note(1, 25), note(2, 23)] }, NOW), {
    cursor: 7,
    show: [shown(2)],
    more: 0,
  });
});

test("exactly five are all shown", () => {
  const body = { last_id: 9, notifications: [1, 2, 3, 4, 5].map((n) => note(n)) };
  assert.equal(pickNotifications(1, body, NOW).show.length, 5);
  assert.equal(pickNotifications(1, body, NOW).more, 0);
});

test("more than five become four and a count", () => {
  const body = { last_id: 9, notifications: [1, 2, 3, 4, 5, 6, 7].map((n) => note(n)) };
  assert.deepEqual(pickNotifications(1, body, NOW), { cursor: 9, show: [1, 2, 3, 4].map(shown), more: 3 });
});

test("a different server starts again", () => {
  assert.equal(cursorFor({ server: "https://a", id: 5 }, "https://b"), null);
  assert.equal(cursorFor({ server: "https://a", id: 5 }, "https://a"), 5);
  assert.equal(cursorFor(undefined, "https://a"), null);
});

test("feedPath", () => {
  assert.equal(feedPath(null), "/watch/notifications");
  assert.equal(feedPath(0), "/watch/notifications?after=0");
  assert.equal(feedPath(12), "/watch/notifications?after=12");
});
