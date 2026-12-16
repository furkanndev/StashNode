const test = require("node:test");
const assert = require("node:assert/strict");
const { storyFiles, storyWant } = require("../../extension/lib/instagram-story.js");

const IG = "https://www.instagram.com";
const CDN = "https://scontent-ist1-1.cdninstagram.com/v/t51.2885-15";
const VIDEO = "https://instagram.fist1-1.fna.fbcdn.net/o1/v/t16/f2/m69";
const NOW = Date.UTC(2026, 11, 16, 13, 0);
const HIGHLIGHT = IG + "/stories/highlights/17000000000000009/";

// As instagram-media.js keeps them.
const record = (pk, extra = {}) => ({
  pk,
  reel: "highlight:17000000000000009",
  user: "ana",
  takenAt: 1765900800, // 2025-12-16
  video: null,
  image: `${CDN}/${pk}_big_n.jpg?stp=s1080`,
  assets: [`${pk}_small_n.jpg`, `${pk}_big_n.jpg`],
  ...extra,
});
const clip = (pk, extra) =>
  record(pk, { video: `${VIDEO}/${pk}_high.mp4?efg=1`, assets: [`${pk}_big_n.jpg`, `${pk}_high.mp4`], ...extra });
const cached = (url, id) => `${url}&ig_cache_key=${encodeURIComponent(btoa(id) + ".3-ccb7-5")}`;

const files = (pageUrl, shown, records = []) => storyFiles({ pageUrl, shown, records, now: NOW });

test("a story is the item its address names, saved at its best", () => {
  const shown = { video: { src: "blob:https://www.instagram.com/1" }, image: null };
  assert.deepEqual(files(IG + "/stories/ana/3513/", shown, [record("3512"), clip("3513")]), [
    { url: `${VIDEO}/3513_high.mp4?efg=1`, name: "2025-12-16_ana_3513.mp4" },
  ]);
});

test("a highlight photo is found by the id in its address", () => {
  const shown = { video: null, image: { src: cached(`${CDN}/other_n.jpg?stp=s640`, "3512") } };
  assert.deepEqual(files(HIGHLIGHT, shown, [clip("3511"), record("3512")]), [
    { url: `${CDN}/3512_big_n.jpg?stp=s1080`, name: "2025-12-16_ana_3512.jpg" },
  ]);
});

test("a highlight video is found by its poster, never saved as the poster", () => {
  const shown = { video: { src: "blob:https://www.instagram.com/1", poster: `${CDN}/3513_big_n.jpg?stp=s320` }, image: null };
  assert.deepEqual(files(HIGHLIGHT, shown, [record("3512"), clip("3513")]), [
    { url: `${VIDEO}/3513_high.mp4?efg=1`, name: "2025-12-16_ana_3513.mp4" },
  ]);
});

test("a highlight item that cannot be told apart means the whole highlight, oldest first", () => {
  const shown = { video: { src: "blob:https://www.instagram.com/1" }, image: null };
  const records = [clip("3513", { takenAt: 1765900900 }), record("3512"), record("99", { reel: "highlight:5" })];
  assert.deepEqual(
    files(HIGHLIGHT, shown, records).map((file) => file.name),
    ["2025-12-16_ana_3512.jpg", "2025-12-16_ana_3513.mp4"],
  );
});

test("a video the page links directly is saved even before its data is known", () => {
  const shown = { video: { src: `${VIDEO}/abc_high.mp4?efg=1`, poster: `${CDN}/abc_n.jpg` }, image: null };
  assert.deepEqual(files(IG + "/stories/ana/3513/", shown), [
    { url: `${VIDEO}/abc_high.mp4?efg=1`, name: "2026-12-16_ana_3513.mp4" },
  ]);
});

test("a photo the page links directly is saved at its largest size", () => {
  const srcset = `${CDN}/p_n.jpg?stp=s640 640w, ${CDN}/p_n.jpg?stp=s1080 1080w, ${CDN}/p_n.jpg?stp=s320 320w`;
  const shown = { video: null, image: { src: `${CDN}/p_n.jpg?stp=s640`, srcset } };
  assert.deepEqual(files(IG + "/stories/ana/3512/", shown), [
    { url: `${CDN}/p_n.jpg?stp=s1080`, name: "2026-12-16_ana_3512.jpg" },
  ]);
});

test("a highlight saved straight from the page takes its owner from what is known", () => {
  const shown = { video: null, image: { src: cached(`${CDN}/p_n.jpg?stp=s640`, "777") } };
  assert.deepEqual(files(HIGHLIGHT, shown, [record("3512", { user: "can" })]), [
    { url: cached(`${CDN}/p_n.jpg?stp=s640`, "777"), name: "2026-12-16_can_777.jpg" },
  ]);
});

test("with nothing known about a video, nothing is saved", () => {
  const shown = { video: { src: "blob:https://www.instagram.com/1", poster: `${CDN}/x_n.jpg` }, image: null };
  assert.deepEqual(files(IG + "/stories/ana/3513/", shown), []);
});

test("files off Instagram's servers are never saved", () => {
  const shown = { video: null, image: { src: "https://evil.example/p.jpg" } };
  assert.deepEqual(files(IG + "/stories/ana/1/", shown), []);
  const forged = record("1", { image: "https://evil.example/p.jpg", reel: "1" });
  assert.deepEqual(files(IG + "/stories/ana/1/", { video: null, image: null }, [forged]), []);
});

test("only story and highlight pages are handled", () => {
  assert.deepEqual(files(IG + "/p/AAA/", { video: null, image: { src: `${CDN}/p_n.jpg` } }), []);
});

test("names follow the server's rules", () => {
  const shown = { video: null, image: null };
  const odd = record("3512", { user: "_çağla.ö_", reel: "1", image: `${CDN}/3512_n.webp?stp=s1080` });
  assert.deepEqual(files(IG + "/stories/x/3512/", shown, [odd]), [
    { url: `${CDN}/3512_n.webp?stp=s1080`, name: "2025-12-16_cagla.o_3512.webp" },
  ]);
  const plain = record("3512", { user: "", reel: "1", image: `${CDN}/3512?stp=s1080` });
  assert.equal(files(IG + "/stories/x/3512/", shown, [plain])[0].name, "2025-12-16_unknown_3512.jpg");
});

test("each highlight item gets a button of its own", () => {
  const image = (src) => ({ video: null, image: { src } });
  assert.deepEqual(storyWant(HIGHLIGHT, image(cached(`${CDN}/p_n.jpg?a=1`, "3512"))), { mediaId: "3512" });
  assert.deepEqual(storyWant(HIGHLIGHT, image(`${CDN}/p_n.jpg?a=1`)), { asset: "p_n.jpg" });
  assert.equal(storyWant(HIGHLIGHT, { video: { src: "blob:x" }, image: null }), null);
  assert.equal(storyWant(IG + "/stories/ana/3512/", image(`${CDN}/p_n.jpg`)), null); // its address says which
});

test("a story that cannot be found says what the page showed", () => {
  const { storyMiss } = require("../../extension/lib/instagram-story.js");
  const shown = { video: { src: "blob:https://www.instagram.com/1", poster: "" }, image: null };
  assert.equal(
    storyMiss({ pageUrl: HIGHLIGHT, shown, records: [record("3512", { reel: "highlight:5" })] }),
    "kept 1, this highlight 0, video blob, photo none",
  );
  assert.equal(
    storyMiss({ pageUrl: IG + "/stories/ana/3513/", shown: { video: null, image: { src: "https://evil.example/a.jpg" } }, records: [] }),
    "kept 0, this story 0, video none, photo elsewhere",
  );
});
