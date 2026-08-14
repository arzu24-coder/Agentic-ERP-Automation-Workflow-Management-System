"""Tests for the EmailActivity adapter (mocks SMTP delivery)."""

from __future__ import annotations

import pytest

from app.activities.email import EmailActivity


@pytest.mark.anyio
async def test_email_activity_sends_with_resolved_template(monkeypatch):
    sent: dict = {}

    async def fake_send_email(*, to, subject, body, connection=None):
        sent["to"] = to
        sent["subject"] = subject
        sent["body"] = body
        return "msg-123"

    monkeypatch.setattr("app.activities.email.send_email", fake_send_email)

    activity = EmailActivity()
    config = {
        "to": "manager@example.com",
        "subject": "Invoice Processed",
        # Assumes the dispatcher already resolved templates (per app/services/template.py).
        "body_template": "Invoice INV-1001 processed. Total: 50000",
    }
    result = await activity.run({}, config, {})

    assert result["success"] is True
    assert result["data"]["message_id"] == "msg-123"
    assert result["data"]["to"] == "manager@example.com"
    assert sent["subject"] == "Invoice Processed"


@pytest.mark.anyio
async def test_email_activity_requires_to_and_subject():
    activity = EmailActivity()
    result = await activity.run({}, {"subject": "only subject"}, {})
    assert result["success"] is False
    assert "required" in result["error"]


@pytest.mark.anyio
async def test_email_activity_unknown_connection_fails(monkeypatch):
    class _FakeSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc_info):
            return False

        async def get(self, model, ident):
            return None

    class _FakeSessionLocal:
        def __call__(self):
            return _FakeSession()

    monkeypatch.setattr("app.activities.email.SessionLocal", _FakeSessionLocal())

    activity = EmailActivity()
    config = {"to": "a@example.com", "subject": "s", "connection_id": 999}
    result = await activity.run({}, config, {})

    assert result["success"] is False
    assert "999" in result["error"]
