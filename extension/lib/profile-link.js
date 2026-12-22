// Is a link a profile page on a watched site, and whose? The same rules as the server's
// app/watch/profiles.py; tests/profile-links.json holds the examples both must agree on.
(() => {
  const HOSTS = { "instagram.com": "instagram", "x.com": "x", "twitter.com": "x", "tiktok.com": "tiktok", "youtube.com": "youtube" };
  const HOST_PREFIXES = ["www.", "m.", "mobile.", "web.", "mbasic.", "touch."];
  const INSTAGRAM_RESERVED = new Set([
    "p", "reel", "reels", "tv", "stories", "explore", "accounts",
    "direct", "about", "developer", "legal", "web", "your_activity", "emails",
  ]);
  const INSTAGRAM_POST_TABS = new Set(["p", "reel", "tv"]); // instagram.com/<user>/p/<code>/ is a post
  const X_RESERVED = new Set([
    "home", "i", "search", "explore", "settings", "messages", "notifications",
    "compose", "bookmarks", "hashtag", "jobs", "intent", "share", "login", "signup", "tos", "privacy",
    "lists", "communities", "premium",
  ]);
  const USERNAME = /^[a-z0-9._]{1,30}$/;
  const X_USERNAME = /^[a-z0-9_]{1,15}$/;
  const YOUTUBE_NAME = /^[^\s/\\?#@%&+<>"']{1,60}$/; // handles can use any alphabet
  const YOUTUBE_CHANNEL = /^UC[A-Za-z0-9_-]{22}$/;

  function stripHost(hostname) {
    let host = hostname.toLowerCase().replace(/\.$/, "");
    for (const prefix of HOST_PREFIXES) if (host.startsWith(prefix)) host = host.slice(prefix.length);
    return host;
  }

  // "name" for @name, else "channel/UC…", "c/name" or "user/name"; the server stores the same.
  function youtubeName(parts) {
    let first;
    let second;
    try {
      [first, second = ""] = parts.slice(0, 2).map(decodeURIComponent);
    } catch {
      return null;
    }
    if (first.startsWith("@")) {
      const name = first.slice(1).toLowerCase();
      return YOUTUBE_NAME.test(name) ? name : null;
    }
    const form = first.toLowerCase();
    if (form === "channel") return YOUTUBE_CHANNEL.test(second) ? `channel/${second}` : null;
    const name = second.toLowerCase();
    return (form === "c" || form === "user") && YOUTUBE_NAME.test(name) ? `${form}/${name}` : null;
  }

  function profileFromUrl(href) {
    let text = (href || "").trim();
    if (text && !text.includes("://")) text = "https://" + text;
    const found = text.match(/https?:\/\/[^\s<>"']+/i);
    if (!found) return null;
    let url;
    try {
      url = new URL(found[0].replace(/[.,);!\]>'"]+$/, ""));
    } catch {
      return null;
    }
    const platform = HOSTS[stripHost(url.hostname)];
    const parts = url.pathname.split("/").filter(Boolean);
    if (!platform || !parts.length) return null;

    if (platform === "youtube") {
      const username = youtubeName(parts);
      return username ? { platform, username } : null;
    }
    const first = parts[0].toLowerCase();
    const second = (parts[1] || "").toLowerCase();
    let username;
    let valid;
    if (platform === "instagram") {
      if (INSTAGRAM_RESERVED.has(first) || INSTAGRAM_POST_TABS.has(second)) return null;
      [username, valid] = [first, USERNAME];
    } else if (platform === "x") {
      if (X_RESERVED.has(first) || second === "status") return null;
      [username, valid] = [first, X_USERNAME];
    } else {
      if (!first.startsWith("@") || second === "video" || second === "photo") return null;
      [username, valid] = [first.slice(1), USERNAME];
    }
    return valid.test(username) ? { platform, username } : null;
  }

  const sameProfile = (a, b) => Boolean(a && b && a.platform === b.platform && a.username === b.username);

  globalThis.StashProfileLink = { profileFromUrl, sameProfile };
  if (typeof module !== "undefined") module.exports = globalThis.StashProfileLink;
})();
