# Web Clipper Sync — Chrome Extension (MV3) + FastAPI + Supabase

## Overview
A reliable, local-first **Chrome Extension (Manifest V3)** and **FastAPI** backend system for capturing selected text (or page titles) from webpages and synchronizing them with **Supabase**.

The system follows a **local-first** approach to prevent data loss. Clipped text is first persisted in a local **SQLite** database (`aiosqlite`), then mirrored to **Supabase** via its REST API. If the third-party call fails or times out, the local save still succeeds and the operation is recorded in a persistent retry queue, which is automatically retried by a background worker using **exponential backoff**.

---

## Features
- Extract user-selected text or fallback page title + URL from any webpage (`content.js`)
- Send clipped data from Content Script to Popup/Background via `chrome.runtime.sendMessage`
- Persist extension settings (`apiUrl`, `apiKey`) and latest clip in `chrome.storage.local`
- Authenticate write requests (`POST /items`, `DELETE /items/{id}`) with `X-API-Key` (`401` on invalid/missing key)
- Restrict CORS strictly to `chrome-extension://<extension-id>`
- Store items locally in **SQLite** (`items` and `retry_queue` tables)
- Mirror items to **Supabase** (`clipped_items` table) using async `httpx`
- Track synchronization status (`synced`, `pending`, `failed`)
- Automatically retry failed syncs in a background `asyncio` worker with **exponential backoff + jitter**

---

## System Flow

```
User Highlights Text (or opens popup)
        |
        v
Content Script (content.js) ──chrome.runtime.sendMessage──> Popup UI (popup.html/js)
        |                                                           |
        └─────────(saved in chrome.storage.local via SW)────────────┤
                                                                    v
                                                    FastAPI Backend (X-API-Key + CORS)
                                                                    |
                                                                    v
                                                        Local SQLite Database
                                                          (Always Succeeds)
                                                                    |
                                                                    v
                                                          Supabase REST API
                                                                    |
                                                +-------------------+-------------------+
                                                |                                       |
                                                v                                       v
                                            Success                                  Failure
                                                |                                       |
                                                v                                       v
                                             Synced                                  Pending
                                                                                        |
                                                                                        v
                                                                                   Retry Queue
                                                                                        |
                                                                                        v
                                                                                Background Worker
                                                                             (Exponential Backoff)
                                                                                        |
                                                                                        v
                                                                              Retry Until Success
```

---

## Tech Stack

### Frontend (Chrome Extension)
- HTML, CSS, Vanilla JavaScript (no SPA framework)
- Chrome Extension Manifest V3 (`manifest.json`)
- Chrome Storage API (`chrome.storage.local`)
- Chrome Messaging API (`chrome.runtime.sendMessage` / `chrome.tabs.sendMessage`)

### Backend
- Python 3.11+
- FastAPI + Uvicorn
- Pydantic & `pydantic-settings`
- SQLite + `aiosqlite`
- `httpx` (async HTTP client)
- `asyncio` (lifespan background retry worker)

### Third-Party Storage
- **Supabase** (PostgreSQL + PostgREST API)

---

## Project Structure

```
.
├── .gitignore
├── README.md
├── extension.zip                   # Packaged extension ready for submission
├── backend/
│   ├── .env.example                # Environment variable template
│   ├── requirements.txt            # Python dependencies
│   └── app/
│       ├── __init__.py
│       ├── auth.py                 # X-API-Key constant-time validation
│       ├── config.py               # Pydantic settings (.env loader)
│       ├── database.py             # Async SQLite (items + retry_queue)
│       ├── main.py                 # FastAPI app, CORS, endpoints, lifespan
│       ├── models.py               # Pydantic request/response schemas
│       ├── retry_worker.py         # Exponential backoff background worker
│       └── supabase_client.py      # Async httpx client for Supabase REST API
└── extension/
    ├── manifest.json               # Manifest V3 configuration
    ├── background.js               # MV3 Service Worker
    ├── content.js                  # Extracts selected text / page title
    ├── popup.html                  # Extension popup UI
    ├── popup.css                   # Popup styling
    └── popup.js                    # Popup logic + chrome.storage.local
```

---

## How It Works
1. The user highlights text on any webpage (or opens the extension to capture the page title).
2. `content.js` extracts the selection/title and URL and sends it via `chrome.runtime.sendMessage`.
3. `popup.js` previews the clip and submits it to `POST /items` with the `X-API-Key` header.
4. FastAPI validates the API key, saves the record to SQLite (`items` table) with `sync_status = "pending"`, and immediately attempts to mirror it to Supabase.
5. If Supabase succeeds, `sync_status` is updated to `"synced"`.
6. If Supabase fails or times out (5s timeout), the local save **still succeeds (`201 Created`)** and the failure is recorded in the `retry_queue` table.
7. The background worker polls `retry_queue` every `5` seconds (`RETRY_POLL_INTERVAL_SECONDS`) and retries due jobs using **exponential backoff** (`base_delay * 2^attempt + jitter`) up to `RETRY_MAX_ATTEMPTS` (default `5`).

---

## Installation & Setup

### 1. Supabase Setup
In your Supabase **SQL Editor**, create the `clipped_items` table:

```sql
CREATE TABLE IF NOT EXISTS clipped_items (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    url TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
```

Copy your **Project URL** and **API Key** (`service_role` / secret key) from **Project Settings → API Keys**.

### 2. Backend Setup
```cmd
cd backend
python -m venv .venv
.venv\Scripts\activate.bat
.venv\Scripts\python.exe -m pip install -r requirements.txt
copy .env.example .env
```

