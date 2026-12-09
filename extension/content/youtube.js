// Reads the page around a hovered element and asks which video it is. The player itself is the
// target: before playback starts YouTube keeps the <video> element off screen.
startStashButton((media) => {
  const box = media.getBoundingClientRect();
  const url = findYouTubeLink({
    pageUrl: location.href,
    linkHref: media.closest("a[href]")?.getAttribute("href") ?? null,
    player: media.closest("#movie_player, #shorts-player")?.id ?? null,
    coversCenterY: box.top <= window.innerHeight / 2 && box.bottom >= window.innerHeight / 2,
  });
  return url ? { url, want: null } : null;
}, "#movie_player, #shorts-player, img");
