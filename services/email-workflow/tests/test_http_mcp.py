"""Tests for the MCP integration of the HTTP API Request node (app/activities/http_integrations/mcp.py)."""

from __future__ import annotations

import json
import os
from unittest.mock import MagicMock, patch

from cryptography.fernet import Fernet

os.environ.setdefault("ENCRYPTION_KEY", Fernet.generate_key().decode())

import pytest  # noqa: E402

from app.activities.http_integrations import mcp  # noqa: E402
from app.activities.http_request import HttpApiRequestActivity  # noqa: E402
from tests.test_http_auth import _mock_json_response  # noqa: E402

# ---------------------------------------------------------------------------
# MCP auto mode (empty body against a /mcp endpoint)
# ---------------------------------------------------------------------------

_MCP_TOOLS = [
    {"name": "web_search", "title": "AI Tool: Web Search", "inputSchema": {"type": "object", "properties": {}}},
    {
        "name": "search",
        "title": "AI Tool: Search",
        "inputSchema": {
            "type": "object",
            "properties": {
                "model": {"type": "string"},
                "domain": {"type": "array"},
                "fields": {"type": "array"},
                "limit": {"type": "integer"},
            },
            "required": ["model", "domain", "fields"],
        },
    },
]
_PRODUCTS = [{"id": 1, "name": "Laptop Dell"}, {"id": 2, "name": "Wireless Mouse"}]


def _fake_mcp_server(captured: list[dict], *, sse_tool_call: bool = False):
    async def fake_request(self, method, url, **kwargs):
        msg = kwargs.get("json") or {}
        captured.append({"method": method, "url": url, "kwargs": kwargs, "rpc": msg})
        rpc_method = msg.get("method")
        if rpc_method == "initialize":
            body = {"jsonrpc": "2.0", "id": msg["id"], "result": {"protocolVersion": "2025-06-18"}}
            resp = _mock_json_response(url, 200, body)
            resp.headers = {"content-type": "application/json", "mcp-session-id": "sess-123"}
            return resp
        if rpc_method == "notifications/initialized":
            resp = _mock_json_response(url, 202, {})
            resp.content = b""
            return resp
        if rpc_method == "tools/list":
            return _mock_json_response(url, 200, {"jsonrpc": "2.0", "id": msg["id"], "result": {"tools": _MCP_TOOLS}})
        if rpc_method == "tools/call":
            body = {
                "jsonrpc": "2.0",
                "id": msg["id"],
                "result": {"content": [{"type": "text", "text": json.dumps(_PRODUCTS)}], "isError": False},
            }
            if sse_tool_call:
                resp = MagicMock()
                resp.status_code = 200
                resp.headers = {"content-type": "text/event-stream"}
                resp.text = f"event: message\ndata: {json.dumps(body)}\n\n"
                resp.content = resp.text.encode()
                return resp
            return _mock_json_response(url, 200, body)
        return _mock_json_response(url, 400, {"error": "unexpected"})

    return fake_request


@pytest.mark.asyncio
async def test_mcp_empty_body_fetches_records_for_model_in_url():
    activity = HttpApiRequestActivity()
    captured: list[dict] = []
    with patch("httpx.AsyncClient.request", new=_fake_mcp_server(captured)):
        res = await activity.run(
            input_data={
                "url": "https://ak-technology.odoo.com/mcp?model=product.template&fields=name,list_price&limit=5",
                "method": "POST",
                "auth_type": "BEARER",
                "token": "odoo-mcp-key",
                "body_type": "RAW",
                "body": None,
            },
            config={},
            context={},
        )

    assert res["success"] is True, res
    assert res["data"] == _PRODUCTS
    assert [c["rpc"].get("method") for c in captured] == [
        "initialize",
        "notifications/initialized",
        "tools/list",
        "tools/call",
    ]
    for c in captured:
        assert c["url"] == "https://ak-technology.odoo.com/mcp"  # control params are not forwarded
        assert c["kwargs"]["headers"]["Authorization"] == "Bearer odoo-mcp-key"
    call = captured[-1]
    assert call["kwargs"]["headers"]["Mcp-Session-Id"] == "sess-123"
    assert call["rpc"]["params"] == {
        "name": "search",
        "arguments": {"model": "product.template", "domain": [], "fields": ["name", "list_price"], "limit": 5},
    }


