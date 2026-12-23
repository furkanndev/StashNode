const test = require("node:test");
const assert = require("node:assert/strict");
const { createTracker } = require("../../extension/lib/tracker.js");

const POST = "https://www.instagram.com/p/AAA/";
const DONE = { status: "completed", file_paths: ["instagram/a.jpg", "instagram/b.mp4"] };

function reply(status, body) {
  return { ok: status < 400, status, json: async () => body };
}

// A fake server and browser; `server.job` is what GET /jobs/{id} answers.
function setup({ settings = { serverUrl: "https://h:1", apiKey: "k" } } = {}) {
  const env = { requests: [], downloads: [], reports: [], pending: {}, time: 0 };
  env.server = { post: () => reply(202, { job_id: 5 }), job: () => reply(200, DONE), health: () => reply(200, { youtube_formats: ["video", "mp3", "subtitles", "thumbnail"] }) };
  env.deps = {
    fetch: async (url, init = {}) => {
      env.requests.push({ url, init });
      if (url.endsWith("/health")) return env.server.health();
      return init.method === "POST" ? env.server.post() : env.server.job();
    },
    store: {
      get: async () => structuredClone({ settings, pending: env.pending }),
      setPending: async (pending) => {
        env.pending = structuredClone(pending);
      },
    },
    download: async (item) => env.downloads.push(item),
    report: (event) => env.reports.push(event),
    now: () => env.time,
  };
  env.tracker = createTracker(env.deps);
  const { pollOnce } = env.tracker;
  env.tracker.pollOnce = async () => {
    const left = await pollOnce();
    if (!env.held) await env.tracker.settled?.();
    return left;
  };
  env.errors = () => env.reports.filter((r) => r.state === "error");
  return env;
}

test("completed carousel downloads every file without the key in the url", async () => {
  const env = setup();
  await env.tracker.submit(POST, 3);
  assert.equal(await env.tracker.pollOnce(), 0);

  assert.deepEqual(env.downloads, [
    { url: "https://h:1/jobs/5/files/0", filename: "StashNode/a.jpg", headers: { "X-API-Key": "k" } },
    { url: "https://h:1/jobs/5/files/1", filename: "StashNode/b.mp4", headers: { "X-API-Key": "k" } },
  ]);
  assert.deepEqual(env.reports.map((r) => [r.url, r.tabId, r.state]), [
    [POST, 3, "downloading"],
    [POST, 3, "done"],
  ]);
  assert.equal(JSON.parse(env.requests[0].init.body).url, POST);
});

async function savedAs(title, platform = "youtube", paths = ["youtube/2026-10-15_Justice_5dPwBWvmcbQ.mp4"]) {
  const env = setup();
  env.server.job = () => reply(200, { status: "completed", platform, title, file_paths: paths });
  await env.tracker.submit(POST, 3);
  await env.tracker.pollOnce();
  return env.downloads.map((item) => item.filename);
}

test("a youtube video is saved under its title", async () => {
  assert.deepEqual(await savedAs("Günaydın 🙃 (ft. Tame Impala) [GTA VI]"), [
    "StashNode/Günaydın 🙃 (ft. Tame Impala) [GTA VI].mp4",
  ]);
});

test("characters the browser refuses are taken out of the title", async () => {
  assert.deepEqual(await savedAs(' ..A/B\\C: "D"? <E>|F* ~G‍\u0007. '), ["StashNode/A B C D E F G.mp4"]);
});

test("a long title is cut without splitting an emoji", async () => {
  assert.deepEqual(await savedAs("a".repeat(119) + "🙃bc"), [`StashNode/${"a".repeat(119)}🙃.mp4`]);
});

test("a reserved windows name still downloads", async () => {
  assert.deepEqual(await savedAs("CON"), ["StashNode/_CON.mp4"]);
});

test("without a usable title the server's file name is kept", async () => {
  const kept = ["StashNode/2026-10-15_Justice_5dPwBWvmcbQ.mp4"];
  assert.deepEqual(await savedAs(null), kept);
  assert.deepEqual(await savedAs("???"), kept);
});

