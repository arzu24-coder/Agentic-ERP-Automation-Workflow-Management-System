"""Application settings base class and structured logging setup."""

from __future__ import annotations

import logging
import os
import sys

import structlog
from pydantic_settings import BaseSettings, SettingsConfigDict


class BaseAppSettings(BaseSettings):
    """Fields common to every service — concrete services inherit and add more."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # General
    environment: str = "development"
    log_level: str = "INFO"

    # JWT
    secret_key: str = "change-me"
    algorithm: str = "HS256"

    # Secrets-at-rest encryption (Fernet key: `Fernet.generate_key()`)
    encryption_key: str | None = None
    access_token_expire_minutes: int = 60
    refresh_token_expire_days: int = 30

    # Redis
    redis_url: str = "redis://localhost:6379/0"

    # RabbitMQ
    rabbitmq_url: str = "amqp://guest:guest@localhost:5672/"


def configure_logging(log_level: str = "INFO") -> None:
    """Configure structlog with JSON output.

    Writes to stderr always, plus the shared log file at LOG_FILE_PATH.
    In Docker: LOG_FILE_PATH=/shared_logs/consolidate_logs.txt (all services,
    one file on the host at ./services/logs/consolidate_logs.txt).
    Locally: falls back to logs/consolidate_logs.txt relative to cwd.

    Every record is stamped with "service" (from SERVICE_NAME env var) so you
    can grep by service in the shared file.
    """

    # ── resolve log file path ─────────────────────────────────────────────
    # Docker injects /shared_logs/consolidate_logs.txt via x-common-env.
    # Local dev fallback keeps logs next to the running service.
    file_path: str = os.getenv("LOG_FILE_PATH", "logs/consolidate_logs.txt")

    # ── processors ───────────────────────────────────────────────────────
    processors = [
        structlog.contextvars.merge_contextvars,   # injects "service" field
        structlog.processors.add_log_level,
        structlog.processors.StackInfoRenderer(),
        structlog.dev.set_exc_info,
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.JSONRenderer(),
    ]

    wrapper_class = structlog.make_filtering_bound_logger(
        logging.getLevelName(log_level.upper()),
    )

    # ── build output stream ───────────────────────────────────────────────
    stream = sys.stderr

    if file_path:
        from pathlib import Path

        try:
            Path(file_path).parent.mkdir(parents=True, exist_ok=True)
        except Exception:
            pass

        class _Tee:
            """Write to multiple streams simultaneously."""
            def __init__(self, *streams):
                self._streams = streams

            def write(self, msg):
                for s in self._streams:
                    s.write(msg)
                return len(msg)

            def flush(self):
                for s in self._streams:
                    s.flush()

        try:
            f = open(file_path, "a", encoding="utf-8")
            stream = _Tee(sys.stderr, f)
        except Exception:
            stream = sys.stderr

    # ── configure structlog ───────────────────────────────────────────────
    structlog.configure(
        processors=processors,
        wrapper_class=wrapper_class,
        context_class=dict,
        logger_factory=structlog.PrintLoggerFactory(file=stream),
        cache_logger_on_first_use=True,
    )

    # ── stamp every log line with the service name ────────────────────────
    # SERVICE_NAME is set per-service via docker-compose environment block.
    # merge_contextvars (first processor) merges this into every log record.
    service_name: str = os.getenv("SERVICE_NAME", "unknown-service")
    structlog.contextvars.bind_contextvars(service=service_name)


def get_logger(name: str | None = None) -> structlog.stdlib.BoundLogger:
    """Return a structlog bound logger, optionally bound to *name*."""
    logger: structlog.stdlib.BoundLogger = structlog.get_logger()
    if name:
        logger = logger.bind(logger_name=name)
    return logger