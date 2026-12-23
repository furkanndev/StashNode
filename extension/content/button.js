// The download button that appears over a video or photo. Sites only supply findTarget(),
// which returns { url, want } (want names one slide of a post) or null, and may say which
// elements count as media. A target may also carry files(), when the page itself knows the
// files to save: { files: [{ url, name }], detail } (detail: why there are none). Those are
// saved without the server. scene(), with the same answer, captures what a video shows now and
// gets a small button of its own.
(() => {
  const MIN_SIZE = 200;
  const IDLE_MS = 2500; // a still pointer means the post is being watched
  const DONE_MS = 2000; // how long the tick stays
  const GLIDE_MS = 1000; // percents arrive about this far apart
  const t = (key) => chrome.i18n.getMessage(key);
  const ICONS = {
    download: "M12 4v11M7 10.5l5 5 5-5M5 20h14",
    pause: "M9 6v12M15 6v12",
    play: "M8 5.5v13l11-6.5z",
    stop: "M7 7l10 10M17 7L7 17",
    camera: "M4 8h3.5L9 5.5h6L16.5 8H20v11H4zM12 10a3.2 3.2 0 1 0 0 6.4a3.2 3.2 0 1 0 0-6.4",
  };
  const ringColor = (percent) => (percent < 34 ? "#ff8a3d" : percent < 67 ? "#f2c94c" : "#4cc46c");

  // Built node by node: YouTube refuses markup strings (Trusted Types).
  function icon(name) {
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("class", `stashnode-icon-${name}`);
    const path = document.createElementNS(ns, "path");
    path.setAttribute("d", ICONS[name]);
    svg.append(path);
    return svg;
  }

  // A site may accept smaller media, and find media that the pointer cannot see.
  globalThis.startStashButton = (findTarget, selector = "video, img", { minSize = MIN_SIZE, covered } = {}) => {
    const make = (className) => {
      const element = document.createElement("button");
      element.type = "button";
      element.className = className;
      element.hidden = true;
      document.documentElement.append(element);
      return element;
    };
    const button = make("stashnode-button");
    const stop = make("stashnode-stop"); // shown beside the ring
    const camera = make("stashnode-camera"); // below the button, where a scene can be captured
    const text = document.createElement("span");
    button.append(icon("download"), icon("pause"), icon("play"), text);
    stop.append(icon("stop"));
    const flash = document.createElement("span");
    camera.append(icon("camera"), flash);
    camera.title = t("btnScene");
    camera.setAttribute("aria-label", t("btnScene"));
    const ours = (element) => element === button || element === stop || element === camera;
    const hide = () => (button.hidden = stop.hidden = camera.hidden = true);

    const states = new Map(); // target key -> { state: "downloading" | "paused" | "done" | "error", progress }
    const percentText = new Intl.NumberFormat(chrome.i18n.getUILanguage(), { style: "percent" });
    const labels = { downloading: "btnDownloading", paused: "btnResume", done: "btnDone", error: "btnError" };
    const working = (state) => state === "downloading" || state === "paused";
    // Field by field: a want that went through chrome.storage comes back with its keys reordered.
    const keyOf = ({ url, want }) => JSON.stringify([url, want?.mediaId, want?.video, want?.index, want?.asset, want?.format]);
    let target = null;
    let key = null;

    // The settings page can switch the button off for a site; open tabs follow at once.
    const site = siteOf(location.hostname);
    let enabled = false; // until the setting has been read
    const apply = (sites) => {
      enabled = isSiteEnabled(sites, site);
      if (!enabled) hide();
    };
    chrome.storage.local.get("sites").then(({ sites }) => apply(sites));
    chrome.storage.onChanged.addListener((changes, area) => {
      if (area === "local" && changes.sites) apply(changes.sites.newValue);
    });

    let idle = null;
    const finishing = new Set(); // ticks already counting down

    // The button gets out of the way of a still pointer; the progress ring does not.
    function restAfter() {
      clearTimeout(idle);
      idle = setTimeout(() => {
        if ([button, stop, camera].some((element) => element.matches(":hover"))) restAfter();
        else if (states.get(key)?.state !== "downloading") hide();
      }, IDLE_MS);
    }

    // A tick that has been on screen for a moment is not shown again.
    function finish(done) {
      if (finishing.has(done)) return;
      finishing.add(done);
      setTimeout(() => {
        finishing.delete(done);
        if (states.get(done)?.state !== "done") return; // pressed again meanwhile
        states.delete(done);
        if (key !== done) return;
        hide();
        render();
      }, DONE_MS);
    }

    let ring = null; // what the ring shows: { id, value, goal }
    let frame = 0;

    function draw(value) {
      text.textContent = percentText.format(Math.round(value) / 100);
      button.style.setProperty("--stashnode-progress", `${value}%`);
      button.style.setProperty("--stashnode-ring", ringColor(value));
    }

    // Percents arrive in steps: move the ring and its number there instead of jumping.
    // Another download or stage (a new id) starts at its own value.
    function glide(id, goal) {
      if (ring?.id !== id) ring = { id, value: goal, goal };
      else if (ring.goal === goal) return draw(ring.value); // already on the way there
      ring.goal = goal;
      cancelAnimationFrame(frame);
      const from = ring.value;
      let start = null;
      const step = (time) => {
        start ??= time;
        const part = Math.min((time - start) / GLIDE_MS, 1);
        ring.value = from + (goal - from) * part;
        draw(ring.value);
        if (part < 1) frame = requestAnimationFrame(step);
      };
      draw(from);
      if (from !== goal) frame = requestAnimationFrame(step);
    }

    // A round icon button; once pressed a ring (press to pause or resume), then ✓ or ✕.
    function render() {
      const { state, progress } = states.get(key) ?? {};
      const percent = progress?.percent ?? null;
      let label = t(labels[state] || "btnDownload");
      if (state === "downloading") {
        const stage = progress ? t(progress.stage === "browser" ? "btnSaving" : "btnServer") : label;
        label = `${t("btnPause")} · ${stage}`;
      }
      if (working(state) && percent !== null) {
        glide(`${key} ${progress.stage}`, percent);
      } else {
        cancelAnimationFrame(frame);
        ring = null;
        text.textContent = { done: "✓", error: "✕" }[state] ?? "";
        button.style.removeProperty("--stashnode-ring");
        button.style.setProperty("--stashnode-progress", "0%");
      }
      button.title = label;
      button.setAttribute("aria-label", label);
      button.dataset.state = state || "";
      button.dataset.busy = working(state) && percent === null ? "1" : "";
      stop.title = t("btnStop");
      stop.setAttribute("aria-label", t("btnStop"));
      stop.hidden = button.hidden || !working(state);
      if (state === "done" && !button.hidden) finish(key);
    }

    // Sites cover videos with transparent layers, so look through everything under the pointer.
    function mediaAt(x, y) {
      const stack = document.elementsFromPoint(x, y).filter((element) => !ours(element));
      const bigEnough = (element) => {
        const box = element?.getBoundingClientRect();
        return box?.width >= minSize && box?.height >= minSize;
      };
      let media = stack.find((element) => element.matches(selector) && bigEnough(element));
      if (!media && covered) media = [covered(stack, x, y)].find(bigEnough);
      return media && !behindDialog(media, stack[0]) ? media : null;
    }

    // An open post covers the feed or grid, which is still "under the pointer": ignore it.
    function behindDialog(media, top) {
      const above = top.closest('[role="dialog"]');
      if (above && !above.contains(media)) return true;
      return [...document.querySelectorAll('[role="dialog"]')].some((dialog) => {
        const box = dialog.getBoundingClientRect();
        const large = box.width > window.innerWidth / 2 && box.height > window.innerHeight / 2;
        return large && !dialog.contains(media);
      });
    }

    function place(x, y) {
      const media = enabled ? mediaAt(x, y) : null;
      target = media ? findTarget(media) : null;
      key = target ? keyOf(target) : null;
      if (!target) return hide();
      button.hidden = false;
      camera.hidden = !target.scene;
      render();
      restAfter();
      const box = media.getBoundingClientRect();
      const top = Math.max(box.top, 0) + 8;
      const page = document.documentElement.clientWidth;
      const right = page - Math.min(box.right, page) + 8;
      button.style.top = `${top}px`;
      button.style.right = `${right}px`;
      stop.style.top = `${top + 10}px`;
      stop.style.right = `${right + 50}px`;
      camera.style.top = `${top + 52}px`;
      camera.style.right = `${right + 6}px`;
    }

    let pointer = null;
    document.addEventListener(
      "mousemove",
      (event) => {
        if (ours(event.target)) return;
        const queued = pointer !== null;
        pointer = [event.clientX, event.clientY];
        if (queued) return;
        requestAnimationFrame(() => {
          place(...pointer);
          pointer = null;
        });
      },
      true,
    );
    // The page moved under the button: hide it until the pointer moves again.
    document.addEventListener("scroll", hide, true);

    // Keep the click away from the page, which would otherwise open or pause the post.
    for (const type of ["pointerdown", "pointerup", "mousedown", "mouseup", "click"]) {
      window.addEventListener(
        type,
        (event) => {
          if (!ours(event.target)) return;
          event.stopImmediatePropagation();
          event.preventDefault();
          // detail > 1: the second half of a double click must not pause what the first started.
          if (type !== "click" || event.detail > 1 || !target) return;
          // A story or post may have changed under a resting pointer: look again before sending.
          const pressed = event.target;
          const shown = key;
          place(event.clientX, event.clientY);
          if (key !== shown) return;
          if (pressed === camera) captureScene();
          else press(pressed === stop);
        },
        true,
      );
    }

    function press(stopping) {
      const { state, progress } = states.get(key) ?? {};
      const { url, want, files } = target;
      const action = stopping ? "cancel" : { downloading: "pause", paused: "resume" }[state];
      if (action === "cancel") states.delete(key);
      else states.set(key, { state: action === "pause" ? "paused" : "downloading", progress });
      render();
      restAfter();
      if (action) chrome.runtime.sendMessage({ type: "control", action, url, want });
      else if (files) chrome.runtime.sendMessage({ type: "save", url, want, ...found(files) });
      else chrome.runtime.sendMessage({ type: "download", url, want });
    }

    let scene = null; // the capture being saved: { key, timer }

    function showScene(state) {
      camera.dataset.state = state;
      flash.textContent = { done: "✓", error: "✕" }[state] ?? "";
    }

    function captureScene() {
      if (!target.scene) return; // the video went away under a resting pointer
      const { url, scene: capture } = target;
      const want = { asset: `scene ${Date.now()}` };
      clearTimeout(scene?.timer);
      scene = { key: keyOf({ url, want }), timer: null };
      showScene("");
      restAfter();
      chrome.runtime.sendMessage({ type: "save", url, want, ...found(capture) });
    }

    // A page that cannot tell its files sends none: the background reports it.
    function found(files) {
      try {
        const { files: list = [], detail } = files();
        return { files: list, detail };
      } catch (error) {
        return { files: [], detail: String(error?.message ?? error) };
      }
    }

    chrome.runtime.onMessage.addListener((message) => {
      if (message?.type !== "state") return;
      if (scene?.key === keyOf(message)) {
        if (message.state !== "done" && message.state !== "error") return;
        showScene(message.state);
        scene.timer = setTimeout(() => showScene(""), DONE_MS);
        return;
      }
      if (message.state === "cancelled") {
        states.delete(keyOf(message));
      } else {
        // Not every report carries a percent: while working, keep the one shown.
        const before = states.get(keyOf(message));
        const progress = message.progress ?? (working(message.state) ? before?.progress : undefined);
        states.set(keyOf(message), { state: message.state, progress });
      }
      if (keyOf(message) !== key) return;
      render();
      restAfter();
    });
  };
})();
