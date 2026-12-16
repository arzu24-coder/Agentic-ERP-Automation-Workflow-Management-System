"""MCP (Model Context Protocol) integration for the HTTP API Request node.

Used when the Request URL is an MCP endpoint (path ends with ``/mcp``, e.g.
``https://ak-technology.odoo.com/mcp``), the method is POST and the Request Body is empty.

Instead of sending one empty request, it talks MCP for the user:

1. ``initialize``                 -> start a session (keeps the ``Mcp-Session-Id`` header)
2. ``notifications/initialized``  -> tell the server the client is ready
3. ``tools/list``                 -> discover the tools the server offers
4. ``tools/call``                 -> call the search tool and return its result as ``data``

What to fetch comes from the URL (or the Query Parameters field); these keys are read here
and are NOT forwarded to the server:

    ?model=product.template              Odoo model to search (required to fetch records)
    &fields=name,list_price              fields to return (comma list or JSON list)
    &domain=[["type","=","consu"]]       Odoo domain filter (JSON)
    &limit=50 &offset=0 &order=name      paging / sorting
    &tool=<tool name>                    use a specific tool instead of the auto-picked search tool

Without ``model`` or ``tool`` the list of available tools is returned (useful to test the connection).
If the user fills the Request Body, this module is skipped and the body is sent as-is.
"""

from __future__ import annotations

import contextlib
import json
import urllib.parse
from typing import Any

import httpx

from app.activities.http_integrations.base import IntegrationRequest, IntegrationResult

PROTOCOL_VERSION = "2025-06-18"
CLIENT_INFO = {"name": "docforensic-workflow", "version": "1.0"}

# URL / query-param keys this module consumes instead of forwarding to the MCP server.
CONTROL_PARAMS = ("model", "tool", "fields", "domain", "limit", "offset", "order")

# Tools whose name contains "search" but are not record searches (Odoo: web search, image search...).
_SEARCH_TOOL_EXCLUDE = ("image", "web", "adjust", "menu", "snippet")


# ---------------------------------------------------------------------------
# Entry points used by http_request.py
# ---------------------------------------------------------------------------


def matches(url: str, method: str, body: Any) -> bool:
    """Handle POSTs with an empty body to an MCP endpoint."""
    return body in (None, "", {}) and method == "POST" and is_mcp_url(url)


async def run(request: IntegrationRequest) -> IntegrationResult:
    """Run initialize -> tools/list -> tools/call and return the tool's result."""
    endpoint, options, forward_params = split_url_options(request.url, request.params)

    headers = {k: v for k, v in request.headers.items() if k.lower() not in ("content-type", "accept")}
    headers["Content-Type"] = "application/json"
    headers["Accept"] = "application/json, text/event-stream"

    def fail(message: str, response: Any = None) -> IntegrationResult:
        return IntegrationResult(
            success=False,
            url=endpoint,
            error=request.sanitize(message),
            status_code=getattr(response, "status_code", None),
            headers=dict(response.headers) if response is not None else {},
        )

    async with httpx.AsyncClient(
        timeout=request.timeout_seconds,
        follow_redirects=request.follow_redirects,
        verify=request.verify_ssl,
    ) as client:
        session = _McpSession(client, endpoint, headers, forward_params)
        try:
            # 1-2. Handshake
            init_msg, init_resp = await session.call("initialize", {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": CLIENT_INFO,
            })
            if init_resp.status_code >= 400:
                detail = f"HTTP {init_resp.status_code}: {init_resp.text[:500]}"
                return fail(f"MCP initialize failed with {detail}", init_resp)
            session.start(init_resp, init_msg)
            await session.notify("notifications/initialized")

            # 3. Discover tools
            list_msg, list_resp = await session.call("tools/list", {})
            if not list_msg or "error" in list_msg:
                detail = (list_msg or {}).get("error") or list_resp.text[:500]
                return fail(f"MCP tools/list failed: {detail}", list_resp)
            tools = (list_msg.get("result") or {}).get("tools") or []

            if not options.get("model") and not options.get("tool"):
                return IntegrationResult(
                    success=True,
                    url=endpoint,
                    data={
                        "tools": [
                            {"name": t.get("name"), "title": t.get("title"), "description": t.get("description")}
                            for t in tools
                        ],
                        "hint": "Add ?model=<odoo model> to the URL (e.g. ?model=product.template) to fetch records.",
                    },
                    status_code=list_resp.status_code,
                    headers=dict(list_resp.headers),
                )

            # 4. Call the search tool
            tool = pick_search_tool(tools, options.get("tool"))
            if tool is None:
                names = ", ".join(str(t.get("name")) for t in tools) or "none"
                return fail(f"No matching MCP search tool found. Available tools: {names}", list_resp)
            arguments = build_search_arguments(tool, options) if options.get("model") else {}
            call_msg, call_resp = await session.call("tools/call", {"name": tool.get("name"), "arguments": arguments})
        except httpx.HTTPError as exc:
            return fail(f"MCP request to '{endpoint}' failed: {exc}")

    if not call_msg:
        return fail(f"MCP tools/call returned no JSON-RPC response: {call_resp.text[:500]}", call_resp)
    if "error" in call_msg:
        return fail(f"MCP tools/call '{tool.get('name')}' failed: {call_msg['error']}", call_resp)

    result = call_msg.get("result") or {}
    data = extract_tool_result(result)
    if result.get("isError"):
        return fail(
            f"MCP tool '{tool.get('name')}' returned an error: {data} | sent arguments: "
            f"{json.dumps(arguments)} | tool inputSchema: {json.dumps(tool.get('inputSchema') or {})}",
            call_resp,
        )
    return IntegrationResult(
        success=True,
        url=endpoint,
        data=data,
        status_code=call_resp.status_code,
        headers=dict(call_resp.headers),
    )


