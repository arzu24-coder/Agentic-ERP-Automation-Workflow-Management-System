"""Tests for the activity workflow routes."""

from __future__ import annotations

import pytest
from httpx import AsyncClient


@pytest.mark.anyio
async def test_list_activities_empty(client: AsyncClient):
    """GET /activities/ returns an empty list when no activities exist."""
    response = await client.get("/activities/")
    assert response.status_code == 200
    assert response.json() == []


@pytest.mark.anyio
async def test_create_activity(client: AsyncClient):
    """POST /activities/ creates a new activity."""
    payload = {
        "activity_name": "Send Email",
        "get_url": "https://example.com/api/send-email",
        "post_url": "https://example.com/api/send-email",
        "fields": ["connection_name", "email_address"],
    }
    response = await client.post("/activities/", json=payload)
    assert response.status_code == 201
    data = response.json()
    assert data["activity_name"] == "Send Email"
    assert data["get_url"] == "https://example.com/api/send-email"
    assert data["post_url"] == "https://example.com/api/send-email"
    assert data["fields"] == ["connection_name", "email_address"]
    assert data["id"] is not None


@pytest.mark.anyio
async def test_list_activities_after_create(client: AsyncClient):
    """GET /activities/ returns created activities."""
    payload = {
        "activity_name": "Create Ticket",
        "get_url": "https://example.com/api/tickets",
        "post_url": "https://example.com/api/tickets",
    }
    await client.post("/activities/", json=payload)

    response = await client.get("/activities/")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["activity_name"] == "Create Ticket"

