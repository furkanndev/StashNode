// What can be saved from a YouTube video: picked on the download button's menu, with the details
// and extras chosen on the settings page. Those are stored as `youtube`. The format names are the
// server's: "mp3:192", "subtitles:tr", "thumbnail".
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
      quality: QUALITIES.includes(stored?.quality) ? stored.quality : "192",
      subtitles: stored?.subtitles === true,
      language: [stored?.language, own].find((language) => LANGUAGES.includes(language)) ?? "en",
      cover: stored?.cover === true,
    };
  }

  // kind: "mp3" | "subtitles" | "thumbnail"
  function wantFor(kind, options) {
    const detail = { mp3: options.quality, subtitles: options.language }[kind];
    return { format: detail ? `${kind}:${detail}` : kind };
  }

  // The menu of the download button. capture() answers the scene on screen; null where no video
  // is showing. A want of null is the video, as on other sites.
  function choicesFor(options, capture) {
    return [
      { id: "video", want: null },
      { id: "mp3", want: wantFor("mp3", options) },
      { id: "subtitles", want: wantFor("subtitles", options) },
      { id: "thumbnail", want: wantFor("thumbnail", options) },
      ...(capture ? [{ id: "scene", files: capture }] : []),
    ];
  }

  // Everything one pick saves, the picked file first: subtitles and the cover come along with
  // the video or its sound, but nothing comes along with them.
  function wantsFor(options, main = null) {
    if (/^(subtitles|thumbnail)/.test(main?.format ?? "")) return [main];
    return [
      main,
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

  globalThis.StashYouTubeOptions = { QUALITIES, LANGUAGES, readOptions, wantFor, choicesFor, wantsFor, isYouTube, sceneName };
  if (typeof module !== "undefined") module.exports = globalThis.StashYouTubeOptions;
})();
