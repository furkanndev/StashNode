// What the download button saves from a YouTube video, as chosen on the settings page. Stored
// as `youtube`. The format names are the server's: "mp3:192", "subtitles:tr", "thumbnail".
(() => {
  const api = typeof module !== "undefined" ? require("./api.js") : globalThis.StashApi;
  const QUALITIES = ["128", "192", "320"];
  const LANGUAGES = [
    "tr", "en", "de", "fr", "es", "it", "pt", "nl", "sv", "pl", "ro", "el", "ru", "uk", "az",
    "ar", "fa", "hi", "id", "ja", "ko",
  ];

  function readOptions(stored, uiLanguage) {
    const own = String(uiLanguage ?? "").split(/[-_]/)[0];
    return {
      save: stored?.save === "mp3" ? "mp3" : "video",
      quality: QUALITIES.includes(stored?.quality) ? stored.quality : "192",
      subtitles: stored?.subtitles === true,
      language: [stored?.language, own].find((language) => LANGUAGES.includes(language)) ?? "en",
      cover: stored?.cover === true,
      scene: stored?.scene !== false,
    };
  }

  // kind: "mp3" | "subtitles" | "thumbnail"
  function wantFor(kind, options) {
    const detail = { mp3: options.quality, subtitles: options.language }[kind];
    return { format: detail ? `${kind}:${detail}` : kind };
  }

  // Everything one press saves, the main file first. null is the video, as on other sites.
  function wantsFor(options) {
    return [
      options.save === "mp3" ? wantFor("mp3", options) : null,
      ...(options.subtitles ? [wantFor("subtitles", options)] : []),
      ...(options.cover ? [wantFor("thumbnail", options)] : []),
    ];
  }

  function isYouTube(url) {
    return URL.canParse(url) && /^((www|m|music)\.)?youtube\.com$|^youtu\.be$/.test(new URL(url).hostname);
  }

  function sceneName(pageTitle, seconds) {
    const title = pageTitle.replace(/^\(\d+\)\s*/, "").replace(/ - YouTube$/, "");
    const whole = Math.floor(seconds) || 0;
    const two = (number) => String(number).padStart(2, "0");
    const [h, m, s] = [Math.floor(whole / 3600), Math.floor(whole / 60) % 60, whole % 60];
    return `${api.fileStem(title) || "video"} ${h ? `${h}h${two(m)}` : m}m${two(s)}s.png`;
  }

  globalThis.StashYouTubeOptions = { QUALITIES, LANGUAGES, readOptions, wantFor, wantsFor, isYouTube, sceneName };
  if (typeof module !== "undefined") module.exports = globalThis.StashYouTubeOptions;
})();
