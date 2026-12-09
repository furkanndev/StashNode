// Which Instagram post does a hovered video or photo belong to?
// Returns null when unsure: sending the wrong post is worse than showing no button.
(() => {
  const ORIGIN = "https://www.instagram.com";

  function parse(href, base) {
    if (!href) return null;
    let url;
    try {
      url = new URL(href, base);
    } catch {
      return null;
    }
    return url.hostname.replace(/^www\./, "") === "instagram.com" ? url : null;
  }

  function postLink(href, base) {
    const url = parse(href, base);
    if (!url) return null;
    const parts = url.pathname.split("/").filter(Boolean);
    const at = ["p", "reel", "reels", "tv"].includes(parts[0]) ? 0 : 1;
    const kind = parts[at];
    const code = parts[at + 1];
    if (!["p", "reel", "reels", "tv"].includes(kind) || !code || code === "audio") return null;
    return `${ORIGIN}/${kind === "reels" ? "reel" : kind}/${code}/`;
  }

  function storyLink(url) {
    const match = url.pathname.match(/^\/stories\/([^/]+)\/(\d+)\/?$/);
    return match ? `${ORIGIN}/stories/${match[1]}/${match[2]}/` : null;
  }

  function findInstagramLink({ pageUrl, linkHref, inArticle, timeHrefs, coversCenterX, coversCenterY }) {
    const wrapped = postLink(linkHref, pageUrl);
    if (wrapped) return wrapped;

    if (inArticle) {
      const stamped = new Set(timeHrefs.map((href) => postLink(href, pageUrl)).filter(Boolean));
      if (stamped.size) return stamped.size === 1 ? [...stamped][0] : null;
    }

    const page = parse(pageUrl);
    if (!page) return null;
    const story = storyLink(page);
    if (story) return coversCenterX && coversCenterY ? story : null;

    // On the home feed the page URL names no post; on /reels/ it names only the centered video.
    if (page.pathname.startsWith("/reels/") && !coversCenterY) return null;
    return postLink(pageUrl);
  }

  // Which slide of a post is on screen? Photo addresses carry the media id the server puts in
  // the file name; video slides only reveal their position, as the slide's translateX.
  function findInstagramSlide({ src, isVideo, transform, width }) {
    if (isVideo) {
      const offset = transform?.match(/translateX\((\d+(?:\.\d+)?)px\)/);
      return { video: true, index: offset && width ? Math.round(offset[1] / width) : null };
    }
    try {
      const id = atob(new URL(src).searchParams.get("ig_cache_key").split(".")[0]);
      return /^\d+$/.test(id) ? { mediaId: id } : null;
    } catch {
      return null;
    }
  }

  globalThis.findInstagramLink = findInstagramLink;
  globalThis.findInstagramSlide = findInstagramSlide;
  if (typeof module !== "undefined") module.exports = { findInstagramLink, findInstagramSlide };
})();
