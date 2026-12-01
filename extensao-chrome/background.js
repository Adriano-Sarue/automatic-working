// Clicar no ícone da extensão abre o painel lateral (e concede acesso à aba atual via activeTab).
chrome.runtime.onInstalled.addListener(() => {
  chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: true }).catch(() => {});
});
