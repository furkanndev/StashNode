// Which TikTok post does a hovered element belong to? Returns { url, want } or null when unsure.
(() => {
  const ORIGIN = "https://www.tiktok.com";
  const POST = /^\/@([\w.-]*)\/(video|photo)\/(\d+)$/;

  function post(href) {
    let url;
    try {
      url = new URL(href, ORIGIN);
    } catch {
      return null;
    }
    const match = url.origin === ORIGIN && url.pathname.match(POST);
    return match ? { url: `${ORIGIN}/@${match[1]}/${match[2]}/${match[3]}`, user: match[1], kind: match[2] } : null;
  }

  function findTikTokTarget({ pageUrl, linkHref, wrapperId, authorHref, slideIndex, coversCenterY }) {
    const linked = linkHref ? post(linkHref) : null;
    if (linked) return { url: linked.url, want: null };

    const author = authorHref?.match(/^\/@([\w.-]+)$/)?.[1] ?? null;
    // The video player's id ends in the post number. The author may be missing from the page;
    // TikTok accepts the address without one.
    const id = wrapperId?.match(/^xgwrapper-\d+-(\d{15,22})$/)?.[1];
    if (id) return { url: `${ORIGIN}/@${author ?? ""}/video/${id}`, want: null };

    // A photo post carries no number of its own: only the address bar names it, and it follows
    // whatever is in the middle of the screen.
    const page = post(pageUrl);
    if (page?.kind !== "photo" || slideIndex == null || !coversCenterY) return null;
    if (author && author !== page.user) return null;
    return { url: page.url, want: { index: Number(slideIndex) } };
  }

  globalThis.findTikTokTarget = findTikTokTarget;
  if (typeof module !== "undefined") module.exports = { findTikTokTarget };
})();
