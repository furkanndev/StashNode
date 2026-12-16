const test = require("node:test");
const assert = require("node:assert/strict");
const { collect, parse } = require("../../extension/content/instagram-media.js");

const CDN = "https://scontent-ist1-1.cdninstagram.com/v/t51.2885-15";
const VIDEO = "https://instagram.fist1-1.fna.fbcdn.net/o1/v/t16/f2/m69";

const photo = (pk, extra = {}) => ({
  id: `${pk}_42`,
  pk: Number(pk), // large ids lose digits as JSON numbers: the string id is the one to trust
  taken_at: 1765900800,
  image_versions2: {
    candidates: [
      { url: `${CDN}/${pk}_small_n.jpg?stp=s320`, width: 320, height: 568 },
      { url: `${CDN}/${pk}_big_n.jpg?stp=s1080`, width: 1080, height: 1920 },
    ],
  },
  ...extra,
});

const clip = (pk) =>
  photo(pk, {
    video_versions: [
      { url: `${VIDEO}/${pk}_low.mp4?efg=1`, width: 480, height: 852 },
      { url: `${VIDEO}/${pk}_high.mp4?efg=1`, width: 720, height: 1280 },
    ],
  });

test("a highlight's items are kept with the highlight and its owner", () => {
  const answer = {
    data: {
      xdt_api__v1__feed__reels_media__connection: {
        edges: [{ node: { id: "highlight:17000000000000009", user: { username: "ana" }, items: [photo("3512"), clip("3513")] } }],
      },
    },
  };
  assert.deepEqual(collect(answer), [
    {
      pk: "3512",
      reel: "highlight:17000000000000009",
      user: "ana",
      takenAt: 1765900800,
      video: null,
      image: `${CDN}/3512_big_n.jpg?stp=s1080`,
      assets: ["3512_small_n.jpg", "3512_big_n.jpg"],
    },
    {
      pk: "3513",
      reel: "highlight:17000000000000009",
      user: "ana",
      takenAt: 1765900800,
      video: `${VIDEO}/3513_high.mp4?efg=1`,
      image: `${CDN}/3513_big_n.jpg?stp=s1080`,
      assets: ["3513_small_n.jpg", "3513_big_n.jpg", "3513_low.mp4", "3513_high.mp4"],
    },
  ]);
});

test("an item's own user wins over the reel's", () => {
  const [item] = collect({ id: "77", user: { username: "ana" }, items: [photo("1", { user: { username: "can" } })] });
  assert.equal(item.user, "can");
  assert.equal(item.reel, "77");
});

test("media outside a story reel, such as feed posts, is left alone", () => {
  assert.deepEqual(collect({ items: [photo("1")] }), []);
  assert.deepEqual(collect({ media: photo("2") }), []);
});

test("files off Instagram's servers are never kept", () => {
  const item = photo("5", {
    image_versions2: { candidates: [{ url: "https://evil.example/5.jpg", width: 9999, height: 9999 }] },
    video_versions: [{ url: "http://scontent.cdninstagram.com/5.mp4", width: 720, height: 1280 }],
  });
  assert.deepEqual(collect({ id: "1", items: [item] }), []);
});

test("an id only given as a large number is not guessed", () => {
  const item = photo("1");
  delete item.id;
  item.pk = 3512345678901234567;
  assert.deepEqual(collect({ id: "1", items: [item] }), []);
  item.pk = "3512345678901234567";
  assert.equal(collect({ id: "1", items: [item] })[0].pk, "3512345678901234567");
});

test("answers are read with their guard and one document per line", () => {
  assert.deepEqual(parse('for (;;);{"a":1}'), [{ a: 1 }]);
  assert.deepEqual(parse('{"a":1}\n{"b":2}\nnot json'), [{ a: 1 }, { b: 2 }]);
  assert.deepEqual(parse("<html>"), []);
});

// Runs the watcher as the page would, against a stand-in page.
function page({ scripts = [], fetch } = {}) {
  const fs = require("node:fs");
  const path = require("node:path");
  const vm = require("node:vm");
  const source = fs.readFileSync(path.join(__dirname, "../../extension/content/instagram-media.js"), "utf8");
  const document = new EventTarget();
  document.querySelectorAll = () => scripts.map((textContent) => ({ textContent }));
  const answers = {};
  const window = {
    fetch:
      fetch ??
      (async (url) => {
        const response = new Response(answers[url] ?? "{}");
        Object.defineProperty(response, "url", { value: url });
        return response;
      }),
  };
  class XMLHttpRequest extends EventTarget {
    responseType = "";
    send() {
      this.responseURL = this.url;
      this.responseText = answers[this.url] ?? "{}";
      queueMicrotask(() => this.dispatchEvent(new Event("load")));
    }
  }
  const location = new URL("https://www.instagram.com/stories/highlights/987/");
  vm.runInNewContext(source, { window, document, XMLHttpRequest, location, URL, CustomEvent, JSON });
  const kept = () => {
    let detail = null;
    const take = (event) => (detail = event.detail);
    document.addEventListener("stashnode-instagram-media", take);
    document.dispatchEvent(new CustomEvent("stashnode-instagram-rescan"));
    document.removeEventListener("stashnode-instagram-media", take);
    return JSON.parse(detail).map((item) => item.pk);
  };
  return { window, XMLHttpRequest, answers, kept };
}

const reelText = (...pks) => JSON.stringify({ data: { reel: { id: "highlight:987", items: pks.map((pk) => photo(pk)) } } });
const settle = () => new Promise((resolve) => setTimeout(resolve, 0));

test("story answers the page fetches are kept, and the page still reads them whole", async () => {
  const env = page();
  env.answers["https://www.instagram.com/graphql/query"] = reelText("11", "12");
  const response = await env.window.fetch("https://www.instagram.com/graphql/query", { method: "POST" });
  assert.deepEqual(JSON.parse(await response.text()).data.reel.items.length, 2);
  await settle();
  assert.deepEqual(env.kept(), ["11", "12"]);
});

test("story answers that come by XMLHttpRequest are kept", async () => {
  const env = page();
  env.answers["/api/v1/feed/reels_media/?reel_ids=highlight:987"] = reelText("21");
  const request = new env.XMLHttpRequest();
  request.url = "/api/v1/feed/reels_media/?reel_ids=highlight:987";
  request.send();
  await settle();
  assert.deepEqual(env.kept(), ["21"]);
});

test("answers from other places are not read", async () => {
  const env = page();
  env.answers["https://evil.example/graphql/query"] = reelText("31");
  env.answers["https://www.instagram.com/stories/highlights/987/"] = reelText("32");
  await env.window.fetch("https://evil.example/graphql/query");
  await env.window.fetch("https://www.instagram.com/stories/highlights/987/");
  await settle();
  assert.deepEqual(env.kept(), []);
});

test("a story opened by its address is found in the page's own data", () => {
  const env = page({ scripts: [reelText("41"), "not json"] });
  assert.deepEqual(env.kept(), ["41"]);
});

test("a request that fails still fails for the page, with its own error", async () => {
  const env = page({ fetch: async () => Promise.reject(new Error("offline")) });
  await assert.rejects(env.window.fetch("https://www.instagram.com/graphql/query"), /offline/);
  await settle();
  assert.deepEqual(env.kept(), []);
});