test("other sites keep the server's file name", async () => {
  assert.deepEqual(await savedAs("a caption", "instagram", ["instagram/a.jpg"]), ["StashNode/a.jpg"]);
});

test("double submit downloads once", async () => {
  const env = setup();
  await Promise.all([env.tracker.submit(POST, 3), env.tracker.submit(POST, 3)]);
  await env.tracker.pollOnce();
  assert.equal(env.downloads.length, 2);
});

test("two different posts submitted together are both kept", async () => {
  const env = setup();
  let id = 0;
  env.server.post = () => reply(202, { job_id: ++id });
  await Promise.all([env.tracker.submit(POST, 3), env.tracker.submit(POST + "x", 3)]);
  assert.deepEqual(Object.values(env.pending).map((job) => job.jobId), [1, 2]);
});

test("overlapping polls download once", async () => {
  const env = setup();
  await env.tracker.submit(POST, 3);
  await Promise.all([env.tracker.pollOnce(), env.tracker.pollOnce()]);
  assert.equal(env.downloads.length, 2);
});

test("a new tracker resumes a pending job", async () => {
  const env = setup();
  await env.tracker.submit(POST, 3);
  const next = createTracker(env.deps);
  await next.pollOnce();
  await next.settled();
  assert.equal(env.downloads.length, 2);
});

test("unreachable server on submit is reported", async () => {
  const env = setup();
  env.server.post = () => {
    throw new TypeError("Failed to fetch");
  };
  await env.tracker.submit(POST, 3);
  assert.equal(env.errors()[0].errorKey, "errUnreachable");
  assert.deepEqual(env.pending, {});
});

test("unreachable server while polling keeps the job", async () => {
  const env = setup();
  await env.tracker.submit(POST, 3);
  env.server.job = () => {
    throw new TypeError("Failed to fetch");
  };
  assert.equal(await env.tracker.pollOnce(), 1);
  env.server.job = () => reply(502, {});
  assert.equal(await env.tracker.pollOnce(), 1);
  assert.equal(env.errors().length, 0);
});

test("wrong api key", async () => {
  const env = setup();
  env.server.post = () => reply(401, { detail: "no" });
  await env.tracker.submit(POST, 3);
  assert.equal(env.errors()[0].errorKey, "errAuth");
});

test("rejected url carries the server's reason", async () => {
  const env = setup();
  env.server.post = () => reply(400, { detail: "x" });
  await env.tracker.submit(POST, 3);
  assert.deepEqual([env.errors()[0].errorKey, env.errors()[0].detail], ["errRejected", "x"]);
});

test("failed job carries its error message", async () => {
  const env = setup();
  await env.tracker.submit(POST, 3);
  env.server.job = () => reply(200, { status: "failed", error_message: "cookie" });
  assert.equal(await env.tracker.pollOnce(), 0);
  assert.deepEqual([env.errors()[0].errorKey, env.errors()[0].detail], ["errFailed", "cookie"]);
});

test("a download the browser refuses is reported", async () => {
  const env = setup();
  env.deps.download = async () => {
    throw new Error("Invalid filename");
  };
  const tracker = createTracker(env.deps);
  await tracker.submit(POST, 3);
  await tracker.pollOnce();
  assert.deepEqual([env.errors()[0].errorKey, env.errors()[0].detail], ["errDownload", "Invalid filename"]);
});

test("an old job times out", async () => {
  const env = setup();
  await env.tracker.submit(POST, 3);
  env.server.job = () => reply(200, { status: "downloading" });
  env.time = 181 * 60 * 1000;
  assert.equal(await env.tracker.pollOnce(), 0);
  assert.equal(env.errors()[0].errorKey, "errTimeout");
  assert.deepEqual(env.pending, {});
});

test("missing settings", async () => {
  const env = setup({ settings: { serverUrl: "", apiKey: "" } });
  await env.tracker.submit(POST, 3);
  assert.equal(env.errors()[0].errorKey, "errNoSettings");
  assert.equal(env.requests.length, 0);
});

test("pressing again while the job is pending does not send it twice", async () => {
  const env = setup();
  await env.tracker.submit(POST, 3);
  await env.tracker.submit(POST, 3);
  assert.equal(env.requests.length, 1);
});

