chrome.runtime.onInstalled.addListener(() => {
  chrome.storage.local.get(["apiUrl"], (result) => {
    if (!result.apiUrl) {
      chrome.storage.local.set({
        apiUrl: "http://127.0.0.1:8000"
      });
    }
  });
});

chrome.runtime.onMessage.addListener((message) => {
  if (message && message.type === "CLIP_DATA" && message.payload) {
    chrome.storage.local.set({ latestClip: message.payload });
  }
});
