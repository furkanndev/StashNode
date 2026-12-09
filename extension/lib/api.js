// Small helpers for talking to a StashNode server.
(() => {
  function normalizeServerUrl(text) {
    const trimmed = (text || "").trim().replace(/\/+$/, "");
    return /^https?:\/\/[^/\s]+/i.test(trimmed) && URL.canParse(trimmed) ? trimmed : null;
  }

  // Match patterns for host permissions cannot carry a port.
  function originPattern(serverUrl) {
    const { protocol, hostname } = new URL(serverUrl);
    return `${protocol}//${hostname}/*`;
  }

  const authHeaders = (apiKey) => (apiKey ? { "X-API-Key": apiKey } : {});

  const fileUrl = (serverUrl, jobId, index) => `${serverUrl}/jobs/${jobId}/files/${index}`;

  globalThis.StashApi = { normalizeServerUrl, originPattern, authHeaders, fileUrl };
  if (typeof module !== "undefined") module.exports = globalThis.StashApi;
})();
