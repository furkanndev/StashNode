// Which YouTube video does a hovered element belong to? Returns null when unsure.
(() => {
  const ORIGIN = "https://www.youtube.com";

  function videoLink(href, base) {
    let url;
    try {
      url = new URL(href, base);
    } catch {
      return null;
    }
    if (url.hostname !== "www.youtube.com") return null;
    const short = url.pathname.match(/^\/shorts\/([\w-]{11})$/);
    if (short) return `${ORIGIN}/shorts/${short[1]}`;
    const id = url.pathname === "/watch" ? url.searchParams.get("v") : null;
    return id && /^[\w-]{11}$/.test(id) ? `${ORIGIN}/watch?v=${id}` : null;
  }

  // player is the id of the player holding the hovered video: the page address only names
  // what plays in the main or Shorts player, not hover previews.
  function findYouTubeLink({ pageUrl, linkHref, player, coversCenterY }) {
    // The players come first: the watch page can wrap its own player in a thumbnail link.
    if (player === "movie_player") return videoLink(pageUrl);
    if (player === "shorts-player") return coversCenterY ? videoLink(pageUrl) : null;
    return linkHref ? videoLink(linkHref, pageUrl) : null;
  }

  globalThis.findYouTubeLink = findYouTubeLink;
  if (typeof module !== "undefined") module.exports = { findYouTubeLink };
})();
