// Which file is the story or highlight on screen, and what is it called? Instagram shows stories
// only to a signed-in viewer, so they are saved from the page itself instead of the server:
// from what the page already loaded (content/instagram-media.js), or from the address the
// page shows. Returns [] when unsure: saving the wrong story is worse than saving none.
(() => {
  const CDN = /(\.cdninstagram\.com|\.fbcdn\.net)$/i;
  const EXTENSIONS = new Set(["mp4", "jpg", "jpeg", "png", "webp", "heic", "gif"]);
  const RESERVED = /^(con|prn|aux|nul|com[1-9]|lpt[1-9])$/i;

  // Only Instagram's own servers, over https.
  function cdn(text) {
    try {
      const url = new URL(text);
      return url.protocol === "https:" && CDN.test(url.hostname) ? url : null;
    } catch {
      return null;
    }
  }
  const assetOf = (text) => cdn(text)?.pathname.split("/").pop() || null;

  // Photo addresses carry the media id, base64 encoded, in ig_cache_key.
  function cacheKeyId(text) {
    try {
      const id = atob(new URL(text).searchParams.get("ig_cache_key").split(".")[0]);
      return /^\d+$/.test(id) ? id : null;
    } catch {
      return null;
    }
  }

  function storyPage(pageUrl) {
    let match;
    try {
      match = new URL(pageUrl).pathname.match(/^\/stories\/([^/]+)\/(\d+)\/?$/);
    } catch {
      return null;
    }
    if (!match) return null;
    return match[1] === "highlights" ? { highlight: match[2] } : { user: match[1], pk: match[2] };
  }

  const srcsetEntries = (srcset) =>
    (srcset ?? "")
      .split(",")
      .map((entry) => entry.trim().split(/\s+/))
      .filter(([url]) => url)
      .map(([url, size]) => ({ url, width: parseFloat(size) || 0 }));

  // shown: { video: { src, poster } | null, image: { src, srcset } | null }, what is on screen.
  // A video's own file only counts when the page links it: its poster is not the story.
  function describe({ video, image } = {}) {
    const entries = srcsetEntries(image?.srcset).filter(({ url }) => cdn(url));
    const largest = entries.sort((a, b) => b.width - a.width)[0]?.url;
    const direct = video ? (cdn(video.src) ? video.src : null) : (largest ?? (cdn(image?.src) ? image.src : null));
    const urls = [video?.src, video?.poster, image?.src, ...srcsetEntries(image?.srcset).map(({ url }) => url)].filter(Boolean);
    return {
      direct,
      isVideo: Boolean(video),
      mediaId: urls.map(cacheKeyId).find(Boolean) ?? null,
      assets: [...new Set(urls.map(assetOf).filter(Boolean))],
    };
  }

  // The server's file name rules: ASCII letters, digits, ". _ -", kept short.
  function part(value, max, fallback) {
    const ascii = String(value ?? "")
      .normalize("NFKD")
      .replace(/[^\x00-\x7F]/g, "");
    const trim = (text) => text.replace(/^[._-]+|[._-]+$/g, "");
    let clean = trim(ascii.replace(/[^A-Za-z0-9._-]+/g, "_").replace(/_+/g, "_"));
    if (!clean) return fallback;
    clean = trim(clean.slice(0, max));
    return clean && !RESERVED.test(clean) ? clean : fallback;
  }

  function nameOf({ url, isVideo, user, id, takenAt, now }) {
    const date = new Date(takenAt ? takenAt * 1000 : now).toISOString().slice(0, 10);
    const suffix = cdn(url).pathname.match(/\.(\w+)$/)?.[1].toLowerCase();
    const extension = EXTENSIONS.has(suffix) ? suffix : isVideo ? "mp4" : "jpg";
    return `${date}_${part(user, 36, "unknown")}_${part(id, 32, "media")}.${extension}`;
  }

  function fileOf(item, now) {
    const url = cdn(item.video) ? item.video : item.image;
    return { url, name: nameOf({ url, isVideo: url === item.video, user: item.user, id: item.pk, takenAt: item.takenAt, now }) };
  }

  function storyFiles({ pageUrl, shown, records, now }) {
    const page = storyPage(pageUrl);
    if (!page) return [];
    const seen = describe(shown);
    const known = (Array.isArray(records) ? records : []).filter(
      (item) => typeof item?.pk === "string" && (cdn(item.video) || cdn(item.image)),
    );
    const reel = page.highlight ? known.filter((item) => item.reel === `highlight:${page.highlight}`) : [];

    const match =
      known.find((item) => item.pk === page.pk) ??
      known.find((item) => item.pk === seen.mediaId || item.assets?.some((asset) => seen.assets.includes(asset)));
    if (match) return [fileOf(match, now)];

    if (seen.direct) {
      const user = page.user ?? reel.find((item) => item.user)?.user;
      const id = page.pk ?? seen.mediaId ?? assetOf(seen.direct)?.replace(/\.\w+$/, "");
      return [{ url: seen.direct, name: nameOf({ url: seen.direct, isVideo: seen.isVideo, user, id, now }) }];
    }

    // As with a post: an item that cannot be told apart means the whole highlight.
    return reel.sort((a, b) => (a.takenAt ?? 0) - (b.takenAt ?? 0)).map((item) => fileOf(item, now));
  }

  // Why nothing was found, short enough for a notification: what was kept, and how the page
  // showed the media (blob: is a video played from pieces, with no address of its own).
  function storyMiss({ pageUrl, shown, records }) {
    const page = storyPage(pageUrl) ?? {};
    const known = (Array.isArray(records) ? records : []).filter((item) => typeof item?.pk === "string");
    const here = page.highlight
      ? known.filter((item) => item.reel === `highlight:${page.highlight}`).length
      : known.filter((item) => item.pk === page.pk).length;
    const kind = (src) => (!src ? "none" : src.startsWith("blob:") ? "blob" : cdn(src) ? "linked" : "elsewhere");
    const where = page.highlight ? "this highlight" : "this story";
    return `kept ${known.length}, ${where} ${here}, video ${kind(shown?.video?.src)}, photo ${kind(shown?.image?.src)}`;
  }

  // On a highlight the address stays the same from item to item: the item itself tells them apart.
  function storyWant(pageUrl, shown) {
    if (!storyPage(pageUrl)?.highlight) return null;
    const seen = describe(shown);
    if (seen.mediaId) return { mediaId: seen.mediaId };
    return seen.assets.length ? { asset: seen.assets[0] } : null;
  }

  globalThis.StashInstagramStory = { storyFiles, storyMiss, storyWant, storyPage };
  if (typeof module !== "undefined") module.exports = globalThis.StashInstagramStory;
})();
