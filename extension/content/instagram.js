// Reads the page around a hovered element and asks which post, and which slide of it, it is.
startStashButton((media) => {
  const box = media.getBoundingClientRect();
  const article = media.closest("article");
  const linkHref = media.closest("a")?.getAttribute("href") ?? null;
  const url = findInstagramLink({
    pageUrl: location.href,
    linkHref,
    inArticle: article !== null,
    timeHrefs: article
      ? [...article.querySelectorAll("a[href] time")].map((time) => time.closest("a").getAttribute("href"))
      : [],
    coversCenterX: box.left <= window.innerWidth / 2 && box.right >= window.innerWidth / 2,
    coversCenterY: box.top <= window.innerHeight / 2 && box.bottom >= window.innerHeight / 2,
  });
  if (!url) return null;
  // A thumbnail that links to a post stands for the whole post.
  if (linkHref && /\/(p|reel|tv)\//.test(linkHref)) return { url, want: null };
  // A video slide has an image laid over it, so look at the whole slide.
  const slide = media.closest("li");
  const want = findInstagramSlide({
    src: media.currentSrc || media.src,
    isVideo: media.tagName === "VIDEO" || Boolean(slide?.querySelector("video")),
    transform: slide?.style.transform,
    width: slide?.getBoundingClientRect().width || box.width,
  });
  return { url, want };
});
