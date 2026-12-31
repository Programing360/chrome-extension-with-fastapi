import asyncio
import logging
import uuid
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware

from app import database
from app.auth import verify_api_key
from app.config import Settings, get_settings
from app.models import HealthResponse, ItemCreate, ItemResponse
from app.retry_worker import compute_next_retry_iso, retry_worker_loop
from app.supabase_client import (
    SupabaseSyncError,
    delete_item_from_supabase,
    upsert_item_to_supabase,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("api")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    await database.init_db(settings.resolved_database_path)
    stop_event = asyncio.Event()
    worker_task = asyncio.create_task(retry_worker_loop(settings, stop_event))
    try:
        yield
    finally:
        stop_event.set()
        await worker_task


settings = get_settings()

app = FastAPI(
    title="Web Clipper Sync API",
    description="Local-first FastAPI backend with Supabase mirroring and exponential-backoff retry queue.",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins_list,
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "X-API-Key"],
)


@app.get("/health", response_model=HealthResponse)
async def health_check(cfg: Settings = Depends(get_settings)):
    db_ok = await database.check_db_health(cfg.resolved_database_path)
    pending = await database.count_pending_retries(cfg.resolved_database_path) if db_ok else -1
    return HealthResponse(
        status="ok" if db_ok else "degraded",
        database="connected" if db_ok else "error",
        pending_retries=pending,
        supabase_configured=cfg.supabase_configured,
    )


@app.get("/items", response_model=list[ItemResponse])
async def get_items(cfg: Settings = Depends(get_settings)):
    items = await database.list_items(cfg.resolved_database_path)
    return [ItemResponse(**item) for item in items]


@app.post(
    "/items",
    response_model=ItemResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(verify_api_key)],
)
async def create_item(payload: ItemCreate, cfg: Settings = Depends(get_settings)):
    db_path = cfg.resolved_database_path
    item = {
        "id": str(uuid.uuid4()),
        "title": payload.title,
        "content": payload.content,
        "url": payload.url,
        "sync_status": "pending",
        "created_at": database.utc_now_iso(),
    }

    # 1. Persist locally first so user data is never lost
    await database.insert_item(db_path, item)
    logger.info("Saved item locally: id=%s", item["id"])

    # 2. Mirror to Supabase; enqueue for retry on failure
    try:
        await upsert_item_to_supabase(cfg, item)
        await database.update_item_sync_status(db_path, item["id"], "synced")
        item["sync_status"] = "synced"
        logger.info("Mirrored item to Supabase: id=%s", item["id"])
    except SupabaseSyncError as exc:
        next_retry_at = compute_next_retry_iso(cfg.retry_base_delay_seconds, 0)
        queue_id = await database.enqueue_retry(
            db_path=db_path,
            item_id=item["id"],
            action="upsert",
            payload=item,
            error_message=str(exc),
            max_attempts=cfg.retry_max_attempts,
            next_retry_at=next_retry_at,
        )
        logger.warning(
            "Supabase mirror failed for id=%s; enqueued retry queue_id=%s (next_retry_at=%s). Error: %s",
            item["id"],
            queue_id,
            next_retry_at,
            exc,
        )

    return ItemResponse(**item)


@app.delete(
    "/items/{item_id}",
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(verify_api_key)],
)
async def delete_item(item_id: str, cfg: Settings = Depends(get_settings)):
    db_path = cfg.resolved_database_path
    deleted = await database.delete_item(db_path, item_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Item '{item_id}' not found.",
        )

    logger.info("Deleted item locally: id=%s", item_id)

    try:
        await delete_item_from_supabase(cfg, item_id)
        logger.info("Deleted item from Supabase: id=%s", item_id)
        return {"deleted": True, "id": item_id, "sync_status": "synced"}
    except SupabaseSyncError as exc:
        next_retry_at = compute_next_retry_iso(cfg.retry_base_delay_seconds, 0)
        queue_id = await database.enqueue_retry(
            db_path=db_path,
            item_id=item_id,
            action="delete",
            payload={"id": item_id},
            error_message=str(exc),
            max_attempts=cfg.retry_max_attempts,
            next_retry_at=next_retry_at,
        )
        logger.warning(
            "Supabase delete failed for id=%s; enqueued retry queue_id=%s. Error: %s",
            item_id,
            queue_id,
            exc,
        )
        return {"deleted": True, "id": item_id, "sync_status": "pending_retry"}