test("pressing again while files are being saved does not save a second set", async () => {
  const env = setup();
  env.deps.download = async (item) => {
    env.downloads.push(item);
    if (env.downloads.length === 1) await env.tracker.submit(POST, 3);
  };
  env.tracker = createTracker(env.deps);
  await env.tracker.submit(POST, 3);
  await env.tracker.pollOnce();
  await env.tracker.pollOnce();
  assert.equal(env.downloads.length, 2);
});

test("pressing again after the files arrived downloads them again", async () => {
  const env = setup();
  for (let i = 0; i < 2; i++) {
    await env.tracker.submit(POST, 3);
    await env.tracker.pollOnce();
  }
  assert.equal(env.downloads.length, 4);
});

test("an unreachable server after a long sleep does not lose the job", async () => {
  const env = setup();
  await env.tracker.submit(POST, 3);
  const answer = env.server.job;
  env.server.job = () => {
    throw new TypeError("Failed to fetch");
  };
  env.time = 8 * 60 * 60 * 1000;
  assert.equal(await env.tracker.pollOnce(), 1);
  env.server.job = answer;
  await env.tracker.pollOnce();
  assert.equal(env.downloads.length, 2);
});

test("a server gone for a day is given up on", async () => {
  const env = setup();
  await env.tracker.submit(POST, 3);
  env.server.job = () => {
    throw new TypeError("Failed to fetch");
  };
  env.time = 25 * 60 * 60 * 1000;
  assert.equal(await env.tracker.pollOnce(), 0);
  assert.equal(env.errors()[0].errorKey, "errUnreachable");
});

const CAROUSEL = ["instagram/d_u_111.jpg", "instagram/d_u_222.mp4", "instagram/d_u_333.jpg", "instagram/d_u_444.mp4"];
const names = (env) => env.downloads.map((d) => d.filename.split("_").pop());

async function fetched(want, paths = CAROUSEL) {
  const env = setup();
  env.server.job = () => reply(200, { status: "completed", file_paths: paths });
  await env.tracker.submit(POST, 3, want);
  await env.tracker.pollOnce();
  return env;
}

test("only the photo on screen is saved", async () => {
  const env = await fetched({ mediaId: "333" });
  assert.deepEqual(names(env), ["333.jpg"]);
  assert.equal(env.downloads[0].url, "https://h:1/jobs/5/files/2");
});

test("only the video on screen is saved", async () => {
  assert.deepEqual(names(await fetched({ video: true, index: 3 })), ["444.mp4"]);
});

test("the only video of a post is found without a position", async () => {
  assert.deepEqual(names(await fetched({ video: true, index: null }, CAROUSEL.slice(0, 3))), ["222.mp4"]);
});

test("an unmatched slide saves the whole post rather than guessing", async () => {
  assert.equal((await fetched({ mediaId: "999" })).downloads.length, 4);
  assert.equal((await fetched({ video: true, index: 2 })).downloads.length, 4);
});

test("two slides of one post are both saved, even when the server reuses the job", async () => {
  const env = setup();
  env.server.job = () => reply(200, { status: "completed", file_paths: CAROUSEL });
  await env.tracker.submit(POST, 3, { mediaId: "111" });
  await env.tracker.submit(POST, 3, { mediaId: "333" });
  await env.tracker.pollOnce();
  assert.deepEqual(names(env), ["111.jpg", "333.jpg"]);
  assert.deepEqual(env.reports.filter((r) => r.state === "done").map((r) => r.want.mediaId), ["111", "333"]);
});

test("a job stored by the previous version is still followed", async () => {
  const env = setup();
  env.pending = { 5: { url: POST, tabId: 3, startedAt: 0 } };
  await env.tracker.pollOnce();
  assert.equal(env.requests[0].url, "https://h:1/jobs/5");
  assert.equal(env.downloads.length, 2);
});

test("a long video is not given up on after an hour", async () => {
  const env = setup();
  await env.tracker.submit(POST, 3);
  env.server.job = () => reply(200, { status: "downloading" });
  env.time = 60 * 60 * 1000;
  assert.equal(await env.tracker.pollOnce(), 1);
});

