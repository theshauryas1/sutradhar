"""Application configuration for Sutradhar backend."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings configurable via environment variables or .env."""

    model_config = SettingsConfigDict(
        env_prefix="SUTRADHAR_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Sutradhar"
    environment: Literal["local", "gcp"] = "local"
    host: str = "127.0.0.1"
    port: int = 8000

    # Storage & Security Adapters
    storage_backend: Literal["sqlite", "firestore", "cloudsql"] = "sqlite"
    blob_backend: Literal["local", "gcs"] = "local"
    armor_backend: Literal["local", "gcp"] = "local"
    auth_mode: Literal["local_dev", "google_oauth"] = "local_dev"
    queue_backend: Literal["local", "pubsub"] = "local"

    # Local persistence paths
    data_dir: Path = Field(
        default_factory=lambda: (
            Path("/tmp/.sutradhar_data")
            if os.environ.get("SUTRADHAR_ENVIRONMENT") == "gcp" or os.name != "nt"
            else Path(__file__).resolve().parents[3] / ".sutradhar_data"
        )
    )
    sqlite_filename: str = "sutradhar.db"
    frontend_dist_dir: Path | None = None

    # GCP optional settings (for Cloud Run / Firestore / Cloud SQL / GCS / Model Armor / Document AI / Pub/Sub)
    gcp_project_id: str | None = None
    gcp_region: str = "us-central1"
    firestore_database: str = "(default)"
    cloud_sql_dsn: str | None = None
    gcs_bucket: str | None = None
    model_armor_template: str | None = None
    documentai_processor: str | None = None
    pubsub_topic: str | None = None
    google_oauth_client_id: str | None = None
    enable_gcp_telemetry: bool = False

    # Execution & retry limits (capped at 2 tries total: 1 initial + 1 repair)
    preview_ttl_hours: int = 24
    max_qa_retries: int = 1
    max_security_retries: int = 1
    model_timeout_seconds: float = 90.0

    # Gemini Live API voice concierge model
    live_voice_model: str = "gemini-3.8-live"

    # LLM mode: "live" uses google-genai / ADK against Gemini API; "mock" enables deterministic offline tests
    llm_mode: Literal["live", "mock"] = "live"

    # CORS origins for local Vite dev server
    cors_origins: list[str] = Field(
        default_factory=lambda: [
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:4173",
        ]
    )

    @property
    def sqlite_path(self) -> Path:
        return self.data_dir / self.sqlite_filename

    @property
    def workspaces_dir(self) -> Path:
        return self.data_dir / "workspaces"

    @property
    def artifacts_dir(self) -> Path:
        return self.data_dir / "artifacts"


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    settings.workspaces_dir.mkdir(parents=True, exist_ok=True)
    settings.artifacts_dir.mkdir(parents=True, exist_ok=True)
    return settings
