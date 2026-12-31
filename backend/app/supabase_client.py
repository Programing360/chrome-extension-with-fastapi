import httpx

from app.config import Settings


class SupabaseSyncError(Exception):
    """Raised when mirroring an item to Supabase fails."""


def _base_supabase_url(settings: Settings) -> str:
    url = settings.supabase_url.rstrip("/")
    if url.endswith("/rest/v1"):
        url = url[: -len("/rest/v1")]
    return url


def _build_headers(settings: Settings) -> dict[str, str]:
    headers = {
        "apikey": settings.supabase_key,
        "Content-Type": "application/json",
        "Prefer": "resolution=merge-duplicates,return=minimal",
    }
    # Legacy Supabase anon/service_role keys are JWTs (eyJ...) and work with Bearer;
    # newer sb_publishable_/sb_secret_ keys only use the apikey header.
    if settings.supabase_key.startswith("eyJ"):
        headers["Authorization"] = f"Bearer {settings.supabase_key}"
    return headers


async def upsert_item_to_supabase(settings: Settings, item: dict) -> None:
    """Mirror a newly created item to the configured Supabase table."""
    if not settings.supabase_configured:
        raise SupabaseSyncError("Supabase credentials are not configured.")

    endpoint = f"{_base_supabase_url(settings)}/rest/v1/{settings.supabase_table}"
    payload = {
        "id": item["id"],
        "title": item["title"],
        "content": item["content"],
        "url": item.get("url"),
        "created_at": item["created_at"],
    }

    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.post(
                endpoint,
                headers=_build_headers(settings),
                json=payload,
            )
            response.raise_for_status()
    except httpx.HTTPError as exc:
        raise SupabaseSyncError(f"Supabase upsert failed: {exc}") from exc


async def delete_item_from_supabase(settings: Settings, item_id: str) -> None:
    """Mirror item deletion to the configured Supabase table."""
    if not settings.supabase_configured:
        raise SupabaseSyncError("Supabase credentials are not configured.")

    endpoint = f"{_base_supabase_url(settings)}/rest/v1/{settings.supabase_table}"
    params = {"id": f"eq.{item_id}"}

    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.delete(
                endpoint,
                headers=_build_headers(settings),
                params=params,
            )
            response.raise_for_status()
    except httpx.HTTPError as exc:
        raise SupabaseSyncError(f"Supabase delete failed: {exc}") from exc
