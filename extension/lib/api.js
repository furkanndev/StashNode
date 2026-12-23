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

  // A title as a file name, without the extension; empty when nothing usable is left. The
  // browser refuses a download whose name has any of the characters removed here.
  function fileStem(title) {
    const trim = (text) => text.replace(/^[. ]+|[. ]+$/g, "");
    const clean = (title ?? "")
      .replace(/[\\/:*?"<>|~]/g, " ")
      .replace(/\s+/g, " ")
      .replace(/\p{C}/gu, "");
    const stem = trim([...trim(clean)].slice(0, 120).join("")); // by code point, so an emoji stays whole
    return /^(con|prn|aux|nul|com\d|lpt\d)(\.|$)/i.test(stem) ? `_${stem}` : stem;
  }

  globalThis.StashApi = { normalizeServerUrl, originPattern, authHeaders, fileUrl, fileStem };
  if (typeof module !== "undefined") module.exports = globalThis.StashApi;
})();
