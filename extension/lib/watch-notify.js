// Which watch notifications this browser shows. The server sends them ready-made
// (GET /watch/notifications); this only decides how far it has read and what to show.
(() => {
  const MAX_SHOWN = 5;
  const MAX_AGE_MS = 24 * 60 * 60 * 1000;
  const POLL_MINUTES = 5;

  // The cursor belongs to one server: a new address starts again.
  const cursorFor = (stored, serverUrl) => (stored && stored.server === serverUrl ? stored.id : null);

  const feedPath = (cursor) => (cursor == null ? "/watch/notifications" : `/watch/notifications?after=${cursor}`);

  // Without a cursor (first run, other server, switched back on) nothing old is shown.
  function pickNotifications(cursor, body, nowMs) {
    if (cursor == null) return { cursor: body.last_id, show: [], more: 0 };
    const fresh = (body.notifications || [])
      .filter((n) => nowMs - Date.parse(n.first_seen_at) <= MAX_AGE_MS)
      .map(({ title, body: text, click_url }) => ({ title, body: text, click_url }));
    if (fresh.length <= MAX_SHOWN) return { cursor: body.last_id, show: fresh, more: 0 };
    return { cursor: body.last_id, show: fresh.slice(0, MAX_SHOWN - 1), more: fresh.length - (MAX_SHOWN - 1) };
  }

  globalThis.StashWatchNotify = { MAX_SHOWN, MAX_AGE_MS, POLL_MINUTES, cursorFor, feedPath, pickNotifications };
  if (typeof module !== "undefined") module.exports = globalThis.StashWatchNotify;
})();
