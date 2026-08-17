"""Tests for the direct email receive route."""

from __future__ import annotations

import pytest
from httpx import AsyncClient


@pytest.mark.anyio
async def test_receive_email_route_reads_mailbox(client: AsyncClient, monkeypatch):
    await client.post(
        "/email/",
        json={
            "owner_email": "owner@test.com",
            "email_address": "inbox@test.com",
            "provider": "gmail",
        },
    )

    captured: dict = {}

    async def fake_receive_emails(**kwargs):
        captured.update(kwargs)
        return [{"message_id": "message-1", "subject": "Invoice", "attachments": []}]

    monkeypatch.setattr("app.routes.email_receive.receive_emails", fake_receive_emails)

    response = await client.post(
        "/email/receive/",
        json={
            "connection_id": 1,
            "search": {"subject_contains": "invoice", "has_attachment": False},
            "attachment": {"download": False},
        },
    )

    assert response.status_code == 200
    assert response.json() == {
        "messages": [{"message_id": "message-1", "subject": "Invoice", "attachments": []}],
        "count": 1,
    }
    assert captured["provider"] == "gmail"
    assert captured["search"]["subject_contains"] == "invoice"


@pytest.mark.anyio
async def test_receive_email_route_returns_not_found_for_unknown_connection(client: AsyncClient):
    response = await client.post("/email/receive/", json={"connection_id": 999})

    assert response.status_code == 404
    assert "not found" in response.json()["detail"]