const shown = (env) => env.reports.map((r) => [r.state, r.progress?.stage, r.progress?.percent]);

test("the server's progress is passed on when it changes", async () => {
  const env = setup();
  let job = { status: "queued" };
  env.server.job = () => reply(200, job);
  await env.tracker.submit(POST, 3);
  env.reports.length = 0;

  await env.tracker.pollOnce();
  job = { status: "downloading", progress: 40 };
  await env.tracker.pollOnce();
  await env.tracker.pollOnce();
  job = { status: "downloading", progress: null };
  await env.tracker.pollOnce();

  assert.deepEqual(shown(env), [
    ["downloading", "server", null],
    ["downloading", "server", 40],
    ["downloading", "server", null],
  ]);
});

test("saving to this computer reports its own progress", async () => {
  const env = setup();
  env.deps.download = async (item, onProgress) => {
    for (const percent of [null, 50, 50, 100]) onProgress(percent);
  };
  env.server.job = () => reply(200, { status: "completed", file_paths: ["instagram/a.mp4"] });
  await createTracker(env.deps).submit(POST, 3);
  env.reports.length = 0;
  const next = createTracker(env.deps);
  await next.pollOnce();
  await next.settled();

  assert.deepEqual(shown(env), [
    ["downloading", "browser", null],
    ["downloading", "browser", 50],
    ["downloading", "browser", 100],
    ["done", undefined, undefined],
  ]);
});

// A server whose job can be paused, and a browser download that stays open until finished.
function controllable() {
  const env = setup();
  env.job = { status: "downloading", progress: 30 };
  env.server.job = () => reply(200, env.job);
  env.held = true; // its downloads end only when the test says so
  env.server.post = () => reply(202, { job_id: 5 });
  env.posts = () => env.requests.filter((r) => r.init.method === "POST").map((r) => r.url.replace("https://h:1", ""));
  env.states = () => env.reports.map((r) => r.state);
  env.moves = [];
  env.finish = null;
  env.deps.download = (item, onProgress, onStart) =>
    new Promise((resolve) => {
      env.downloads.push(item);
      env.progress = onProgress;
      env.finish = resolve;
      onStart(77);
    });
  env.deps.transfer = {
    pause: (id) => env.moves.push(["pause", id]),
    resume: (id) => env.moves.push(["resume", id]),
    cancel: (id) => {
      env.moves.push(["cancel", id]);
      env.finish(false);
    },
  };
  env.tracker = createTracker(env.deps);
  return env;
}

const control = (env, action, want = null) => env.tracker.control(POST, 3, want, action);

test("pause and resume while the server is downloading", async () => {
  const env = controllable();
  await env.tracker.submit(POST, 3);
  await control(env, "pause");
  assert.equal(env.reports.at(-1).state, "paused");

  env.job = { status: "paused", progress: 30 };
  env.time = 100 * 60 * 60 * 1000; // a long pause is not a timeout
  const asked = env.requests.length;
  assert.equal(await env.tracker.pollOnce(), 0); // nothing to poll for until resumed
  assert.equal(env.requests.length, asked);
  assert.equal(Object.keys(env.pending).length, 1);
  assert.equal(env.errors().length, 0);

  await control(env, "resume");
  env.job = { status: "downloading", progress: 40 };
  await env.tracker.pollOnce();
  assert.equal(env.errors().length, 0);
  assert.deepEqual(env.posts(), ["/download", "/jobs/5/pause", "/jobs/5/resume"]);
});

test("a job that finished before the pause took effect is not saved until resumed", async () => {
  const env = controllable();
  await env.tracker.submit(POST, 3);
  await control(env, "pause");
  env.job = DONE;
  await env.tracker.pollOnce();
  assert.equal(env.downloads.length, 0);

  await control(env, "resume");
  await env.tracker.pollOnce();
  assert.equal(env.downloads.length, 1);
});

