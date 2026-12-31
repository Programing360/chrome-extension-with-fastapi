import asyncio
import json
import logging
import random
from datetime import datetime, timedelta, timezone

from app import database
from app.config import Settings
from app.supabase_client import (
    SupabaseSyncError,
    delete_item_from_supabase,
    upsert_item_to_supabase,
)

logger = logging.getLogger("retry_worker")


def compute_next_retry_iso(base_delay_seconds: int, attempt: int) -> str:
    """Calculate next retry timestamp using exponential backoff + jitter."""
    delay = base_delay_seconds * (2 ** attempt) + random.uniform(0, 0.5)
    next_time = datetime.now(timezone.utc) + timedelta(seconds=delay)
    return next_time.isoformat()


async def process_due_retries(settings: Settings) -> None:
    """Process all pending retry_queue records whose next_retry_at has elapsed."""
    db_path = settings.resolved_database_path
    now_iso = database.utc_now_iso()
    due_jobs = await database.get_due_retries(db_path, now_iso)

    for job in due_jobs:
        queue_id = job["id"]
        item_id = job["item_id"]
        action = job["action"]
        payload = json.loads(job["payload_json"])
        attempt = job["retry_count"] + 1

        logger.info(
            "Retrying queue_id=%s item_id=%s action=%s attempt=%s/%s",
            queue_id,
            item_id,
            action,
            attempt,
            job["max_attempts"],
        )

        try:
            if action == "upsert":
                await upsert_item_to_supabase(settings, payload)
                await database.update_item_sync_status(db_path, item_id, "synced")
            elif action == "delete":
                await delete_item_from_supabase(settings, item_id)
            else:
                logger.warning("Unknown retry action '%s' for queue_id=%s", action, queue_id)

            await database.mark_retry_completed(db_path, queue_id)
            logger.info(
                "Retry succeeded for queue_id=%s item_id=%s action=%s",
                queue_id,
                item_id,
                action,
            )
        except SupabaseSyncError as exc:
            if attempt >= job["max_attempts"]:
                await database.schedule_next_retry(
                    db_path=db_path,
                    queue_id=queue_id,
                    retry_count=attempt,
                    status="failed",
                    last_error=str(exc),
                    next_retry_at=now_iso,
                )
                if action == "upsert":
                    await database.update_item_sync_status(db_path, item_id, "failed")
                logger.error(
                    "Retry exhausted for queue_id=%s item_id=%s after %s attempts: %s",
                    queue_id,
                    item_id,
                    attempt,
                    exc,
                )
            else:
                next_retry_at = compute_next_retry_iso(
                    settings.retry_base_delay_seconds, attempt
                )
                await database.schedule_next_retry(
                    db_path=db_path,
                    queue_id=queue_id,
                    retry_count=attempt,
                    status="pending",
                    last_error=str(exc),
                    next_retry_at=next_retry_at,
                )
                logger.warning(
                    "Retry failed for queue_id=%s (attempt %s/%s). Next retry at %s. Error: %s",
                    queue_id,
                    attempt,
                    job["max_attempts"],
                    next_retry_at,
                    exc,
                )


async def retry_worker_loop(settings: Settings, stop_event: asyncio.Event) -> None:
    """Continuously poll the retry queue until stop_event is set."""
    logger.info(
        "Retry worker started (poll_interval=%ss, base_delay=%ss, max_attempts=%s)",
        settings.retry_poll_interval_seconds,
        settings.retry_base_delay_seconds,
        settings.retry_max_attempts,
    )
    while not stop_event.is_set():
        try:
            await process_due_retries(settings)
        except Exception as exc:
            logger.exception("Unexpected error in retry worker loop: %s", exc)

        try:
            await asyncio.wait_for(
                stop_event.wait(), timeout=settings.retry_poll_interval_seconds
            )
        except asyncio.TimeoutError:
            continue
    logger.info("Retry worker stopped.")