# ---------------------------------------------------------------------------
# JSON-RPC session over HTTP
# ---------------------------------------------------------------------------


class _McpSession:
    """Sends numbered JSON-RPC requests to one MCP endpoint and keeps the session headers."""

    def __init__(self, client: httpx.AsyncClient, endpoint: str, headers: dict[str, str], params: dict[str, str]):
        self._client = client
        self._endpoint = endpoint
        self._headers = headers
        self._params = params or None
        self._next_id = 0

    def start(self, init_response: Any, init_message: dict[str, Any] | None) -> None:
        """Remember the session id and protocol version agreed during initialize."""
        session_id = init_response.headers.get("mcp-session-id")
        if session_id:
            self._headers["Mcp-Session-Id"] = session_id
        negotiated = ((init_message or {}).get("result") or {}).get("protocolVersion")
        self._headers["MCP-Protocol-Version"] = negotiated or PROTOCOL_VERSION

    async def call(self, method: str, params: dict[str, Any]) -> tuple[dict[str, Any] | None, Any]:
        """Send a request and return (JSON-RPC response message, raw HTTP response)."""
        self._next_id += 1
        response = await self._post({"jsonrpc": "2.0", "id": self._next_id, "method": method, "params": params})
        return parse_response(response, self._next_id), response

    async def notify(self, method: str) -> None:
        """Send a notification (no id, no response expected)."""
        await self._post({"jsonrpc": "2.0", "method": method})

    async def _post(self, message: dict[str, Any]) -> Any:
        return await self._client.request(
            method="POST", url=self._endpoint, headers=self._headers, params=self._params, json=message
        )


# ---------------------------------------------------------------------------
# Helpers (pure functions, easy to unit-test)
# ---------------------------------------------------------------------------


def is_mcp_url(url: str) -> bool:
    """True for MCP Streamable-HTTP endpoints such as https://example.odoo.com/mcp."""
    return urllib.parse.urlsplit(url).path.rstrip("/").endswith("/mcp")


def split_url_options(url: str, params: dict[str, Any]) -> tuple[str, dict[str, str], dict[str, str]]:
    """Split the URL into (endpoint without query, our control options, params to forward)."""
    parts = urllib.parse.urlsplit(url)
    merged = dict(urllib.parse.parse_qsl(parts.query, keep_blank_values=True))
    merged.update({str(k): str(v) for k, v in (params or {}).items()})
    options = {k.lower(): v for k, v in merged.items() if k.lower() in CONTROL_PARAMS}
    forward = {k: v for k, v in merged.items() if k.lower() not in CONTROL_PARAMS}
    endpoint = urllib.parse.urlunsplit(parts._replace(query=""))
    return endpoint, options, forward


