# Web Clipper Sync — Chrome Extension (MV3) + FastAPI + Supabase

A local-first full-stack web clipper: a **Manifest V3 Chrome Extension** extracts selected text (or page title) from any webpage and sends it to a **FastAPI** backend, which persists the item locally in **SQLite** and mirrors it to **Supabase** with an **exponential-backoff retry queue** for fault tolerance.

---

## Architecture

```
User highlights text (or opens popup) on a webpage
        │
        ▼
Content Script (content.js) ──chrome.runtime.sendMessage──▶ Popup UI (popup.html/js)
        │                                                           │
        └──────────(cached in chrome.storage.local via SW)──────────┤
                                                                    ▼
                                                    FastAPI Backend (X-API-Key + CORS)
                                                        │                       │
                                                        ▼                       ▼
                                                Local SQLite DB          Supabase REST API
                                                (always succeeds)       (mirrored after save)
                                                                                │
                                                                         (on failure)
                                                                                ▼
                                                                    SQLite Retry Queue
                                                                    (Exponential Backoff
                                                                     Background Worker)
```

---

## Project Structure

```
.
├── .gitignore
├── README.md
├── extension.zip               # Packaged unpacked extension
├── backend/
│   ├── .env.example            # Environment variable template
│   ├── requirements.txt        # Python dependencies
│   └── app/
│       ├── __init__.py
│       ├── auth.py             # X-API-Key constant-time validation
│       ├── config.py           # Pydantic settings (.env loader)
│       ├── database.py         # Async SQLite (items + retry_queue)
│       ├── main.py             # FastAPI app, CORS, endpoints, lifespan
│       ├── models.py           # Pydantic request/response schemas
│       ├── retry_worker.py     # Exponential backoff background worker
│       └── supabase_client.py  # Async httpx client for Supabase REST API
└── extension/
    ├── manifest.json           # Manifest V3 config
    ├── background.js           # MV3 Service Worker
    ├── content.js              # Extracts selection / page title
    ├── popup.html              # Extension popup UI
    ├── popup.css               # Popup styling
    └── popup.js                # Popup logic + chrome.storage.local
```

---

## Setup Instructions

### 1. Supabase Setup
Create a table named `clipped_items` in your Supabase SQL Editor:

```sql
CREATE TABLE IF NOT EXISTS clipped_items (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    url TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
```

Copy your **Project URL** (`SUPABASE_URL`) and **API Key** (`SUPABASE_KEY`) from **Project Settings → API**.

### 2. Chrome Extension Setup (`Load unpacked`)
1. Open Chrome and navigate to `chrome://extensions/`.
2. Enable **Developer mode** (top-right toggle).
3. Click **Load unpacked** and select the `extension/` folder (or unzip `extension.zip` and select it).
4. Copy the generated **Extension ID** (e.g., `abcdefghijklmnop...`).
5. Click the extension icon → click **⚙️ (Settings)** → enter:
   - **Backend URL:** `http://127.0.0.1:8000`
   - **X-API-Key:** the same key you set in `backend/.env`

### 3. Python Backend Setup
```bash
cd backend
python -m venv .venv

# Windows PowerShell:
.venv\Scripts\Activate.ps1
# macOS/Linux:
# source .venv/bin/activate

pip install -r requirements.txt
cp .env.example .env
```

Edit `backend/.env` and set:
- `API_KEY` — a strong random secret
- `ALLOWED_ORIGIN=chrome-extension://<your-extension-id>`
- `SUPABASE_URL` and `SUPABASE_KEY`

Start the FastAPI server:
```bash
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Interactive OpenAPI docs are available at `http://127.0.0.1:8000/docs`.

---

## API Examples (`curl`)

### Health Check
```bash
curl http://127.0.0.1:8000/health
```

### Create Item (Auth Required)
```bash
curl -X POST http://127.0.0.1:8000/items \
  -H "Content-Type: application/json" \
  -H "X-API-Key: your-secret-api-key-here" \
  -d '{
    "title": "FastAPI Documentation",
    "content": "FastAPI is a modern, fast web framework for building APIs with Python.",
    "url": "https://fastapi.tiangolo.com/"
  }'
```

### Unauthorized Request (Returns `401`)
```bash
curl -i -X POST http://127.0.0.1:8000/items \
  -H "Content-Type: application/json" \
  -H "X-API-Key: wrong-key" \
  -d '{"title": "Test", "content": "Test"}'
```

### List Items
```bash
curl http://127.0.0.1:8000/items
```

### Delete Item (Auth Required)
```bash
curl -X DELETE http://127.0.0.1:8000/items/<item-id> \
  -H "X-API-Key: your-secret-api-key-here"
```

---

## Retry Queue & Failure Handling

1. **Local-First Persistence:** `POST /items` writes to SQLite (`items` table) first with `sync_status = 'pending'`. Even if Supabase is unreachable, the local write succeeds and the API returns `201 Created`.
2. **Failure Recording:** If the Supabase `httpx` request fails or times out (5s timeout), the exception is caught and a job is inserted into the SQLite `retry_queue` table (`status = 'pending'`, `retry_count = 0`).
3. **Exponential Backoff Worker:** An `asyncio` background task started via FastAPI `lifespan` polls `retry_queue` every `RETRY_POLL_INTERVAL_SECONDS` (default `5s`). For each due job:
   - Retries the `upsert` or `delete` operation against Supabase.
   - On success: marks the queue record `completed` and updates `items.sync_status = 'synced'`.
   - On failure: increments `retry_count` and schedules `next_retry_at` using `base_delay * (2 ** attempt) + jitter` (e.g., 2s → 4s → 8s → 16s...). After `RETRY_MAX_ATTEMPTS`, the job is marked `failed`.

### How to Run the Failure-Test Demo
1. Temporarily set an invalid `SUPABASE_URL` (e.g. `https://invalid-host.supabase.co`) in `backend/.env` and restart `uvicorn`.
2. Clip an item from the extension or `curl`. Observe `201 Created` with `sync_status: "pending"` and a warning log in the terminal showing `enqueued retry queue_id=...`.
3. Watch the terminal logs as the retry worker attempts retries with exponential backoff.
4. Restore the valid `SUPABASE_URL` in `backend/.env` and restart `uvicorn`. Within seconds, the worker retries and logs `Retry succeeded`, updating `sync_status` to `synced` in SQLite and inserting the row into Supabase.

---

## Security Considerations

- **API Key Authentication:** Write endpoints (`POST /items`, `DELETE /items/{id}`) require `X-API-Key`, validated with `secrets.compare_digest()` to prevent timing attacks. Missing/invalid keys return `401 Unauthorized`.
- **Restricted CORS:** `CORSMiddleware` only allows `chrome-extension://<id>` from `.env` (never `*`). CORS protects browser contexts, while `X-API-Key` protects against direct non-browser clients (`curl`, scripts).
- **Secret Management:** All secrets live in `.env` (gitignored); only `.env.example` is committed.
- **Zero-Downtime Secret Rotation:** `Settings.valid_api_keys` supports comma-separated keys (`API_KEY=old_key,new_key`). During rotation, both keys are accepted while the extension updates, and the old key is removed once traffic migrates.

---

## Third-Party Storage Choice Rationale: Supabase

**Supabase** was chosen over `webhook.site` and other options because:
- It provides **real, persistent PostgreSQL storage** with a clean REST API (`PostgREST`), requiring no extra SDK bloat.
- Upserts (`Prefer: resolution=merge-duplicates`) make retries **idempotent**, preventing duplicate rows if a retry occurs after a partial network timeout.
- Rows can be inspected immediately in the Supabase Table Editor.
