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

    # ── Redis (execution event streaming) ───────────────────────────────────
    redis_url: str = "redis://localhost:6380/0"
    sse_heartbeat_seconds: int = 15
    sse_max_duration_seconds: int = 3600

    # ── Service identity ──────────────────────────────────────────────────
    service_name: str = "workflow-service"
    service_port: int = 8014

    # ── CORS ──────────────────────────────────────────────────────────────
    cors_origins: list[str] = ["*"]

    # ── Temporal ──────────────────────────────────────────────────────────
    temporal_host: str = "localhost:7233"
    temporal_namespace: str = "default"
    temporal_task_queue: str = "workflow-task-queue"

    # ── Model service endpoints (Activity Registry adapters) ──────────────
    # Existing Invoice Model Service — never hardcode a host, always configurable.
    invoice_model_url: str = "http://invoice-service:8000/process"

    # ── SMTP (email_send activity fallback when a connection has no override) ──
    smtp_host: str | None = "smtp.gmail.com"
    smtp_port: int = 587
    smtp_username: str | None = "yesautomate.test@gmail.com"
    smtp_password: str | None = "osoh orbp slzx wtkl"
    smtp_from: str | None = "yesautomate.test@gmail.com"
    smtp_use_tls: bool = True

    # Shared IMAP credentials used by the email_receive activity.
    # imap_host: str | None = "imap.gmail.com"
    # imap_port: int = 993
    # imap_username: str | None = "yesautomate.test@gmail.com"
    # imap_password: str | None = "osoh orbp slzx wtkl"
    # imap_use_tls: bool = True
    imap_host: str | None = "imap.gmail.com"
    imap_port: int = 993
    imap_username: str | None = "arzumehreen050@gmail.com"
    imap_password: str | None = "ijiqtpigpokzzcmi"
    imap_use_tls: bool = True

    email_attachment_storage_path: str = "./data/email-attachments"  

    # AWS S3 configuration for email attachment storage
    aws_access_key_id: str | None = None
    aws_secret_access_key: str | None = None
    aws_region: str = "ap-south-1"

    s3_bucket_name: str = "the-doc-forensics"
    s3_email_attachment_prefix: str = "workflow"

    # Microsoft Graph settings for the isolated outlook_email_receive activity.
    outlook_tenant_id: str | None = None
    outlook_client_id: str | None = None
    outlook_client_secret: str | None = None
    outlook_user_email: str | None = None
    outlook_graph_base_url: str = "https://graph.microsoft.com/v1.0"
    outlook_default_folder: str = "Inbox"
    outlook_attachment_storage_path: str = "storage/outlook/attachments"
    outlook_graph_timeout_seconds: float = 30.0
    outlook_graph_max_retries: int = 3


settings = Settings()
configure_logging(settings.log_level)
logger = get_logger("workflow-service")
