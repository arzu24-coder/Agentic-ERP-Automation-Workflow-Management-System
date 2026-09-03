"""Tests for the Gmail workflow activities (search / reply / forward / move / delete).

The IMAP/SMTP layer is replaced by a fake connector; the DB lookup is replaced
by a fake session, mirroring ``tests/test_email_activity.py`` conventions.
"""

from __future__ import annotations

import pytest

from app.activities.gmail_delete import GmailDeleteActivity
from app.activities.gmail_forward import GmailForwardActivity
from app.activities.gmail_move import GmailMoveActivity
from app.activities.gmail_reply import GmailReplyActivity
from app.activities.gmail_search import GmailSearchActivity


class _FakeConnection:
    def __init__(self, provider: str = "gmail"):
        self.id = 7
        self.provider = provider
        self.email_address = "bot@example.com"


class _FakeSession:
    def __init__(self, connection):
        self._connection = connection

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc_info):
        return False

    async def get(self, model, ident):
        return self._connection


class _FakeSessionLocal:
    def __init__(self, connection):
        self._connection = connection

    def __call__(self):
        return _FakeSession(self._connection)


class FakeConnector:
    def __init__(self, rows=None, raise_on=None):
        self.rows = rows if rows is not None else []
        self.raise_on = raise_on
        self.calls: dict[str, dict] = {}

    async def search_messages(self, folder, criteria=None, uid=None, limit=50):
        self.calls["search_messages"] = {
            "folder": folder,
            "criteria": criteria,
            "uid": uid,
            "limit": limit,
        }
        if self.raise_on == "search_messages":
            raise RuntimeError("imap down")
        if uid:
            return [{"folder": folder, "uid": uid, "message_id": "<by-uid>"}]
        return self.rows[:limit]

    async def reply_message(self, folder, uid, comment, reply_all=False):
        self.calls["reply_message"] = locals()
        return {"replied": True, "folder": folder, "uid": uid, "to": "sender@x"}

    async def forward_message(self, folder, uid, to, comment=""):
        self.calls["forward_message"] = locals()
        return {"forwarded": True, "folder": folder, "uid": uid, "to": to}

    async def move_message(self, folder, uid, dest_folder):
        self.calls["move_message"] = locals()
        return {"moved": True, "folder": folder, "uid": uid, "dest_folder": dest_folder}

    async def delete_message(self, folder, uid, hard=False):
        self.calls["delete_message"] = locals()
        return {"deleted": True, "hard": hard, "folder": folder, "uid": uid}


@pytest.fixture
def wire(monkeypatch):
    """Patch the shared DB + connector factory used by every gmail activity."""

    def _wire(connector, provider="gmail", connection=True):
        conn = _FakeConnection(provider) if connection else None
        monkeypatch.setattr(
            "app.activities.gmail_base.SessionLocal", _FakeSessionLocal(conn)
        )
        monkeypatch.setattr(
            "app.activities.gmail_base.get_connector", lambda p, c: connector
        )
        return connector

    return _wire


# ── gmail_search ────────────────────────────────────────────────────────


@pytest.mark.anyio
async def test_gmail_search_returns_messages_and_first(wire):
    rows = [
        {"folder": "INBOX", "uid": "10", "message_id": "<a>"},
        {"folder": "INBOX", "uid": "9", "message_id": "<b>"},
    ]
    connector = wire(FakeConnector(rows=rows))

    result = await GmailSearchActivity().run(
        {}, {"connection_id": 7, "provider": "gmail", "subject_contains": "invoice"}, {}
    )

    assert result["success"] is True
    assert result["metadata"]["activity"] == "gmail_search"
    assert result["error"] is None
    assert result["data"]["count"] == 2
    assert result["data"]["first"]["uid"] == "10"
    assert result["data"]["message_ids"] == ["<a>", "<b>"]
    assert connector.calls["search_messages"]["criteria"]["subject_contains"] == "invoice"


@pytest.mark.anyio
async def test_gmail_search_requires_connection_id(wire):
    wire(FakeConnector())
    result = await GmailSearchActivity().run({}, {"subject_contains": "x"}, {})
    assert result["success"] is False
    assert "email_connection" in result["error"]


