// The toolbar popup: the watch list and a way to the settings.
for (const element of document.querySelectorAll("[data-i18n]")) element.textContent = chrome.i18n.getMessage(element.dataset.i18n);
document.getElementById("options").addEventListener("click", (event) => {
  event.preventDefault();
  chrome.runtime.openOptionsPage();
});
document.querySelector('[data-watch="setup"]').addEventListener("click", () => chrome.runtime.openOptionsPage());
StashWatchList.startWatchList(document.body);
