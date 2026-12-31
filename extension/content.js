(() => {
  function extractClipData() {
    const selectedText = window.getSelection ? window.getSelection().toString().trim() : "";
    const pageTitle = document.title ? document.title.trim() : "Untitled Page";
    const pageUrl = window.location.href;

    return {
      title: pageTitle,
      content: selectedText || pageTitle,
      url: pageUrl,
      hasSelection: Boolean(selectedText)
    };
  }

  function sendClipToExtension() {
    const payload = extractClipData();
    try {
      chrome.runtime.sendMessage({
        type: "CLIP_DATA",
        payload
      });
    } catch (_err) {
      // Extension context may be invalidated on reload; safe to ignore.
    }
  }

  // Send updated selection whenever the user finishes highlighting text
  document.addEventListener("mouseup", () => {
    const selected = window.getSelection ? window.getSelection().toString().trim() : "";
    if (selected) {
      sendClipToExtension();
    }
  });

  // Respond when the popup asks for the current page clip
  chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
    if (message && message.type === "GET_PAGE_CLIP") {
      sendResponse({ payload: extractClipData() });
    }
  });
})();