@pytest.mark.anyio
async def test_gmail_search_rejects_non_gmail_connection(wire):
    wire(FakeConnector(), provider="outlook")
    result = await GmailSearchActivity().run({}, {"connection_id": 7}, {})
    assert result["success"] is False
    assert "not a Gmail connection" in result["error"]


@pytest.mark.anyio
async def test_gmail_search_reports_connector_failure(wire):
    wire(FakeConnector(raise_on="search_messages"))
    result = await GmailSearchActivity().run({}, {"connection_id": 7}, {})
    assert result["success"] is False
    assert "Gmail search failed" in result["error"]


# ── gmail_reply ─────────────────────────────────────────────────────────


@pytest.mark.anyio
async def test_gmail_reply_with_explicit_uid(wire):
    connector = wire(FakeConnector())
    result = await GmailReplyActivity().run(
        {},
        {"connection_id": 7, "folder": "INBOX", "uid": "42", "comment": "thanks"},
        {},
    )
    assert result["success"] is True
    assert connector.calls["reply_message"]["uid"] == "42"
    assert connector.calls["reply_message"]["comment"] == "thanks"


@pytest.mark.anyio
async def test_gmail_reply_searches_when_no_uid(wire):
    connector = wire(FakeConnector(rows=[{"folder": "INBOX", "uid": "5", "message_id": "<x>"}]))
    result = await GmailReplyActivity().run(
        {}, {"connection_id": 7, "subject_contains": "hello", "comment": "hi"}, {}
    )
    assert result["success"] is True
    assert connector.calls["reply_message"]["uid"] == "5"


@pytest.mark.anyio
async def test_gmail_reply_no_match_fails(wire):
    wire(FakeConnector(rows=[]))
    result = await GmailReplyActivity().run(
        {}, {"connection_id": 7, "subject_contains": "nope", "comment": "hi"}, {}
    )
    assert result["success"] is False
    assert "no message matched" in result["error"]


# ── gmail_forward ───────────────────────────────────────────────────────


@pytest.mark.anyio
async def test_gmail_forward_passes_recipients(wire):
    connector = wire(FakeConnector())
    result = await GmailForwardActivity().run(
        {},
        {"connection_id": 7, "uid": "3", "to": ["x@e.com", "y@e.com"], "comment": "fyi"},
        {},
    )
    assert result["success"] is True
    assert connector.calls["forward_message"]["to"] == ["x@e.com", "y@e.com"]


@pytest.mark.anyio
async def test_gmail_forward_requires_to(wire):
    wire(FakeConnector())
    result = await GmailForwardActivity().run({}, {"connection_id": 7, "uid": "3"}, {})
    assert result["success"] is False
    assert "Invalid gmail_forward input" in result["error"]


# ── gmail_move ──────────────────────────────────────────────────────────


@pytest.mark.anyio
async def test_gmail_move(wire):
    connector = wire(FakeConnector())
    result = await GmailMoveActivity().run(
        {}, {"connection_id": 7, "uid": "8", "dest_folder": "Processed"}, {}
    )
    assert result["success"] is True
    assert connector.calls["move_message"]["dest_folder"] == "Processed"
    assert result["data"]["moved"] is True


@pytest.mark.anyio
async def test_gmail_move_requires_dest_folder(wire):
    wire(FakeConnector())
    result = await GmailMoveActivity().run({}, {"connection_id": 7, "uid": "8"}, {})
    assert result["success"] is False


# ── gmail_delete ────────────────────────────────────────────────────────


@pytest.mark.anyio
async def test_gmail_delete_soft_default(wire):
    connector = wire(FakeConnector())
    result = await GmailDeleteActivity().run({}, {"connection_id": 7, "uid": "8"}, {})
    assert result["success"] is True
    assert connector.calls["delete_message"]["hard"] is False


@pytest.mark.anyio
async def test_gmail_delete_hard(wire):
    connector = wire(FakeConnector())
    result = await GmailDeleteActivity().run(
        {}, {"connection_id": 7, "uid": "8", "hard": True}, {}
    )
    assert result["success"] is True
    assert connector.calls["delete_message"]["hard"] is True
    assert result["data"]["hard"] is True
