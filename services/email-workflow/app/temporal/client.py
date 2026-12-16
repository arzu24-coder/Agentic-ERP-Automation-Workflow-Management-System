"""Shared Temporal client singleton for the workflow-service API."""

from __future__ import annotations

from temporalio.client import Client

from app.config import settings

_client: Client | None = None


async def get_temporal_client() -> Client:
    """Return a lazily-connected, process-wide Temporal client."""
    global _client
    if _client is None:
        _client = await Client.connect(settings.temporal_host, namespace=settings.temporal_namespace)
    return _client
