const test = require("node:test");
const assert = require("node:assert/strict");
const { createClient, sentText, isOpenHttp } = require("../../extension/lib/notify-settings.js");

const t = (key) => key;
const SRV = "https://srv";

// A server with a settings password, and the browser's memory for the session.
function setup({ settings = { serverUrl: SRV, apiKey: "k" }, session = null, answers = {} } = {}) {
  const requests = [];
  const memory = { value: session };
  const client = createClient({
    t,
    settings: async () => settings,
    session: { get: async () => memory.value, set: async (value) => (memory.value = value), clear: async () => (memory.value = null) },
    fetch: async (url, init) => {
      const path = url.slice(settings.serverUrl.length);
      requests.push({ path, method: init.method, headers: init.headers, body: init.body });
      const [status, body] = answers[`${init.method} ${path}`] ?? [404, { detail: "Not Found" }];
      return { ok: status < 400, status, json: async () => body };
    },
  });
  return { client, requests, memory };
}
const SAVED = { ntfy: { url: null }, telegram: { chat_id: null } };

test("without a server there is nothing to ask", async () => {
  const { client, requests } = setup({ settings: null });
  assert.deepEqual(await client.state(), { kind: "setup" });
  assert.equal(requests.length, 0);
});

test("the first visit chooses a password, later ones sign in", async () => {
  for (const passwordSet of [false, true]) {
    const { client } = setup({ answers: { "GET /settings/status": [200, { password_set: passwordSet }] } });
    assert.deepEqual(await client.state(), { kind: "password", passwordSet });
  }
});

test("signing in keeps the session for this server, never the password", async () => {
  for (const [passwordSet, path] of [[true, "/settings/login"], [false, "/settings/password"]]) {
    const { client, requests, memory } = setup({ answers: { [`POST ${path}`]: [200, { token: "tok" }] } });
    await client.signIn("gizli-parola", passwordSet);
    assert.deepEqual(memory.value, { serverUrl: SRV, token: "tok" });
    assert.equal(requests[0].headers["Content-Type"], "application/json");
    assert.equal(requests[0].headers["X-API-Key"], "k");
    assert.deepEqual(JSON.parse(requests[0].body), { password: "gizli-parola" });
  }
});

test("an open session reads the saved settings", async () => {
  const { client, requests } = setup({
    session: { serverUrl: SRV, token: "tok" },
    answers: { "GET /settings/status": [200, { password_set: true }], "GET /settings": [200, SAVED] },
  });
  assert.deepEqual(await client.state(), { kind: "open", saved: SAVED });
  assert.equal(requests[1].headers["X-Settings-Token"], "tok");
});

test("a session is never sent to another server", async () => {
  const { client, requests } = setup({
    session: { serverUrl: "https://eski", token: "tok" },
    answers: { "GET /settings/status": [200, { password_set: true }] },
  });
  assert.deepEqual(await client.state(), { kind: "password", passwordSet: true });
  assert.ok(requests.every((request) => !("X-Settings-Token" in request.headers)));
  assert.equal(requests.length, 1);
});

test("an ended session is forgotten and asks for the password", async () => {
  const { client, memory } = setup({
    session: { serverUrl: SRV, token: "old" },
    answers: { "GET /settings/status": [200, { password_set: true }], "GET /settings": [401, { detail: "x" }] },
  });
  assert.deepEqual(await client.state(), { kind: "password", passwordSet: true });
  assert.equal(memory.value, null);
});

test("a wrong API key is told apart from a wrong password", async () => {
  const key = setup({ answers: { "GET /settings/status": [401, { detail: "x" }] } });
  assert.deepEqual(await key.client.state(), { kind: "error", message: "errAuth" });
  const password = setup({ answers: { "POST /settings/login": [401, { detail: "Parola yanlış." }] } });
  await assert.rejects(password.client.signIn("yanlis", true), { message: "Parola yanlış.", status: 401 });
  assert.equal(password.memory.value, null);
});

test("a server that cannot be reached says so", async () => {
  const client = createClient({ t, settings: async () => ({ serverUrl: SRV }), session: { get: async () => null }, fetch: async () => { throw new TypeError("x"); } });
  assert.deepEqual(await client.state(), { kind: "error", message: "errUnreachable" });
});

test("the test notification names each channel's result", () => {
  assert.deepEqual(sentText({}, t), { text: "notifyNone", ok: false });
  assert.deepEqual(sentText({ ntfy: null, telegram: null }, t), { text: "ntfy: notifySent, Telegram: notifySent", ok: true });
  assert.deepEqual(sentText({ telegram: "HTTP 401" }, t), { text: "Telegram: notifyFailed (HTTP 401)", ok: false });
});

test("only an unencrypted address outside this computer is warned about", () => {
  assert.equal(isOpenHttp("http://192.168.1.5:18203"), true);
  for (const url of [SRV, "http://localhost:18203", "http://127.0.0.1:1", ""]) assert.equal(isOpenHttp(url), false, url);
});
