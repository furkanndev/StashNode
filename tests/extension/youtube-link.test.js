const test = require("node:test");
const assert = require("node:assert/strict");
const { findYouTubeLink } = require("../../extension/lib/youtube-link.js");

const YT = "https://www.youtube.com";
const WATCH = YT + "/watch?v=dQw4w9WgXcQ";

function find(overrides) {
  return findYouTubeLink({ linkHref: null, player: null, coversCenterY: true, ...overrides });
}

const cases = [
  ["main player on a watch page", { pageUrl: WATCH + "&list=PL1&t=3s", player: "movie_player" }, WATCH],
  ["shorts player", { pageUrl: YT + "/shorts/abcdefghijk", player: "shorts-player" }, YT + "/shorts/abcdefghijk"],
  ["neighbouring short", { pageUrl: YT + "/shorts/abcdefghijk", player: "shorts-player", coversCenterY: false }, null],
  ["thumbnail link beats the page", { pageUrl: WATCH, linkHref: "/watch?v=BBBBBBBBBBB&pp=x" }, YT + "/watch?v=BBBBBBBBBBB"],
  ["shorts thumbnail", { pageUrl: YT + "/", linkHref: "/shorts/CCCCCCCCCCC" }, YT + "/shorts/CCCCCCCCCCC"],
  ["hover preview or ad outside the player", { pageUrl: WATCH, player: null }, null],
  ["mini player on the home page", { pageUrl: YT + "/", player: "movie_player" }, null],
  ["a link wrapped around the main player is ignored", { pageUrl: WATCH, player: "movie_player", linkHref: "/watch?v=BBBBBBBBBBB" }, WATCH],
  ["channel link", { pageUrl: YT + "/", linkHref: "/@someone" }, null],
  ["link to another site", { pageUrl: YT + "/", linkHref: "https://evil.example/watch?v=BBBBBBBBBBB" }, null],
];

for (const [name, input, expected] of cases) {
  test(name, () => assert.equal(find(input), expected));
}
