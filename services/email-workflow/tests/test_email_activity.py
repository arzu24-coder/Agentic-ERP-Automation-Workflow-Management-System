"""Tests for the EmailActivity adapter (mocks SMTP delivery)."""

from __future__ import annotations

import pytest

from app.activities.email import EmailActivity
from app.clients import email_sender


class _FakeSMTP:
    """Minimal stand-in for ``smtplib.SMTP`` used as a context manager."""

    last_message = None

    def __init__(self, *args, **kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False

    def starttls(self):
        pass

    def login(self, *args):
        pass

    def send_message(self, message):
        type(self).last_message = message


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


@pytest.mark.anyio
async def test_send_email_still_works_without_new_params(monkeypatch):
    monkeypatch.setattr(email_sender.settings, "smtp_host", "smtp.example.com")
    monkeypatch.setattr(email_sender.smtplib, "SMTP", _FakeSMTP)

    message_id = await email_sender.send_email(
        to="a@example.com", subject="Hi", body="plain body"
    )

    assert message_id.startswith("<")
    sent = _FakeSMTP.last_message
    assert sent["To"] == "a@example.com"
    assert sent["Subject"] == "Hi"
    assert "Cc" not in sent


@pytest.mark.anyio
async def test_send_email_with_cc_headers_and_attachments(monkeypatch):
    monkeypatch.setattr(email_sender.settings, "smtp_host", "smtp.example.com")
    monkeypatch.setattr(email_sender.smtplib, "SMTP", _FakeSMTP)

    await email_sender.send_email(
        to=["a@example.com"],
        cc=["b@example.com", "c@example.com"],
        subject="Re: Invoice",
        body="thanks",
        extra_headers={"In-Reply-To": "<orig@x>", "References": "<orig@x>"},
        attachments=[
            {"filename": "inv.pdf", "content_type": "application/pdf", "content": b"%PDF"}
        ],
    )

    sent = _FakeSMTP.last_message
    assert sent["Cc"] == "b@example.com, c@example.com"
    assert sent["In-Reply-To"] == "<orig@x>"
    assert sent["References"] == "<orig@x>"
    attachments = list(sent.iter_attachments())
    assert len(attachments) == 1
    assert attachments[0].get_filename() == "inv.pdf"