test("cancel while the server is downloading", async () => {
  const env = controllable();
  await env.tracker.submit(POST, 3);
  await control(env, "cancel");
  assert.equal(env.reports.at(-1).state, "cancelled");
  assert.deepEqual(env.pending, {});
  assert.deepEqual(env.posts(), ["/download", "/jobs/5/cancel"]);
});

test("cancelling one slide leaves the job to the other", async () => {
  const env = controllable();
  await env.tracker.submit(POST, 3, { mediaId: "1" });
  await env.tracker.submit(POST, 3, { mediaId: "2" });
  await control(env, "cancel", { mediaId: "1" });
  assert.equal(Object.keys(env.pending).length, 1);
  assert.ok(!env.posts().includes("/jobs/5/cancel"));
});

test("pause, resume and cancel while saving to this computer", async () => {
  const env = controllable();
  env.job = DONE;
  await env.tracker.submit(POST, 3);
  await env.tracker.pollOnce(); // returns although the save goes on

  env.progress(10);
  await control(env, "pause");
  env.progress(12); // the browser still answers while paused
  assert.deepEqual([env.reports.at(-1).state, env.reports.at(-1).progress], ["paused", { stage: "browser", percent: 10 }]);
  await control(env, "resume");
  await control(env, "cancel");
  await env.tracker.settled();

  assert.deepEqual(env.moves, [["pause", 77], ["resume", 77], ["cancel", 77]]);
  assert.equal(env.reports.at(-1).state, "cancelled");
  assert.ok(!env.states().includes("done"));
  assert.equal(env.downloads.length, 1); // the second file is not started
});

test("a download cancelled in the browser's own window is not called done", async () => {
  const env = controllable();
  env.job = DONE;
  await env.tracker.submit(POST, 3);
  await env.tracker.pollOnce();
  env.finish(false);
  await env.tracker.settled();
  assert.equal(env.reports.at(-1).state, "cancelled");
});

test("asking again for a paused post resumes it", async () => {
  const env = controllable();
  await env.tracker.submit(POST, 3);
  await control(env, "pause");
  await env.tracker.submit(POST, 4); // the page was reloaded
  assert.equal(env.posts().at(-1), "/jobs/5/resume");
});

for (const action of ["cancel", "pause"]) {
  test(`${action} wins over a poll that is already under way`, async () => {
    const env = controllable();
    env.job = DONE;
    await env.tracker.submit(POST, 3);
    let answer;
    env.server.job = () => new Promise((resolve) => (answer = () => resolve(reply(200, DONE))));
    const round = env.tracker.pollOnce();
    while (!answer) await new Promise((resolve) => setImmediate(resolve));
    await control(env, action);
    answer();
    await round;
    assert.equal(env.downloads.length, 0);
  });
}

async function picked(want, file_paths) {
  const env = setup();
  env.server.job = () => reply(200, { status: "completed", file_paths });
  await env.tracker.submit(POST, 3, want);
  await env.tracker.pollOnce();
  return env.downloads.map((item) => item.filename.slice("StashNode/".length));
}

test("a position picks that file of a post", async () => {
  const files = ["x/a_1.jpg", "x/a_2.jpg"];
  assert.deepEqual(await picked({ index: 1 }, files), ["a_2.jpg"]);
  assert.deepEqual(await picked({ index: 0 }, ["x/a.jpg"]), ["a.jpg"]);
  assert.deepEqual(await picked({ index: 5 }, files), ["a_1.jpg", "a_2.jpg"]);
});

test("a gif made by the server counts as the video of a post", async () => {
  assert.deepEqual(await picked({ video: true, index: null }, ["x/a_1.jpg", "x/a_2.gif"]), ["a_2.gif"]);
});

const discards = (env) => env.requests.filter((r) => r.url.endsWith("/discard")).map((r) => [r.url, r.init.method]);

test("asks for a temporary copy and has it removed once saved here", async () => {
  const env = setup();
  await env.tracker.submit(POST, 3);
  assert.equal(JSON.parse(env.requests[0].init.body).temporary, true);
  await env.tracker.pollOnce();
  assert.equal(env.downloads.length, 2);
  assert.deepEqual(discards(env), [["https://h:1/jobs/5/discard", "POST"]]);
  assert.equal(env.requests.at(-1).init.headers["X-API-Key"], "k");
});

