"""Settings, from environment variables (``MTMT_*``) or a ``.env`` file."""

from __future__ import annotations

from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="MTMT_", env_file=".env", extra="ignore"
    )

    db: Path = Path("data/mtmt.sqlite")
    """SQLite database file (``MTMT_DB``)."""
    api_base_url: str = "https://m2.mtmt.hu/api"
    summary_url: str = "https://mtmt.hu/backend/200_backend.php"
    """Backend of the authors' public summary table (h-index, citations)."""
    timeout: float = Field(60.0, gt=0)
    """HTTP timeout in seconds."""
    max_retries: int = Field(5, ge=1)
    request_delay: float = Field(0.2, ge=0)
    """Pause after each request, to be polite to the API."""
    page_size: int = Field(100, ge=1, le=100)
    """Records per request; the API refuses more than 100."""
    concurrency: int = Field(4, ge=1, le=8)
    """Parallel requests when fetching authorship affiliations. Kept small on
    purpose: it is a public service and each request takes the server ~2-3 s."""
    unregistered_affiliations: bool = False
    """Also fetch details of unregistered authors' authorships (~3x more
    requests). They never have structured affiliations, only ORCID and
    free-text affiliation."""
    max_authors: int = Field(50, ge=0)
    """Default for ``graph --max-authors`` (0 = no limit)."""


def get_settings() -> Settings:
    return Settings()
