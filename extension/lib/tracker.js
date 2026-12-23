// Sends links to the server, follows the jobs and hands finished files to the browser.
// Pending jobs live in storage, so a restarted background script can carry on.
(() => {
  const api = typeof module !== "undefined" ? require("./api.js") : globalThis.StashApi;
  const TIMEOUT_MS = 3 * 60 * 60 * 1000; // covers the queue and a long video
  const UNREACHABLE_MS = 24 * 60 * 60 * 1000;

  const keyOf = ({ url, want }) =>
    want ? `${url} ${want.mediaId ?? want.asset ?? want.format ?? `${want.video ? "video" : "item"} ${want.index}`}` : url;
  const isVideo = (path) => /\.(mp4|gif)$/i.test(path ?? ""); // X's "GIFs" are videos on the page

  // Indexes of the files to save. A slide that cannot be matched means the whole post.
  function pick(paths, want) {
    const all = paths.map((_, index) => index);
    if (want?.mediaId) {
      const named = all.filter((i) => new RegExp(`_${want.mediaId}[._]`).test(paths[i]));
      return named.length ? named : all;
    }
    if (want?.video) {
      const videos = all.filter((i) => isVideo(paths[i]));
      if (videos.length === 1) return videos;
      return isVideo(paths[want.index]) ? [want.index] : all;
    }
    if (want?.index != null) return want.index < paths.length ? [want.index] : all;
    return all;
  }

  // The server names files by date, uploader and id; a YouTube video is wanted under its title.
  // Subtitles also carry their language, which is how players find them, and a cover says what it is.
  function saveName(path, { platform, title, format }) {
    const name = path.split("/").pop();
    const stem = platform === "youtube" ? api.fileStem(title) : "";
    if (!stem) return name;
    const language = /^subtitles:(.+)$/.exec(format ?? "")?.[1];
    const mark = language ? `.${language}` : format === "thumbnail" ? " - kapak" : "";
    return `${stem}${mark}${name.slice(name.lastIndexOf("."))}`;
  }

  function createTracker({ fetch, store, download, transfer, report, now }) {
    let writes = Promise.resolve();
    let polling = null;
    const busy = new Set(); // slides or posts being sent or whose files are being saved
    const sent = new Map(); // slide or post -> progress last reported, to report only changes
    const saves = new Map(); // slide or post -> the save to this computer in progress
    const running = new Set(); // saves run beside the polling, so a paused one blocks nothing

    // Serialises read-modify-write on the pending list.
    function updatePending(change) {
      writes = writes.then(async () => {
        const { pending } = await store.get();
        change(pending);
        await store.setPending(pending);
      });
      return writes;
    }

    function tell(job, state, errorKey, detail, progress) {
      const { url, tabId, want } = job;
      if (state !== "downloading" && state !== "paused") sent.delete(keyOf(job));
      report({ url, tabId, want, state, errorKey, detail, progress });
    }
    const fail = (job, errorKey, detail) => tell(job, "error", errorKey, detail);

    // Saved beside the video or alone: the message says which part is missing.
    const failedKey = ({ want }) =>
      ({ subtitles: "errSubtitles", thumbnail: "errCover" })[want?.format?.split(":")[0]] ?? "errFailed";

    // stage: "server" while the server fetches the media, "browser" while it is saved here.
    function advance(job, stage, percent) {
      const now = `${stage} ${percent}`;
      if (sent.get(keyOf(job)) === now) return;
      sent.set(keyOf(job), now);
      tell(job, "downloading", undefined, undefined, { stage, percent });
    }

    async function request(settings, path, init = {}) {
      return fetch(settings.serverUrl + path, {
        ...init,
        headers: { ...api.authHeaders(settings.apiKey), ...init.headers },
      });
    }

    // Answers true when the server took a new download.
    async function submit(url, tabId, want = null) {
      const job = { url, tabId, want };
      const key = keyOf(job);
      if (saves.get(key)?.paused) return control(url, tabId, want, "resume");
      if (busy.has(key)) return tell(job, "downloading");
      busy.add(key);
      try {
        return (await send(job)) === true;
      } finally {
        busy.delete(key);
      }
    }

    async function send(job) {
      const { url } = job;
      const { pending } = await store.get();
      const known = Object.values(pending).find((other) => keyOf(other) === keyOf(job));
      if (known?.paused) return control(url, job.tabId, job.want, "resume");
      if (known) return tell(job, "downloading");
      const { settings } = await store.get();
      if (!settings.serverUrl) return fail(job, "errNoSettings");

      let response;
      let body;
      const format = job.want?.format;
      try {
        // A server from before the formats ignores the name and would send the video.
        if (format) {
          const health = await request(settings, "/health").then((answer) => answer.json());
          if (!health.youtube_formats?.includes(format.split(":")[0])) return fail(job, "errOldServer");
        }
        response = await request(settings, "/download", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          // The file is wanted on this computer: the server only borrows the space.
          body: JSON.stringify({ url, temporary: true, ...(format && { format }) }),
        });
        body = await response.json().catch(() => ({}));
      } catch {
        return fail(job, "errUnreachable");
      }
      if (response.status === 401) return fail(job, "errAuth");
      if (!response.ok || !body.job_id) return fail(job, "errRejected", body.detail);

      // The server answers two slides of one post with the same job, so the slide is part of the key.
      await updatePending((pending) => {
        pending[`${body.job_id} ${keyOf(job)}`] = { ...job, jobId: body.job_id, startedAt: now() };
      });
      tell(job, "downloading");
      return true;
    }

    const drop = (key) => updatePending((pending) => delete pending[key]);

    // action: "pause" | "resume" | "cancel"
    async function control(url, tabId, want, action) {
      const job = { url, tabId, want };
      const key = keyOf(job);
      const save = saves.get(key);
      if (save) return controlSave(job, save, action);

      const { settings, pending } = await store.get();
      const found = Object.entries(pending).find(([, other]) => keyOf(other) === key);
      if (!found) {
        if (!busy.has(key)) tell(job, "cancelled"); // nothing left to act on
        return;
      }
      const [id, entry] = found;
      const jobId = entry.jobId ?? id;
      // Two slides of one post share the server's job: leave it running for the other one.
      const shared = Object.entries(pending).some(([other, o]) => other !== id && (o.jobId ?? other) === jobId);
      // Best effort: whatever the server does, nothing is saved here against the user's wish.
      const ask = () => request(settings, `/jobs/${jobId}/${action}`, { method: "POST" }).catch(() => {});

      if (action === "cancel") {
        await drop(id);
        if (!shared) await ask();
        return tell(job, "cancelled");
      }
      const paused = action === "pause";
      await updatePending((all) => {
        if (all[id]) Object.assign(all[id], { paused, startedAt: now() });
      });
      if (!paused || !shared) await ask();
      sent.delete(key);
      tell(job, paused ? "paused" : "downloading");
    }

    function controlSave(job, save, action) {
      save.paused = action === "pause";
      if (action === "cancel") save.cancelled = true;
      if (save.id != null) transfer[action](save.id);
      if (action === "cancel") return; // reported when the download ends
      sent.delete(keyOf(job));
      const progress = { stage: "browser", percent: save.percent };
      tell(job, save.paused ? "paused" : "downloading", undefined, undefined, progress);
    }

    // The files are here: the server can drop its copy, unless another slide of the same post
    // still needs it. The server itself keeps whatever was not asked for by this extension.
    async function discard(settings, jobId) {
      const { pending } = await store.get();
      const needed =
        [...saves.values()].some((other) => other.jobId === jobId) ||
        Object.entries(pending).some(([key, other]) => String(other.jobId ?? key) === String(jobId));
      if (!needed) await request(settings, `/jobs/${jobId}/discard`, { method: "POST" }).catch(() => {});
    }

    // Saves the finished job's files on this computer.
    async function saveFiles(settings, jobId, job, body, save) {
      const list = () =>
        pick(body.file_paths, job.want).map((index) => ({
          url: api.fileUrl(settings.serverUrl, jobId, index),
          filename: `StashNode/${saveName(body.file_paths[index], body)}`,
          headers: api.authHeaders(settings.apiKey),
        }));
      if (await saveAll(job, save, list)) await discard(settings, jobId);
    }

    // Answers true when every file arrived.
    async function saveAll(job, save, list) {
      const onProgress = (percent) => {
        if (save.paused || save.cancelled) return;
        save.percent = percent;
        advance(job, "browser", percent);
      };
      let saved = false;
      const onStart = (id) => {
        save.id = id;
        if (save.cancelled) transfer.cancel(id);
        else if (save.paused) transfer.pause(id);
      };
      try {
        for (const item of list()) {
          if (save.cancelled) break;
          const finished = await download(item, onProgress, onStart);
          if (finished === false) save.cancelled = true;
        }
        saved = !save.cancelled;
        tell(job, save.cancelled ? "cancelled" : "done");
      } catch (error) {
        fail(job, "errDownload", error.message);
      } finally {
        busy.delete(keyOf(job));
        saves.delete(keyOf(job));
      }
      return saved;
    }

    // Files the page found itself (Instagram stories, shown only to a signed-in viewer): saved
    // straight from the site, and the server is not asked at all. files: [{ url, name }]; when
    // there are none, detail says what the page showed.
    function saveHere(url, tabId, want, files, detail) {
      const job = { url, tabId, want };
      const key = keyOf(job);
      const save = saves.get(key);
      if (save) return save.paused ? controlSave(job, save, "resume") : tell(job, "downloading");
      if (busy.has(key)) return tell(job, "downloading");
      if (!Array.isArray(files) || !files.length) {
        return fail(job, want?.asset?.startsWith("scene ") ? "errScene" : "errStory", detail);
      }

      const fresh = { jobId: null, id: null, percent: null, paused: false, cancelled: false };
      busy.add(key);
      saves.set(key, fresh);
      tell(job, "downloading");
      const list = () => files.map((file) => ({ url: file.url, filename: `StashNode/${file.name}`, headers: {} }));
      const task = saveAll(job, fresh, list).finally(() => running.delete(task));
      running.add(task);
    }

    async function check(settings, key, job) {
      const jobId = job.jobId ?? key; // 0.1.0 stored the job id as the key
      let response = null;
      let body = {};
      try {
        response = await request(settings, `/jobs/${jobId}`);
        if (response.ok) body = await response.json();
      } catch {
        response = null;
      }

      if (response?.status === 401 || response?.status === 404 || body.status === "failed") {
        await drop(key);
        return fail(job, response.status === 401 ? "errAuth" : failedKey(job), body.error_message);
      }
      // Paused on the server from elsewhere: treat it like a pause asked for here.
      if (body.status === "paused") {
        await updatePending((all) => {
          if (all[key]) all[key].paused = true;
        });
        const progress = body.progress == null ? undefined : { stage: "server", percent: body.progress };
        return tell(job, "paused", undefined, undefined, progress);
      }
      if (body.status === "completed") {
        // Claim it first, so the files are never fetched twice. It may have been paused or
        // cancelled while the server was answering.
        let claimed = false;
        await updatePending((all) => {
          claimed = Boolean(all[key]) && !all[key].paused;
          if (claimed) delete all[key];
        });
        if (!claimed) return;
        const save = { jobId, id: null, percent: null, paused: false, cancelled: false };
        busy.add(keyOf(job));
        saves.set(keyOf(job), save);
        const task = saveFiles(settings, jobId, job, body, save).finally(() => running.delete(task));
        running.add(task);
        return;
      }
      if (body.status === "queued" || body.status === "downloading") advance(job, "server", body.progress ?? null);
      // After a sleep or with the VPN off the job may be long finished: only a server that
      // answers "still working" can time it out.
      const answered = response?.ok;
      if (now() - job.startedAt > (answered ? TIMEOUT_MS : UNREACHABLE_MS)) {
        await drop(key);
        fail(job, answered ? "errTimeout" : "errUnreachable");
      }
    }

    async function pollRound() {
      const { settings, pending } = await store.get();
      // A paused job waits for the user, however long: it is neither asked about nor timed out.
      for (const [key, job] of Object.entries(pending)) if (!job.paused) await check(settings, key, job);
      return Object.values((await store.get()).pending).filter((job) => !job.paused).length;
    }

    // Callers that overlap (timer and alarm) share one round.
    function pollOnce() {
      polling ??= pollRound().finally(() => {
        polling = null;
      });
      return polling;
    }

    const settled = () => Promise.all(running);

    return { submit, saveHere, control, pollOnce, settled };
  }

  globalThis.StashTracker = { createTracker };
  if (typeof module !== "undefined") module.exports = globalThis.StashTracker;
})();