test("the server keeps its copy when the file did not arrive", async () => {
  for (const outcome of [async () => false, async () => Promise.reject(new Error("disk full"))]) {
    const env = setup();
    env.deps.download = outcome;
    env.tracker = createTracker(env.deps);
    await env.tracker.submit(POST, 3);
    await env.tracker.pollOnce();
    await env.tracker.settled();
    assert.deepEqual(discards(env), []);
  }
});

test("the copy two slides share is removed after the second one", async () => {
  const env = setup();
  let running = true;
  env.server.job = () => reply(200, running ? { status: "downloading" } : DONE);
  await env.tracker.submit(POST, 3, { index: 0 });
  await env.tracker.submit(POST, 3, { index: 1 });
  running = false;
  await env.tracker.pollOnce();
  assert.equal(env.downloads.length, 2);
  assert.equal(discards(env).length, 1);
});

test("a paused slide keeps the copy it still needs", async () => {
  const env = setup();
  env.server.job = () => reply(200, { status: "downloading" });
  await env.tracker.submit(POST, 3, { index: 0 });
  await env.tracker.submit(POST, 3, { index: 1 });
  await env.tracker.control(POST, 3, { index: 1 }, "pause");
  env.server.job = () => reply(200, DONE);
  await env.tracker.pollOnce();
  assert.equal(env.downloads.length, 1);
  assert.deepEqual(discards(env), []);
});

// Instagram stories: the page finds the files itself and nothing goes to the server.
const STORY = "https://www.instagram.com/stories/ana/3513/";
const STORY_FILE = { url: "https://scontent.cdninstagram.com/v/a.mp4", name: "2025-12-16_ana_3513.mp4" };

test("files the page found are saved here without asking the server", async () => {
  const env = setup();
  await env.tracker.saveHere(STORY, 3, null, [STORY_FILE]);
  await env.tracker.settled();

  assert.deepEqual(env.downloads, [
    { url: STORY_FILE.url, filename: "StashNode/2025-12-16_ana_3513.mp4", headers: {} },
  ]);
  assert.deepEqual(env.requests, []);
  assert.deepEqual(env.reports.map((r) => [r.url, r.tabId, r.state]), [
    [STORY, 3, "downloading"],
    [STORY, 3, "done"],
  ]);
});

test("a story the page could not find is reported and never sent to the server", async () => {
  const env = setup();
  await env.tracker.saveHere(STORY, 3, null, []);
  assert.deepEqual(env.requests, []);
  assert.deepEqual(env.downloads, []);
  assert.deepEqual(env.errors().map((r) => r.errorKey), ["errStory"]);
});

test("a story works without a server address", async () => {
  const env = setup({ settings: { serverUrl: "", apiKey: "" } });
  await env.tracker.saveHere(STORY, 3, null, [STORY_FILE]);
  await env.tracker.settled();
  assert.equal(env.reports.at(-1).state, "done");
});

test("pressing again while a story is being saved does not save it twice", async () => {
  const env = controllable();
  await env.tracker.saveHere(STORY, 3, null, [STORY_FILE]);
  await env.tracker.saveHere(STORY, 3, null, [STORY_FILE]);
  env.finish(true);
  await env.tracker.settled();
  assert.equal(env.downloads.length, 1);
});

test("a story being saved can be paused, resumed and cancelled", async () => {
  const env = controllable();
  await env.tracker.saveHere(STORY, 3, null, [STORY_FILE]);
  env.progress(40);
  await env.tracker.control(STORY, 3, null, "pause");
  await env.tracker.saveHere(STORY, 3, null, [STORY_FILE]); // pressing a paused story resumes it
  await env.tracker.control(STORY, 3, null, "cancel");
  await env.tracker.settled();

  assert.deepEqual(env.moves, [["pause", 77], ["resume", 77], ["cancel", 77]]);
  assert.equal(env.reports.at(-1).state, "cancelled");
  assert.deepEqual(env.requests, []);
});

