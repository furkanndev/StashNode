// Reads the page around a hovered element and asks which post, and which slide of it, it is.
startStashButton(
  (media) => {
    const box = media.getBoundingClientRect();
    // The article, not the media card inside it: the author's avatar sits outside the card.
    const card = media.closest("article");
    const player = media.closest('[id^="xgwrapper-"]') ?? card?.querySelector('[id^="xgwrapper-"]');
    return findTikTokTarget({
      pageUrl: location.href,
      linkHref: media.closest("a[href]")?.getAttribute("href") ?? null,
      wrapperId: player?.id ?? null,
      authorHref: card?.querySelector('a[data-e2e="video-author-avatar"]')?.getAttribute("href") ?? null,
      slideIndex: media.closest(".swiper-slide")?.getAttribute("data-swiper-slide-index") ?? null,
      coversCenterY: box.top <= window.innerHeight / 2 && box.bottom >= window.innerHeight / 2,
    });
  },
  undefined,
  // Suggested videos beside a post are narrow, and their pictures are hidden from the pointer.
  { minSize: 150, covered: findCoveredMedia },
);