Edit `backend/.env` with your actual values:
```env
API_KEY=your-secret-api-key-here
ALLOWED_ORIGIN=chrome-extension://your-extension-id-here
DATABASE_PATH=data/clipper.db
SUPABASE_URL=https://your-project-ref.supabase.co
SUPABASE_KEY=your-supabase-key-here
SUPABASE_TABLE=clipped_items
RETRY_POLL_INTERVAL_SECONDS=5
RETRY_MAX_ATTEMPTS=5
RETRY_BASE_DELAY_SECONDS=2
```

Run the FastAPI server:
```cmd
.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

- API Base URL: `http://127.0.0.1:8000`
- Interactive OpenAPI Docs: `http://127.0.0.1:8000/docs`

### 3. Load the Chrome Extension
1. Open Google Chrome and navigate to `chrome://extensions/`.
2. Enable **Developer mode** (top-right corner).
3. Click **Load unpacked** and select the `extension/` folder (or extract `extension.zip`).
4. Copy the generated **Extension ID** and update `ALLOWED_ORIGIN=chrome-extension://<extension-id>` in `backend/.env` (then restart `uvicorn`).
5. Click the extension icon → **⚙️ (Settings)** → enter Backend URL (`http://127.0.0.1:8000`) and your `X-API-Key` → **Save Settings**.

After making any changes to the extension files:
- Go back to `chrome://extensions/` and click **Reload (🔄)** on the extension.
- Refresh the webpage before testing `content.js`.

---

## Usage & API Examples (`curl`)

### Extension Usage
1. Open any webpage and highlight text with your mouse (or leave unselected to capture the page title).
2. Click the **Web Clipper** extension icon.
3. Review/edit Title, Content, and URL, then click **Save Clip**.
4. View saved items and their `synced` / `pending` / `failed` status in **Saved Items**.

### `curl` Examples

**Health Check:**
```bash
curl http://127.0.0.1:8000/health
```

**Create Item (Auth Required):**
```bash
curl -X POST http://127.0.0.1:8000/items \
  -H "Content-Type: application/json" \
  -H "X-API-Key: your-secret-api-key-here" \
  -d '{"title": "FastAPI Docs", "content": "Modern Python web framework", "url": "https://fastapi.tiangolo.com/"}'
```

**Unauthorized Request (`401 Unauthorized`):**
```bash
curl -i -X POST http://127.0.0.1:8000/items \
  -H "Content-Type: application/json" \
  -H "X-API-Key: wrong-key" \
  -d '{"title": "Test", "content": "Test"}'
```

**List Items:**
```bash
curl http://127.0.0.1:8000/items
```

**Delete Item (Auth Required):**
```bash
curl -X DELETE http://127.0.0.1:8000/items/<item-id> \
  -H "X-API-Key: your-secret-api-key-here"
```

---

## Retry Queue & Failure-Testing Demo
1. Temporarily set an invalid `SUPABASE_URL` (e.g. `https://invalid-host.supabase.co`) in `backend/.env` and restart `uvicorn`.
2. Save a clip from the extension or `curl`:
   - **Local Save Succeeds:** API returns `201 Created` with `sync_status: "pending"`.
   - **Failure Recorded:** Terminal logs `Supabase mirror failed ... enqueued retry queue_id=...` and the background worker retries with exponential backoff (`attempt=1/5`, `2/5`, ...).
3. Restore the valid `SUPABASE_URL` in `backend/.env` and restart `uvicorn`:
   - Within seconds, the worker logs `Retry succeeded for queue_id=...`, updates `sync_status` to `"synced"` in SQLite, and inserts the row into Supabase.

---

## Security Considerations & Third-Party Rationale
- **API Key Auth:** All write endpoints (`POST /items`, `DELETE /items/{id}`) require `X-API-Key`, validated using `secrets.compare_digest()` to prevent timing attacks (`401 Unauthorized` otherwise).
- **Restricted CORS:** `CORSMiddleware` only permits `chrome-extension://<id>` (never `*`). CORS protects browser contexts, while `X-API-Key` protects against direct non-browser clients (`curl`, scripts).
- **Secret Rotation:** `Settings.valid_api_keys` supports comma-separated keys (`API_KEY=old_key,new_key`), allowing zero-downtime key rotation while installed extensions update.
- **Secrets Hygiene:** `.env` is gitignored; only `.env.example` is committed.
- **Why Supabase:** Chosen over `webhook.site` because it provides real, persistent PostgreSQL storage, idempotent upserts (`Prefer: resolution=merge-duplicates`), and a clean REST API.

---

## Current Status
- [x] Chrome Extension (MV3) with `content.js`, `background.js`, `popup.html/css/js`
- [x] `chrome.storage.local` persistence
- [x] FastAPI backend with Pydantic validation & OpenAPI docs
- [x] `X-API-Key` authentication & restricted CORS
- [x] Local SQLite persistence (`items` + `retry_queue`)
- [x] Supabase mirroring + exponential backoff background retry worker

## Future Improvements
- Add automated `pytest` unit and integration tests
- Add Docker & `docker-compose` support
- Add structured JSON logging and metrics/monitoring
- Support dead-letter queue alerts or manual retry endpoint

---

## Project Context
Developed for **Phase 9: Chrome Extension + Python Backend + Third-Party Storage (Day 8)** — a full-stack local-first integration with fault-tolerant third-party synchronization.
