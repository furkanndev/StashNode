// Which tweet, and which of its photos or videos, does a hovered element belong to?
// Returns { url, want } or null when unsure.
(() => {
  const ORIGIN = "https://x.com";
  const STATUS = /^\/(\w+)\/status\/(\d+)(?:\/(?:photo|video)\/([1-4]))?$/;
  const TWEET_MEDIA = /\/(media|tweet_video|tweet_video_thumb|amplify_video_thumb|ext_tw_video_thumb)\//;

  function status(href) {
    let url;
    try {
      url = new URL(href, ORIGIN);
    } catch {
      return null;
    }
    const match = url.origin === ORIGIN && url.pathname.match(STATUS);
    return match ? { url: `${ORIGIN}/${match[1]}/status/${match[2]}`, number: match[3] ? Number(match[3]) : null } : null;
  }

  // The one value all these share, or null.
  const only = (values) => (new Set(values).size === 1 ? values[0] : null);

  function findXTarget(seen) {
    const video = seen.isVideoElement || /video_thumb|tweet_video\//.test(seen.src);
    if (!video && !TWEET_MEDIA.test(seen.src)) return null; // avatar, link preview, emoji

    // A photo or video has its own numbered link on or around its tile.
    const tiles = seen.tileHrefs.map(status).filter((link) => link?.number);
    if (tiles.length) {
      const href = only(seen.tileHrefs);
      const tile = href && status(href);
      if (!tile) return null;
      // Outside a tweet it is a thumbnail in a grid and stands for the whole post.
      return { url: tile.url, want: seen.inArticle ? { index: tile.number - 1 } : null };
    }
    if (seen.wrapHref) {
      const wrap = status(seen.wrapHref); // a card quoting another tweet
      return wrap && { url: wrap.url, want: null };
    }
    if (seen.inQuote) return null;
    if (seen.inArticle) {
      const own = status(seen.timeHrefs[0] ?? only(seen.plainHrefs.map((href) => status(href)?.url)));
      return own && { url: own.url, want: video ? { video: true, index: null } : null };
    }
    const viewer = seen.inDialog ? status(seen.pageUrl) : null;
    return viewer?.number ? { url: viewer.url, want: { index: viewer.number - 1 } } : null;
  }

  globalThis.findXTarget = findXTarget;
  if (typeof module !== "undefined") module.exports = { findXTarget };
})();
