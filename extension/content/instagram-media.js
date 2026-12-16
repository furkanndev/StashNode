// Runs inside the Instagram page itself, before the page's own code, and keeps a copy of the
// story and highlight media the page loads. A story can then be saved without asking Instagram
// for anything: the account is used only as it is when watching. Answers are read, never changed.
// The isolated content script asks for the copy with a "stashnode-instagram-rescan" event and gets
// it back, synchronously, as a JSON string in a "stashnode-instagram-media" event.
(() => {
  const ASK = "stashnode-instagram-rescan";
  const ANSWER = "stashnode-instagram-media";
  const LIMIT = 2000; // items kept; a long session must not grow without end
  const CDN = /^https:\/\/[^/?#]*(\.cdninstagram\.com|\.fbcdn\.net)\//i;
  const HAS_MEDIA = /"(image_versions2|video_versions)"/;

  // The string id ("<media>_<owner>") is exact; a large numeric pk has lost digits in JSON.
  function pkOf(item) {
    const fromId = /^(\d+)(?:_\d+)?$/.exec(String(item.id ?? ""))?.[1];
    if (fromId) return fromId;
    if (typeof item.pk === "string" && /^\d+$/.test(item.pk)) return item.pk;
    return Number.isSafeInteger(item.pk) ? String(item.pk) : null;
  }

  const versions = (list) => (Array.isArray(list) ? list : []).filter((v) => typeof v?.url === "string" && CDN.test(v.url));
  const fileOf = (url) => new URL(url).pathname.split("/").pop();

  function best(list) {
    let top = null;
    for (const version of versions(list)) {
      const size = (Number(version.width) || 0) * (Number(version.height) || 0);
      if (!top || size > top.size) top = { url: version.url, size };
    }
    return top?.url ?? null;
  }

  function record(item, reel, owner) {
    const images = item.image_versions2?.candidates;
    const pk = pkOf(item);
    const video = best(item.video_versions);
    const image = best(images);
    if (!pk || !(video || image)) return null;
    const assets = [...versions(images), ...versions(item.video_versions)].map((v) => fileOf(v.url));
    return {
      pk,
      reel,
      user: item.user?.username || owner,
      takenAt: Number(item.taken_at) || null,
      video,
      image,
      assets: [...new Set(assets)],
    };
  }

  // Story items sit in a reel, { id, items }: a user's stories, or "highlight:<id>". The owner
  // may be named once, on the reel. Media elsewhere (feed posts) is not kept.
  function collect(value, out = []) {
    if (Array.isArray(value)) {
      for (const child of value) collect(child, out);
      return out;
    }
    if (!value || typeof value !== "object") return out;
    if (Array.isArray(value.items) && value.id != null) {
      for (const item of value.items) {
        const found = item && typeof item === "object" ? record(item, String(value.id), value.user?.username ?? null) : null;
        if (found) out.push(found);
      }
    }
    for (const child of Object.values(value)) if (child && typeof child === "object") collect(child, out);
    return out;
  }

  // Answers may start with a "for (;;);" guard or carry one JSON document per line.
  function parse(text) {
    const body = String(text).replace(/^\s*for\s*\(;;\);\s*/, "");
    try {
      return [JSON.parse(body)];
    } catch {
      return body.split("\n").flatMap((line) => {
        const trimmed = line.trim();
        if (!trimmed.startsWith("{")) return [];
        try {
          return [JSON.parse(trimmed)];
        } catch {
          return [];
        }
      });
    }
  }

  if (typeof module !== "undefined") {
    module.exports = { collect, parse };
    return;
  }

  const kept = new Map(); // pk -> item, oldest first

  function read(text) {
    try {
      if (typeof text !== "string" || !HAS_MEDIA.test(text)) return;
      for (const found of parse(text).flatMap((doc) => collect(doc))) {
        kept.delete(found.pk);
        kept.set(found.pk, found);
      }
      while (kept.size > LIMIT) kept.delete(kept.keys().next().value);
    } catch {
      // Never disturb the page.
    }
  }

  function watched(url) {
    try {
      const parsed = new URL(url, location.href);
      return parsed.origin === location.origin && /^\/(api|graphql)\//.test(parsed.pathname);
    } catch {
      return false;
    }
  }

  const nativeFetch = window.fetch;
  window.fetch = function fetch(...args) {
    const answer = nativeFetch.apply(this, args);
    answer
      .then((response) => {
        if (watched(response.url)) response.clone().text().then(read, () => {});
      })
      .catch(() => {});
    return answer;
  };

  const nativeSend = XMLHttpRequest.prototype.send;
  XMLHttpRequest.prototype.send = function send(...args) {
    this.addEventListener("load", () => {
      try {
        if ((this.responseType === "" || this.responseType === "text") && watched(this.responseURL)) read(this.responseText);
      } catch {
        // Never disturb the page.
      }
    });
    return nativeSend.apply(this, args);
  };

  // A story opened by its address comes with the page, in its JSON script tags.
  const scanned = new WeakSet();
  document.addEventListener(ASK, () => {
    for (const script of document.querySelectorAll('script[type="application/json"]')) {
      if (scanned.has(script)) continue;
      scanned.add(script);
      read(script.textContent);
    }
    document.dispatchEvent(new CustomEvent(ANSWER, { detail: JSON.stringify([...kept.values()]) }));
  });
})();
