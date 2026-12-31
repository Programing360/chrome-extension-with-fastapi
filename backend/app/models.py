from pydantic import BaseModel, Field, field_validator


class ItemCreate(BaseModel):
    """Payload submitted by the Chrome Extension to save a clipped item."""

    title: str = Field(..., min_length=1, max_length=500)
    content: str = Field(..., min_length=1, max_length=20000)
    url: str | None = Field(default=None, max_length=2048)

    @field_validator("title", "content")
    @classmethod
    def strip_non_empty(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field cannot be empty or whitespace only.")
        return cleaned

    @field_validator("url")
    @classmethod
    def clean_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class ItemResponse(BaseModel):
    """Representation of a persisted clipped item."""

    id: str
    title: str
    content: str
    url: str | None = None
    sync_status: str
    created_at: str


class HealthResponse(BaseModel):
    """Health check response."""

    status: str
    database: str
    pending_retries: int
    supabase_configured: bool
