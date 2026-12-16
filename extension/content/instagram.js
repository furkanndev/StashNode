// Reads the page around a hovered element and asks which post, and which slide of it, it is.
const { storyFiles, storyMiss, storyWant, storyPage } = StashInstagramStory;

// What content/instagram-media.js, in the page itself, kept of the stories the page loaded.
// It answers at once, from inside dispatchEvent.
function pageMedia() {
  let records = [];
  const take = (event) => {
    try {
      records = JSON.parse(event.detail);
    } catch {
      records = [];
    }
  };
  document.addEventListener("stashnode-instagram-media", take);
  document.dispatchEvent(new CustomEvent("stashnode-instagram-rescan"));
  document.removeEventListener("stashnode-instagram-media", take);
  return records;
}

// A story's video may sit under a photo laid over it: look for a video at the same spot,
// whatever the pointer reaches.
function videoAt(box) {
  const x = box.left + box.width / 2;
  const y = box.top + box.height / 2;
  return [...document.querySelectorAll("video")].find((video) => {
    const area = video.getBoundingClientRect();
    const inside = area.left <= x && area.right >= x && area.top <= y && area.bottom >= y;
    return inside && area.width > 0 && video.checkVisibility?.({ visibilityProperty: true, checkVisibilityCSS: true }) !== false;
  });
}

// Stories are shown only to a signed-in viewer, and that session stays in this browser: they
// are saved from the page itself, never through the server.
function storyTarget(url, media, box) {
  const video = media.tagName === "VIDEO" ? media : videoAt(box);
  const shown = {
    video: video ? { src: video.currentSrc || video.src, poster: video.poster } : null,
    image: media.tagName === "IMG" ? { src: media.currentSrc || media.src, srcset: media.srcset } : null,
  };
  return {
    url,
    want: storyWant(url, shown),
    files: () => {
      const records = pageMedia();
      const files = storyFiles({ pageUrl: url, shown, records, now: Date.now() });
      return { files, detail: files.length ? undefined : storyMiss({ pageUrl: url, shown, records }) };
    },
  };
}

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
  if (storyPage(url)) return storyTarget(url, media, box);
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
