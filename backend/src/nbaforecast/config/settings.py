"""Application settings loaded from environment variables (NBAF_ prefix)."""

import os
from functools import lru_cache
from typing import Annotated, Literal

from pydantic import BeforeValidator, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """All runtime configuration, sourced from NBAF_-prefixed environment variables."""

    model_config = SettingsConfigDict(
        env_prefix="NBAF_",
        # The .env lives at the repo root, but host-side tools (alembic, backfill) run
        # from backend/ — check the parent too. Missing paths are ignored; the last
        # existing file wins, and real environment variables override both.
        env_file=("../.env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ── Postgres ──────────────────────────────────────────────────────────
    # Full async SQLAlchemy URL, e.g. postgresql+asyncpg://user:pass@host/db
    postgres_url: str
    # The ask page's own read-only login (scripts/create_ask_role.py creates it from this URL).
    # Without it the ask endpoint answers 503; it never falls back to postgres_url.
    ask_postgres_url: str | None = None

    # ── Redis ─────────────────────────────────────────────────────────────
    redis_url: str = "redis://localhost:6379/0"
    # Every open live stream holds one connection; redis-py's own default stops at 100.
    redis_max_connections: int = 1000

    # ── MinIO / S3 ────────────────────────────────────────────────────────
    s3_endpoint_url: str = "http://localhost:9000"
    s3_access_key: SecretStr = SecretStr("minioadmin")
    s3_secret_key: SecretStr = SecretStr("minioadmin")
    s3_bucket: str = "nbaforecast"

    # ── MLflow ────────────────────────────────────────────────────────────
    mlflow_tracking_uri: str = "http://localhost:5000"

    # ── Ingestion (nba_api / pbpstats) ────────────────────────────────────
    # stats.nba.com is finicky: throttle calls, retry with backoff, send real headers.
    ingest_throttle_seconds: float = 0.6
    ingest_request_timeout: int = 60
    ingest_max_retries: int = 5
    ingest_user_agent: str = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    )
    # Route stats.nba.com through a Chrome-impersonated TLS handshake (curl_cffi). Akamai
    # stalls non-browser fingerprints (verified 2026-07-05); harmless when not blocked.
    ingest_impersonate: bool = True
    # Local cache directory pbpstats writes raw responses into.
    pbpstats_cache_dir: str = "data/pbpstats_cache"
    # Root of the silver Parquet analytical store (partitioned by season_start_year).
    parquet_root: str = "data/silver"
    # Nightly ingest schedule (cron + timezone) and how many games ingest at once during a
    # backfill. The shared request throttle still bounds the upstream call rate, so this only
    # overlaps network latency across games; keep it modest to stay clear of rate limits.
    ingest_daily_cron: str = "0 6 * * *"
    ingest_timezone: str = "America/New_York"
    ingest_concurrency: int = 4

    # ── Live win odds (live/) ─────────────────────────────────────────────
    # Seconds between checks while a game is on. The floor keeps us polite to the feed.
    live_poll_seconds: float = Field(default=10.0, ge=5.0)
    # A live game nobody has checked for this long is shown as stale. Keep it above a few polls.
    live_stale_after_seconds: int = 45

    # ── App ───────────────────────────────────────────────────────────────
    env: Literal["development", "test", "production"] = "development"
    log_level: Annotated[
        Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"],
        BeforeValidator(str.upper),
    ] = "INFO"
    api_host: str = "0.0.0.0"
    api_port: int = 8000

    def configure_mlflow_env(self) -> None:
        """Expose S3 credentials as AWS SDK env vars so MLflow's boto3 client picks them up."""
        os.environ.setdefault("AWS_ACCESS_KEY_ID", self.s3_access_key.get_secret_value())
        os.environ.setdefault("AWS_SECRET_ACCESS_KEY", self.s3_secret_key.get_secret_value())
        os.environ.setdefault("MLFLOW_S3_ENDPOINT_URL", self.s3_endpoint_url)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-level Settings singleton (cached after first call)."""
    return Settings()
