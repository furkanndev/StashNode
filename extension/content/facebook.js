// Reads the page around a hovered element and asks which video or photo it is.
startStashButton(
  (media) => {
    const box = media.getBoundingClientRect();
    const [x, y] = [box.left + box.width / 2, box.top + box.height / 2];
    // The post (or comment) holding the media; its links say where it lives. Comments under it are
    // articles of their own, and what they link to is not this post.
    const ARTICLE = '[role="article"], [aria-posinset]';
    const post = media.closest(ARTICLE);
    const own = post ? [...post.querySelectorAll("a[href]")].filter((link) => link.closest(ARTICLE) === post) : [];
    return findFacebookTarget({
      pageUrl: location.href,
      linkHref: media.closest("a[href]")?.getAttribute("href") ?? null,
      postHrefs: own.map((link) => link.getAttribute("href")),
      // A video has pictures laid over it before it plays.
      isVideo: media.tagName === "VIDEO" || document.elementsFromPoint(x, y).some((e) => e.tagName === "VIDEO"),
      coversCenter: box.top <= window.innerHeight / 2 && box.bottom >= window.innerHeight / 2,
    });
  },
  undefined,
  { covered: findCoveredMedia },
);
