const DEFAULT_API_URL = "http://127.0.0.1:8000";
const REQUEST_TIMEOUT_MS = 10000;

async function fetchWithTimeout(url, options = {}) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);
  try {
    return await fetch(url, { ...options, signal: controller.signal });
  } catch (err) {
    if (err.name === "AbortError") {
      throw new Error("Request timed out. Check Backend URL & server.");
    }
    throw err;
  } finally {
    clearTimeout(timer);
  }
}

const settingsPanel = document.getElementById("settingsPanel");
const toggleSettingsBtn = document.getElementById("toggleSettingsBtn");
const apiUrlInput = document.getElementById("apiUrlInput");
const apiKeyInput = document.getElementById("apiKeyInput");
const saveSettingsBtn = document.getElementById("saveSettingsBtn");

const clipForm = document.getElementById("clipForm");
const titleInput = document.getElementById("titleInput");
const contentInput = document.getElementById("contentInput");
const urlInput = document.getElementById("urlInput");
const selectionBadge = document.getElementById("selectionBadge");
const submitBtn = document.getElementById("submitBtn");
const statusMessage = document.getElementById("statusMessage");
const refreshBtn = document.getElementById("refreshBtn");
const itemsList = document.getElementById("itemsList");

function showStatus(text, isError = false) {
  statusMessage.textContent = text;
  statusMessage.className = `status ${isError ? "error" : "success"}`;
}

function applyClipPayload(payload) {
  if (!payload) return;
  titleInput.value = payload.title || "";
  contentInput.value = payload.content || "";
  urlInput.value = payload.url || "";
  selectionBadge.textContent = payload.hasSelection ? "Selected Text" : "Page Title";
}

function getStorage(keys) {
  return new Promise((resolve) => chrome.storage.local.get(keys, resolve));
}

function setStorage(data) {
  return new Promise((resolve) => chrome.storage.local.set(data, resolve));
}

async function getConfig() {
  const { apiUrl, apiKey } = await getStorage(["apiUrl", "apiKey"]);
  return {
    apiUrl: (apiUrl || DEFAULT_API_URL).replace(/\/+$/, ""),
    apiKey: apiKey || ""
  };
}

async function loadItems() {
  const { apiUrl } = await getConfig();
  try {
    const res = await fetchWithTimeout(`${apiUrl}/items`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const items = await res.json();
    renderItems(items);
  } catch (err) {
    itemsList.innerHTML = `<li class="empty">Could not load items (${err.message}).</li>`;
  }
}

function renderItems(items) {
  if (!items.length) {
    itemsList.innerHTML = `<li class="empty">No clipped items yet.</li>`;
    return;
  }

  itemsList.innerHTML = "";
  items.forEach((item) => {
    const li = document.createElement("li");
    li.className = "item-row";

    const top = document.createElement("div");
    top.className = "item-top";

    const title = document.createElement("span");
    title.className = "item-title";
    title.textContent = item.title;

    const badge = document.createElement("span");
    badge.className = `badge ${item.sync_status}`;
    badge.textContent = item.sync_status;

    top.appendChild(title);
    top.appendChild(badge);

    const content = document.createElement("p");
    content.className = "item-content";
    content.textContent = item.content;

    const actions = document.createElement("div");
    actions.className = "item-actions";

    const time = document.createElement("span");
    time.className = "subtitle";
    time.textContent = new Date(item.created_at).toLocaleTimeString();

    const delBtn = document.createElement("button");
    delBtn.className = "delete-btn";
    delBtn.textContent = "Delete";
    delBtn.addEventListener("click", () => deleteItem(item.id));

    actions.appendChild(time);
    actions.appendChild(delBtn);

    li.appendChild(top);
    li.appendChild(content);
    li.appendChild(actions);
    itemsList.appendChild(li);
  });
}

async function deleteItem(id) {
  const { apiUrl, apiKey } = await getConfig();
  if (!apiKey) {
    showStatus("Set your X-API-Key in Settings first.", true);
    settingsPanel.classList.remove("hidden");
    return;
  }

  try {
    const res = await fetchWithTimeout(`${apiUrl}/items/${encodeURIComponent(id)}`, {
      method: "DELETE",
      headers: { "X-API-Key": apiKey }
    });
    if (!res.ok) {
      const errData = await res.json().catch(() => ({}));
      throw new Error(errData.detail || `HTTP ${res.status}`);
    }
    showStatus("Item deleted.");
    await loadItems();
  } catch (err) {
    showStatus(`Delete failed: ${err.message}`, true);
  }
}

toggleSettingsBtn.addEventListener("click", () => {
  settingsPanel.classList.toggle("hidden");
});

saveSettingsBtn.addEventListener("click", async () => {
  const apiUrl = apiUrlInput.value.trim() || DEFAULT_API_URL;
  const apiKey = apiKeyInput.value.trim();
  await setStorage({ apiUrl, apiKey });
  settingsPanel.classList.add("hidden");
  showStatus("Settings saved to chrome.storage.local.");
  await loadItems();
});

refreshBtn.addEventListener("click", loadItems);

clipForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const { apiUrl, apiKey } = await getConfig();
  if (!apiKey) {
    showStatus("Please configure X-API-Key in Settings (⚙️).", true);
    settingsPanel.classList.remove("hidden");
    return;
  }

  submitBtn.disabled = true;
  submitBtn.textContent = "Saving...";

  try {
    const res = await fetchWithTimeout(`${apiUrl}/items`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-API-Key": apiKey
      },
      body: JSON.stringify({
        title: titleInput.value.trim(),
        content: contentInput.value.trim(),
        url: urlInput.value.trim() || null
      })
    });

    if (!res.ok) {
      const errData = await res.json().catch(() => ({}));
      throw new Error(errData.detail || `HTTP ${res.status}`);
    }

    const created = await res.json();
    showStatus(`Saved locally (sync: ${created.sync_status}).`);
    await loadItems();
  } catch (err) {
    showStatus(`Save failed: ${err.message}`, true);
  } finally {
    submitBtn.disabled = false;
    submitBtn.textContent = "Save Clip";
  }
});

// Listen for live messages from content.js
chrome.runtime.onMessage.addListener((message) => {
  if (message && message.type === "CLIP_DATA" && message.payload) {
    applyClipPayload(message.payload);
  }
});

document.addEventListener("DOMContentLoaded", async () => {
  const { apiUrl, apiKey, latestClip } = await getStorage([
    "apiUrl",
    "apiKey",
    "latestClip"
  ]);
  apiUrlInput.value = apiUrl || DEFAULT_API_URL;
  apiKeyInput.value = apiKey || "";

  if (!apiKey) {
    settingsPanel.classList.remove("hidden");
  }
  if (latestClip) {
    applyClipPayload(latestClip);
  }

  // Ask the active tab's content script for the current selection or page title
  chrome.tabs.query({ active: true, currentWindow: true }, (tabs) => {
    const activeTab = tabs[0];
    if (activeTab && activeTab.id) {
      chrome.tabs.sendMessage(
        activeTab.id,
        { type: "GET_PAGE_CLIP" },
        (response) => {
          if (!chrome.runtime.lastError && response && response.payload) {
            applyClipPayload(response.payload);
          }
        }
      );
    }
  });

  await loadItems();
});
