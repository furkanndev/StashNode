// Reads the page around a hovered element and asks which video it is. The player itself is the
// target: before playback starts YouTube keeps the <video> element off screen.
(() => {
  let options;
  const read = (stored) => (options = StashYouTubeOptions.readOptions(stored, chrome.i18n.getUILanguage()));
  read();
  chrome.storage.local.get("youtube").then(({ youtube }) => read(youtube));
  chrome.storage.onChanged.addListener((changes, area) => {
    if (area === "local" && changes.youtube) read(changes.youtube.newValue);
  });

  const t = (key) => chrome.i18n.getMessage(key);
  const LABELS = {
    video: { label: t("pickVideo"), icon: "video" },
    mp3: { label: t("pickMp3"), icon: "sound" },
    subtitles: { label: t("pickSubtitles"), icon: "subtitles" },
    thumbnail: { label: t("pickCover"), icon: "image" },
    scene: { label: t("pickScene"), icon: "camera" },
  };

  // The picture on screen in the video's own size, without the player's controls.
  function capture(video) {
    if (!video.videoWidth) return { files: [] }; // the video went away under the open menu
    const canvas = document.createElement("canvas");
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
    canvas.getContext("2d").drawImage(video, 0, 0);
    const name = StashYouTubeOptions.sceneName(document.title, video.currentTime);
    return { files: [{ url: canvas.toDataURL("image/png"), name }] };
  }

  startStashButton((media) => {
    const box = media.getBoundingClientRect();
    const player = media.closest("#movie_player, #shorts-player");
    const url = findYouTubeLink({
      pageUrl: location.href,
      linkHref: media.closest("a[href]")?.getAttribute("href") ?? null,
      player: player?.id ?? null,
      coversCenterY: box.top <= window.innerHeight / 2 && box.bottom >= window.innerHeight / 2,
    });
    if (!url) return null;
    const video = player?.querySelector("video");
    const ready = video?.videoWidth > 0 && video.readyState >= 2;
    const choices = StashYouTubeOptions.choicesFor(options, ready ? () => capture(video) : null);
    return { url, choices: choices.map((choice) => ({ ...choice, ...LABELS[choice.id] })) };
  }, "#movie_player, #shorts-player, img");
})();
