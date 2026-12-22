// The toolbar popup: the Download and Watch tabs, and a way to the settings.
for (const element of document.querySelectorAll("[data-i18n]")) element.textContent = chrome.i18n.getMessage(element.dataset.i18n);
document.documentElement.lang = chrome.i18n.getUILanguage();
document.getElementById("options").addEventListener("click", (event) => {
  event.preventDefault();
  chrome.runtime.openOptionsPage();
});
StashPanel.startPanel(document.getElementById("panel"));