@pytest.mark.asyncio
async def test_mcp_empty_body_without_model_lists_tools_and_handles_sse():
    activity = HttpApiRequestActivity()
    captured: list[dict] = []
    with patch("httpx.AsyncClient.request", new=_fake_mcp_server(captured, sse_tool_call=True)):
        res = await activity.run(
            input_data={"url": "https://ak-technology.odoo.com/mcp", "method": "POST", "auth_type": "BEARER",
                        "token": "k", "body_type": "RAW"},
            config={},
            context={},
        )
        assert res["success"] is True
        assert [t["name"] for t in res["data"]["tools"]] == ["web_search", "search"]
        assert captured[-1]["rpc"]["method"] == "tools/list"

        res_sse = await activity.run(
            input_data={"url": "https://ak-technology.odoo.com/mcp", "method": "POST", "auth_type": "BEARER",
                        "token": "k", "body_type": "RAW", "query_params": {"model": "product.product"}},
            config={},
            context={},
        )
        assert res_sse["success"] is True
        assert res_sse["data"] == _PRODUCTS
        assert captured[-1]["rpc"]["params"]["arguments"]["model"] == "product.product"


@pytest.mark.asyncio
async def test_mcp_tool_error_is_reported_as_failure():
    activity = HttpApiRequestActivity()

    async def fake_request(self, method, url, **kwargs):
        msg = kwargs.get("json") or {}
        if msg.get("method") == "tools/list":
            return _mock_json_response(url, 200, {"jsonrpc": "2.0", "id": msg["id"], "result": {"tools": _MCP_TOOLS}})
        if msg.get("method") == "tools/call":
            return _mock_json_response(url, 200, {"jsonrpc": "2.0", "id": msg["id"], "result": {
                "content": [{"type": "text", "text": "Access denied"}], "isError": True}})
        return _mock_json_response(url, 200, {"jsonrpc": "2.0", "id": msg.get("id"), "result": {}})

    with patch("httpx.AsyncClient.request", new=fake_request):
        res = await activity.run(
            input_data={"url": "https://x.odoo.com/mcp?model=product.template", "method": "POST",
                        "auth_type": "BEARER", "token": "secret-token"},
            config={},
            context={},
        )
    assert res["success"] is False
    assert "Access denied" in res["error"]
    assert "secret-token" not in res["error"]


@pytest.mark.asyncio
async def test_mcp_url_with_explicit_body_is_sent_unchanged():
    activity = HttpApiRequestActivity()
    captured: list[dict] = []
    with patch("httpx.AsyncClient.request", new=_fake_mcp_server(captured)):
        res = await activity.run(
            input_data={"url": "https://x.odoo.com/mcp", "method": "POST", "body_type": "RAW",
                        "body": '{"jsonrpc": "2.0", "id": 9, "method": "tools/list", "params": {}}'},
            config={},
            context={},
        )
    # A user-supplied body bypasses auto mode: exactly one request, body forwarded as-is.
    assert res["url"] == "https://x.odoo.com/mcp"
    assert len(captured) == 1
    assert json.loads(captured[0]["kwargs"]["content"])["method"] == "tools/list"


def test_mcp_search_arguments_follow_declared_string_types():
    """Odoo's ai_tool_search declares domain (and possibly fields) as strings: send JSON text."""
    tool = {
        "name": "ai_tool_search",
        "inputSchema": {
            "type": "object",
            "properties": {
                "model": {"type": "string"},
                "domain": {"type": "string"},
                "fields": {"type": "string"},
                "limit": {"type": "integer"},
            },
        },
    }
    args = mcp.build_search_arguments(
        tool, {"model": "product.template", "fields": "name,list_price", "limit": "10"}
    )
    assert args == {
        "model": "product.template",
        "domain": "[]",
        "fields": '["name", "list_price"]',
        "limit": 10,
    }
    args = mcp.build_search_arguments(
        tool, {"model": "product.template", "domain": '[["type", "=", "consu"]]'}
    )
    assert json.loads(args["domain"]) == [["type", "=", "consu"]]