def parse_response(response: Any, request_id: Any) -> dict[str, Any] | None:
    """Return the JSON-RPC message for request_id from a JSON or text/event-stream (SSE) response."""
    content_type = response.headers.get("content-type", "").lower()
    messages: list[Any] = []
    if "text/event-stream" in content_type:
        for line in response.text.splitlines():
            if line.startswith("data:"):
                with contextlib.suppress(ValueError):
                    messages.append(json.loads(line[5:].strip()))
    elif response.content:
        with contextlib.suppress(ValueError):
            parsed = response.json()
            messages = parsed if isinstance(parsed, list) else [parsed]
    candidates = [m for m in messages if isinstance(m, dict)]
    for msg in candidates:
        if msg.get("id") == request_id:
            return msg
    return candidates[-1] if candidates else None


def pick_search_tool(tools: list[dict[str, Any]], requested: str | None) -> dict[str, Any] | None:
    """Return the tool named by ?tool=, else the best record-search tool (e.g. Odoo's ai_tool_search)."""
    if requested:
        wanted = requested.strip().lower()
        for t in tools:
            if wanted in (str(t.get("name", "")).lower(), str(t.get("title", "")).lower()):
                return t
        return None
    ranked: list[tuple[int, dict[str, Any]]] = []
    for t in tools:
        label = f"{t.get('name', '')} {t.get('title', '')}".lower()
        if "search" not in label or any(x in label for x in _SEARCH_TOOL_EXCLUDE):
            continue
        name = str(t.get("name", "")).lower()
        ranked.append((0 if name in ("search", "search_read", "search_records") else 1, t))
    ranked.sort(key=lambda item: item[0])
    return ranked[0][1] if ranked else None


def build_search_arguments(tool: dict[str, Any], options: dict[str, str]) -> dict[str, Any]:
    """Map ?model=&fields=&domain=&limit= onto the argument names and types the tool's inputSchema declares."""
    schema = tool.get("inputSchema") or {}
    props: dict[str, Any] = schema.get("properties") or {}
    required = set(schema.get("required") or [])
    args: dict[str, Any] = {}

    def find(*names: str) -> str | None:
        return next((n for n in names if n in props), None)

    model_key = find("model", "model_name", "res_model", "modelName") or next(
        (k for k in props if "model" in k.lower()), None
    )
    if model_key:
        args[model_key] = options["model"]

    domain_key = find("domain", "filters")
    if domain_key:
        domain: Any = []
        if options.get("domain"):
            with contextlib.suppress(ValueError):
                domain = json.loads(options["domain"])
        args[domain_key] = domain

    fields_key = find("fields", "field_names")
    if fields_key and options.get("fields"):
        raw_fields = options["fields"].strip()
        if raw_fields.startswith("["):
            with contextlib.suppress(ValueError):
                args[fields_key] = json.loads(raw_fields)
        if fields_key not in args:
            args[fields_key] = [f.strip() for f in raw_fields.split(",") if f.strip()]
    elif fields_key and fields_key in required:
        args[fields_key] = []

    for opt in ("limit", "offset"):
        key = find(opt)
        if key and options.get(opt, "").strip().isdigit():
            args[key] = int(options[opt])
    order_key = find("order")
    if order_key and options.get("order"):
        args[order_key] = options["order"]

    # Match each value to the declared type, e.g. Odoo's search tool wants domain/fields as
    # JSON *strings* ("[]") rather than arrays.
    for key, value in list(args.items()):
        declared = (props.get(key) or {}).get("type")
        types = set(declared) if isinstance(declared, list) else {declared}
        if "string" in types and not isinstance(value, str) and not types & {"array", "object"}:
            args[key] = json.dumps(value)
        elif types & {"array", "object"} and isinstance(value, str) and "string" not in types:
            with contextlib.suppress(ValueError):
                args[key] = json.loads(value)
    return args


def extract_tool_result(result: dict[str, Any]) -> Any:
    """Return structuredContent, else the text content (parsed as JSON when possible)."""
    if result.get("structuredContent") is not None:
        return result["structuredContent"]
    values: list[Any] = []
    for item in result.get("content") or []:
        if isinstance(item, dict) and item.get("type") == "text":
            text = item.get("text", "")
            try:
                values.append(json.loads(text))
            except (ValueError, TypeError):
                values.append(text)
    return values[0] if len(values) == 1 else values
