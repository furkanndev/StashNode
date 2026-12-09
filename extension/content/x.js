// Reads the page around a hovered element and asks which tweet, and which part of it, it is.
(() => {
  const STATUS_LINKS = 'a[href*="/status/"]';
  const linksIn = (element) => [
    ...(element.matches(STATUS_LINKS) ? [element] : []),
    ...element.querySelectorAll(STATUS_LINKS),
  ];
  const hrefs = (links) => links.map((link) => link.getAttribute("href"));

  // The numbered photo link sits on the tile or beside the picture, depending on the version
  // of the site. Only look as far as the tile: beyond it are the other pictures' links.
  function tileLinks(media, article) {
    const box = media.getBoundingClientRect();
    for (let element = media; element && element !== article; element = element.parentElement) {
      const size = element.getBoundingClientRect();
      if (size.width > box.width * 1.2 || size.height > box.height * 1.2) break;
      const numbered = linksIn(element).filter((link) => /\/(photo|video)\/\d/.test(link.getAttribute("href")));
      if (numbered.length) return hrefs(numbered);
    }
    return [];
  }

  globalThis.stashXTarget = (media) => {
    const article = media.closest("article");
    // A quoted tweet may be an article of its own inside the outer one: keep their links apart,
    // and skip the empty link laid over the whole quote card.
    const links = article
      ? [...article.querySelectorAll(STATUS_LINKS)].filter(
          (link) => link.closest("article") === article && link.textContent.trim(),
        )
      : [];
    const card = media.closest('div[role="link"]');
    return findXTarget({
      pageUrl: location.href,
      src: media.currentSrc || media.src || media.poster || "",
      isVideoElement: media.tagName === "VIDEO",
      tileHrefs: tileLinks(media, article),
      wrapHref: media.closest("a")?.getAttribute("href") ?? null,
      timeHrefs: hrefs(links.filter((link) => link.querySelector("time"))),
      // The tweet's own links hold no picture; the "source" badge on a reused video does.
      plainHrefs: hrefs(links.filter((link) => !link.querySelector("img, video, time"))),
      inArticle: article !== null,
      // A quote card without its own article has no link of its own to download from.
      inQuote: Boolean(card && article?.contains(card)),
      inDialog: media.closest('[role="dialog"]') !== null,
    });
  };
  // Tiles of a three or four photo tweet are low; findXTarget already rejects avatars and cards.
  startStashButton(globalThis.stashXTarget, undefined, { minSize: 100, covered: findCoveredMedia });
})();
