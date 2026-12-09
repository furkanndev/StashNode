// Which Facebook video or photo does a hovered element belong to? Returns { url, want } or null
// when unsure. The addresses mirror what the server accepts.
(() => {
  const ORIGIN = "https://www.facebook.com";

  function permalink(href) {
    let url;
    try {
      url = new URL(href, ORIGIN);
    } catch {
      return null;
    }
    if (url.origin !== ORIGIN || url.searchParams.has("comment_id")) return null;
    const parts = url.pathname.split("/").filter(Boolean);
    const [head, second] = parts;
    const last = parts[parts.length - 1] ?? "";
    const number = (name) => url.searchParams.get(name)?.match(/^\d+$/)?.[0];
    const at = (kind, path) => ({ kind, url: `${ORIGIN}${path}` });

    if (head === "reel" && /^\d+$/.test(second ?? "")) return at("video", `/reel/${second}`);
    if ((head === "watch" || head === "video.php") && number("v")) return at("video", `/watch/?v=${number("v")}`);
    if ((head === "photo" || head === "photo.php") && number("fbid")) return at("photo", `/photo/?fbid=${number("fbid")}`);
    if (head === "permalink.php" || head === "story.php") {
      const story = url.searchParams.get("story_fbid")?.match(/^\w+$/)?.[0];
      return story && number("id") ? at("post", `/permalink.php?story_fbid=${story}&id=${number("id")}`) : null;
    }
    if (head === "groups") {
      const post = parts.length >= 4 && (parts[2] === "posts" || parts[2] === "permalink");
      return post ? at("post", `/groups/${second}/${parts[2]}/${last}`) : null;
    }
    if (parts.length < 3) return null;
    if (second === "videos" && /^\d+$/.test(last)) return at("video", `/watch/?v=${last}`);
    if (second === "photos" && /^\d+$/.test(last)) return at("photo", `/photo/?fbid=${last}`);
    if (second === "posts") return at("post", `/${head}/posts/${last}`);
    return null;
  }

  // The one address of this kind among the links, or null.
  function only(links, kind) {
    const urls = new Set(links.filter((link) => link.kind === kind).map((link) => link.url));
    return urls.size === 1 ? [...urls][0] : null;
  }

  function findFacebookTarget({ pageUrl, linkHref, postHrefs, isVideo, coversCenter }) {
    const found = (url) => (url ? { url, want: null } : null);
    const linked = linkHref ? permalink(linkHref) : null;
    if (linked) return found(linked.url);

    const links = postHrefs.map(permalink).filter(Boolean);
    if (links.length) {
      // A picture in a post has its own link; without one it is a preview of something else.
      if (!isVideo) return null;
      return found(links.some((link) => link.kind === "video") ? only(links, "video") : only(links, "post"));
    }

    const page = coversCenter ? permalink(pageUrl) : null;
    if (!page) return null;
    return found((isVideo ? page.kind !== "photo" : page.kind === "photo") ? page.url : null);
  }

  globalThis.findFacebookTarget = findFacebookTarget;
  if (typeof module !== "undefined") module.exports = { findFacebookTarget };
})();
