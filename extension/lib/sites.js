// The sites that get the download button, and whether the user has switched each one on.
(() => {
  const STASH_SITES = [
    { id: "instagram", name: "Instagram", host: "www.instagram.com" },
    { id: "youtube", name: "YouTube", host: "www.youtube.com" },
    { id: "x", name: "X", host: "x.com" },
    { id: "tiktok", name: "TikTok", host: "www.tiktok.com" },
    { id: "facebook", name: "Facebook", host: "www.facebook.com" },
  ];
  const siteOf = (hostname) => STASH_SITES.find((site) => site.host === hostname)?.id ?? null;
  // Stored as { x: false }; anything not switched off is on.
  const isSiteEnabled = (stored, id) => stored?.[id] !== false;

  Object.assign(globalThis, { STASH_SITES, siteOf, isSiteEnabled });
  if (typeof module !== "undefined") module.exports = { STASH_SITES, siteOf, isSiteEnabled };
})();