test("two items of one highlight are saved apart", async () => {
  const env = controllable();
  const HIGHLIGHT = "https://www.instagram.com/stories/highlights/987/";
  await env.tracker.saveHere(HIGHLIGHT, 3, { asset: "a_n.jpg" }, [STORY_FILE]);
  await env.tracker.saveHere(HIGHLIGHT, 3, { asset: "b_n.jpg" }, [STORY_FILE]);
  assert.equal(env.downloads.length, 2);
  assert.deepEqual(env.reports.map((r) => r.want.asset), ["a_n.jpg", "b_n.jpg"]);
});

test("the reason a story was not found is passed on", async () => {
  const env = setup();
  await env.tracker.saveHere(STORY, 3, null, [], "kept 0, this story 0, video blob, photo none");
  assert.deepEqual(env.errors().map((r) => r.detail), ["kept 0, this story 0, video blob, photo none"]);
});

const VIDEO = "https://www.youtube.com/watch?v=dQw4w9WgXcQ";

test("a youtube format is asked for by name, and each is its own download", async () => {
  const env = setup();
  assert.equal(await env.tracker.submit(VIDEO, 3), true);
  env.server.post = () => reply(202, { job_id: 6 });
  assert.equal(await env.tracker.submit(VIDEO, 3, { format: "mp3:192" }), true);
  const sent = env.requests.filter((r) => r.init.method === "POST").map((r) => JSON.parse(r.init.body));
  assert.deepEqual(sent, [{ url: VIDEO, temporary: true }, { url: VIDEO, temporary: true, format: "mp3:192" }]);
  assert.equal(Object.keys(env.pending).length, 2);
});

test("an older server is not asked for mp3: it would send the video", async () => {
  const env = setup();
  env.server.health = () => reply(200, { version: "1.5.0" });
  assert.equal(await env.tracker.submit(VIDEO, 3, { format: "mp3:192" }), false);
  assert.deepEqual(env.errors().map((r) => r.errorKey), ["errOldServer"]);
  assert.ok(!env.requests.some((r) => r.init.method === "POST"));
});

test("a server that does not answer is unreachable, not old", async () => {
  const env = setup();
  env.server.health = () => { throw new Error("offline"); };
  await env.tracker.submit(VIDEO, 3, { format: "thumbnail" });
  assert.deepEqual(env.errors().map((r) => r.errorKey), ["errUnreachable"]);
});

test("missing subtitles are not reported as a failed video", async () => {
  for (const [format, key] of [["subtitles:tr", "errSubtitles"], ["thumbnail", "errCover"], ["mp3:192", "errFailed"]]) {
    const env = setup();
    env.server.job = () => reply(200, { status: "failed", error_message: "yok" });
    await env.tracker.submit(VIDEO, 3, { format });
    await env.tracker.pollOnce();
    assert.deepEqual(env.errors().map((r) => [r.errorKey, r.detail]), [[key, "yok"]]);
  }
});

test("a subtitle file carries its language, so players find it", async () => {
  const env = setup();
  env.server.job = () => reply(200, { status: "completed", platform: "youtube", title: "Kedi", format: "subtitles:tr", file_paths: ["youtube/a_tr.srt"] });
  await env.tracker.submit(VIDEO, 3, { format: "subtitles:tr" });
  await env.tracker.pollOnce();
  assert.deepEqual(env.downloads.map((d) => d.filename), ["StashNode/Kedi.tr.srt"]);
});

test("a cover is not named like the video it belongs to", async () => {
  const env = setup();
  env.server.job = () => reply(200, { status: "completed", platform: "youtube", title: "Kedi", format: "thumbnail", file_paths: ["youtube/a.jpg"] });
  await env.tracker.submit(VIDEO, 3, { format: "thumbnail" });
  await env.tracker.pollOnce();
  assert.deepEqual(env.downloads.map((d) => d.filename), ["StashNode/Kedi - kapak.jpg"]);
});

test("a scene that could not be captured has its own message", async () => {
  const env = setup();
  env.tracker.saveHere(VIDEO, 3, { asset: "scene 1" }, [], "why");
  assert.deepEqual(env.errors().map((r) => [r.errorKey, r.detail]), [["errScene", "why"]]);
});
