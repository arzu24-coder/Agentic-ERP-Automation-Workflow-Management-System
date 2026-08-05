"""Workflow-service configuration — extends shared BaseAppSettings."""

from __future__ import annotations

from docforensic_common.config.settings import BaseAppSettings, configure_logging, get_logger
from pydantic_settings import SettingsConfigDict


class Settings(BaseAppSettings):
    """Workflow-service specific settings loaded from environment / .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # ── Database ──────────────────────────────────────────────────────────
    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/workflow_db"

    # ── Service identity ──────────────────────────────────────────────────
    service_name: str = "workflow-service"
    service_port: int = 8014

    # ── CORS ──────────────────────────────────────────────────────────────
    cors_origins: list[str] = ["*"]


settings = Settings()
configure_logging(settings.log_level)
logger = get_logger("workflow-service")
