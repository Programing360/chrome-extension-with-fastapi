import json
from datetime import datetime, timezone
from pathlib import Path
import aiosqlite


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


async def init_db(db_path: Path) -> None:
    """Create SQLite tables if they do not already exist."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(db_path) as db:
        await db.execute("PRAGMA journal_mode=WAL;")
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS items (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                content TEXT NOT NULL,
                url TEXT,
                sync_status TEXT NOT NULL DEFAULT 'pending',
                created_at TEXT NOT NULL
            )
            """
        )
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS retry_queue (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                item_id TEXT NOT NULL,
                action TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                retry_count INTEGER NOT NULL DEFAULT 0,
                max_attempts INTEGER NOT NULL DEFAULT 5,
                last_error TEXT,
                next_retry_at TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        await db.commit()


async def check_db_health(db_path: Path) -> bool:
    try:
        async with aiosqlite.connect(db_path) as db:
            await db.execute("SELECT 1;")
        return True
    except Exception:
        return False


async def insert_item(db_path: Path, item: dict) -> dict:
    async with aiosqlite.connect(db_path) as db:
        await db.execute(
            """
            INSERT INTO items (id, title, content, url, sync_status, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                item["id"],
                item["title"],
                item["content"],
                item.get("url"),
                item.get("sync_status", "pending"),
                item["created_at"],
            ),
        )
        await db.commit()
    return item


async def list_items(db_path: Path) -> list[dict]:
    async with aiosqlite.connect(db_path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT id, title, content, url, sync_status, created_at FROM items ORDER BY created_at DESC"
        ) as cursor:
            rows = await cursor.fetchall()
            return [dict(row) for row in rows]


async def get_item(db_path: Path, item_id: str) -> dict | None:
    async with aiosqlite.connect(db_path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT id, title, content, url, sync_status, created_at FROM items WHERE id = ?",
            (item_id,),
        ) as cursor:
            row = await cursor.fetchone()
            return dict(row) if row else None


async def delete_item(db_path: Path, item_id: str) -> bool:
    async with aiosqlite.connect(db_path) as db:
        cursor = await db.execute("DELETE FROM items WHERE id = ?", (item_id,))
        await db.commit()
        return cursor.rowcount > 0


async def update_item_sync_status(db_path: Path, item_id: str, sync_status: str) -> None:
    async with aiosqlite.connect(db_path) as db:
        await db.execute(
            "UPDATE items SET sync_status = ? WHERE id = ?",
            (sync_status, item_id),
        )
        await db.commit()


async def enqueue_retry(
    db_path: Path,
    item_id: str,
    action: str,
    payload: dict,
    error_message: str,
    max_attempts: int,
    next_retry_at: str,
) -> int:
    now = utc_now_iso()
    async with aiosqlite.connect(db_path) as db:
        cursor = await db.execute(
            """
            INSERT INTO retry_queue (
                item_id, action, payload_json, status, retry_count,
                max_attempts, last_error, next_retry_at, created_at, updated_at
            )
            VALUES (?, ?, ?, 'pending', 0, ?, ?, ?, ?, ?)
            """,
            (
                item_id,
                action,
                json.dumps(payload),
                max_attempts,
                error_message,
                next_retry_at,
                now,
                now,
            ),
        )
        await db.commit()
        return cursor.lastrowid


async def get_due_retries(db_path: Path, now_iso: str) -> list[dict]:
    async with aiosqlite.connect(db_path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            """
            SELECT * FROM retry_queue
            WHERE status = 'pending' AND next_retry_at <= ?
            ORDER BY id ASC
            """,
            (now_iso,),
        ) as cursor:
            rows = await cursor.fetchall()
            return [dict(row) for row in rows]


async def mark_retry_completed(db_path: Path, queue_id: int) -> None:
    now = utc_now_iso()
    async with aiosqlite.connect(db_path) as db:
        await db.execute(
            "UPDATE retry_queue SET status = 'completed', updated_at = ? WHERE id = ?",
            (now, queue_id),
        )
        await db.commit()


async def schedule_next_retry(
    db_path: Path,
    queue_id: int,
    retry_count: int,
    status: str,
    last_error: str,
    next_retry_at: str,
) -> None:
    now = utc_now_iso()
    async with aiosqlite.connect(db_path) as db:
        await db.execute(
            """
            UPDATE retry_queue
            SET retry_count = ?, status = ?, last_error = ?, next_retry_at = ?, updated_at = ?
            WHERE id = ?
            """,
            (retry_count, status, last_error, next_retry_at, now, queue_id),
        )
        await db.commit()


async def count_pending_retries(db_path: Path) -> int:
    async with aiosqlite.connect(db_path) as db:
        async with db.execute(
            "SELECT COUNT(*) FROM retry_queue WHERE status = 'pending'"
        ) as cursor:
            row = await cursor.fetchone()
            return row[0] if row else 0
