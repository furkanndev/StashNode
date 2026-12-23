const test = require("node:test");
const assert = require("node:assert/strict");
const { readOptions, wantsFor, wantFor, isYouTube, sceneName, LANGUAGES } = require("../../extension/lib/youtube-options.js");

test("without settings only the video is saved, and scenes can be captured", () => {
  const options = readOptions(undefined, "tr-TR");
  assert.deepEqual(options, { save: "video", quality: "192", subtitles: false, language: "tr", cover: false, scene: true });
  assert.deepEqual(wantsFor(options), [null]);
});

test("subtitles start in the browser's language when it is on the list", () => {
  assert.equal(readOptions({}, "de").language, "de");
  assert.equal(readOptions({}, "xx-YY").language, "en");
});

test("broken stored values fall back", () => {
  const options = readOptions({ save: "wav", quality: "999", language: ".*", subtitles: "yes" }, "tr");
  assert.deepEqual([options.save, options.quality, options.language, options.subtitles], ["video", "192", "tr", false]);
});

test("each choice adds its own download, the main one first", () => {
  const options = readOptions({ save: "mp3", quality: "320", subtitles: true, language: "en", cover: true }, "tr");
  assert.deepEqual(wantsFor(options), [{ format: "mp3:320" }, { format: "subtitles:en" }, { format: "thumbnail" }]);
});

test("one kind can be asked for whatever the settings save", () => {
  const options = readOptions({ quality: "128", language: "fr" }, "tr");
  assert.deepEqual(["mp3", "subtitles", "thumbnail"].map((kind) => wantFor(kind, options).format), ["mp3:128", "subtitles:fr", "thumbnail"]);
});

test("the server knows every language on the list", () => {
  for (const language of LANGUAGES) assert.match(language, /^[a-z]{2,3}$/);
});

test("only youtube addresses follow the youtube settings", () => {
  for (const url of ["https://www.youtube.com/watch?v=a", "https://youtu.be/a", "https://m.youtube.com/shorts/a"]) assert.ok(isYouTube(url), url);
  for (const url of ["https://x.com/youtube.com", "https://notyoutube.com/", "nothing"]) assert.ok(!isYouTube(url), url);
});

test("a scene is named after the video and its time", () => {
  assert.equal(sceneName("(3) Kedi: nasıl? - YouTube", 125.9), "Kedi nasıl 2m05s.png");
  assert.equal(sceneName("Uzun - YouTube", 3723), "Uzun 1h02m03s.png");
  assert.equal(sceneName("YouTube", 0), "YouTube 0m00s.png");
  assert.equal(sceneName("???", NaN), "video 0m00s.png");
});
