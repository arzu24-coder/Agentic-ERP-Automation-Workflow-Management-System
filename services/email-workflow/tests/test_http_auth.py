"""Tests for HTTP Request node multi-provider authentication and secret protection."""

from __future__ import annotations

import json
import os
import time
from unittest.mock import AsyncMock, MagicMock, patch

from cryptography.fernet import Fernet

os.environ.setdefault("ENCRYPTION_KEY", Fernet.generate_key().decode())

import pytest  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine  # noqa: E402

from app.activities.http_request import (  # noqa: E402
    ENC_PREFIX,
    MASK_PLACEHOLDER,
    HttpApiRequestActivity,
    _OAUTH2_TOKEN_CACHE,
    encrypt_http_node_secrets,
    mask_http_node_secrets,
    mask_http_payload,
)
from app.models.execution import ActivityExecution, WorkflowExecution  # noqa: E402
from app.models.workflow import Workflow  # noqa: E402
from app.schemas.workflow import WorkflowCreate, WorkflowOut, WorkflowUpdate  # noqa: E402
from app.services import workflow as workflow_service  # noqa: E402
from app.temporal import activities as temporal_activities  # noqa: E402
from app.temporal.workflows import DynamicWorkflow  # noqa: E402


def _mock_json_response(url: str, status_code: int = 200, body: dict | None = None) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status_code
    resp.is_success = 200 <= status_code < 300
    resp.url = url
    resp.headers = {"content-type": "application/json"}
    resp.cookies = MagicMock()
    resp.cookies.jar = []
    payload = body if body is not None else {"ok": True}
    resp.json.return_value = payload
    resp.content = json.dumps(payload).encode("utf-8")
    return resp


# ---------------------------------------------------------------------------
# 1. All 7 Authentication Types (GET & POST)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_none_and_sap_basic_auth_backward_compatible():
    activity = HttpApiRequestActivity()
    captured: list[dict] = []

    async def fake_request(self, method, url, **kwargs):
        captured.append({"method": method, "url": url, "kwargs": kwargs})
        return _mock_json_response(url, 200, {"d": {"results": []}})

    with patch("httpx.AsyncClient.request", new=fake_request):
        # 1. None auth
        res_none = await activity.run(
            input_data={"url": "https://api.example.com/health", "method": "GET", "auth_type": "NONE"},
            config={},
            context={},
        )
        assert res_none["success"] is True
        assert "auth" not in captured[-1]["kwargs"]
        assert "Authorization" not in captured[-1]["kwargs"]["headers"]

        # 2a. Legacy SAP Basic Auth (flat username/password)
        res_sap_legacy = await activity.run(
            input_data={
                "url": "https://sap.example.com/sap/opu/odata/sap/API_BUSINESS_PARTNER/A_BusinessPartner",
                "method": "GET",
                "auth_type": "BASIC",
                "username": "sap_user",
                "password": "sap_password_123",
            },
            config={},
            context={},
        )
        assert res_sap_legacy["success"] is True
        assert captured[-1]["kwargs"]["auth"] == ("sap_user", "sap_password_123")

        # 2b. SAP Basic Auth using authentication_type + credentials dict
        res_sap_creds = await activity.run(
            input_data={
                "url": "https://sap.example.com/api/suppliers",
                "method": "POST",
                "authentication_type": "basic",
                "credentials": {"username": "sap_user2", "password": "sap_password_456"},
                "body_type": "JSON",
                "body": {"Supplier": "SUP-1"},
            },
            config={},
            context={},
        )
        assert res_sap_creds["success"] is True
        assert captured[-1]["kwargs"]["auth"] == ("sap_user2", "sap_password_456")
        assert captured[-1]["kwargs"]["json"] == {"Supplier": "SUP-1"}


@pytest.mark.asyncio
async def test_bearer_api_key_erpnext_and_custom_headers():
    activity = HttpApiRequestActivity()
    captured: list[dict] = []

    async def fake_request(self, method, url, **kwargs):
        captured.append({"method": method, "url": url, "kwargs": kwargs})
        return _mock_json_response(url, 200, {"data": [{"name": "SUP-001"}]})

    with patch("httpx.AsyncClient.request", new=fake_request):
        # 3. Bearer Token
        res_bearer = await activity.run(
            input_data={
                "url": "https://api.example.com/v1/orders",
                "method": "GET",
                "auth_type": "BEARER",
                "access_token": "tok_abc_123",
                "headers": {"Authorization": "Bearer unsafe_user_override"},
            },
            config={},
            context={},
        )
        assert res_bearer["success"] is True
        assert captured[-1]["kwargs"]["headers"]["Authorization"] == "Bearer tok_abc_123"

        # 4. API Key in Header (cannot be overwritten by user header)
        res_api_hdr = await activity.run(
            input_data={
                "url": "https://api.example.com/v1/items",
                "method": "GET",
                "auth_type": "API_KEY",
                "key_name": "X-API-Key",
                "key_value": "secret_header_key_1",
                "api_key_location": "header",
                "headers": {"x-api-key": "stale_value"},
            },
            config={},
            context={},
        )
        assert res_api_hdr["success"] is True
        assert captured[-1]["kwargs"]["headers"]["X-API-Key"] == "secret_header_key_1"
        assert "x-api-key" not in captured[-1]["kwargs"]["headers"]

        # 5. API Key in Query Parameters
        res_api_qry = await activity.run(
            input_data={
                "url": "https://api.example.com/v1/items",
                "method": "GET",
                "auth_type": "API_KEY",
                "key_name": "api_key",
                "key_value": "secret_query_key_2",
                "api_key_location": "query",
            },
            config={},
            context={},
        )
        assert res_api_qry["success"] is True
        assert captured[-1]["kwargs"]["params"] == {"api_key": "secret_query_key_2"}

        # 6. ERPNext Token
        res_erpnext = await activity.run(
            input_data={
                "url": "https://your-company.erpnext.com/api/resource/Supplier",
                "method": "GET",
                "authentication_type": "erpnext_token",
                "credentials": {"api_key": "erp_k_111", "api_secret": "erp_s_222"},
            },
            config={},
            context={},
        )
        assert res_erpnext["success"] is True
        assert captured[-1]["kwargs"]["headers"]["Authorization"] == "token erp_k_111:erp_s_222"

        # 7. Custom Headers (POST)
        res_custom = await activity.run(
            input_data={
                "url": "https://odoo.example.com/jsonrpc",
                "method": "POST",
                "auth_type": "CUSTOM_HEADERS",
                "custom_headers": [
                    {"key": "X-Odoo-Database", "value": "prod_db"},
                    {"key": "X-Custom-Token", "value": "custom_tok_777"},
                ],
                "body_type": "JSON",
                "body": {"jsonrpc": "2.0", "method": "call", "params": {}},
            },
            config={},
            context={},
        )
        assert res_custom["success"] is True
        assert captured[-1]["kwargs"]["headers"]["X-Odoo-Database"] == "prod_db"
        assert captured[-1]["kwargs"]["headers"]["X-Custom-Token"] == "custom_tok_777"


@pytest.mark.asyncio
async def test_oauth2_token_acquisition_caching_and_401_refresh():
    _OAUTH2_TOKEN_CACHE.clear()
    activity = HttpApiRequestActivity()
    token_calls = 0
    api_calls = 0

    async def fake_request(self, method, url, **kwargs):
        nonlocal token_calls, api_calls
        if "oauth/token" in url:
            token_calls += 1
            tok = f"oauth_tok_{token_calls}"
            return _mock_json_response(url, 200, {"access_token": tok, "expires_in": 3600})

        api_calls += 1
        auth_hdr = kwargs["headers"].get("Authorization", "")
        if api_calls == 2:
            # Simulate expiry on second call -> triggers forced refresh retry
            return _mock_json_response(url, 401, {"error": "token expired"})
        return _mock_json_response(url, 200, {"auth_used": auth_hdr})

    base_payload = {
        "url": "https://zohoapis.example.com/crm/v2/Leads",
        "method": "GET",
        "auth_type": "OAUTH2",
        "client_id": "cid_123",
        "client_secret": "csec_secret_999",
        "token_url": "https://accounts.example.com/oauth/token",
        "grant_type": "client_credentials",
        "scope": "ZohoCRM.modules.ALL",
    }

    with patch("httpx.AsyncClient.request", new=fake_request):
        # First call acquires token 1
        r1 = await activity.run(input_data=base_payload, config={}, context={})
        assert r1["success"] is True
        assert r1["data"]["auth_used"] == "Bearer oauth_tok_1"
        assert token_calls == 1

        # Second call hits 401 -> invalidates cache -> acquires token 2 -> retries and succeeds
        r2 = await activity.run(input_data=base_payload, config={}, context={})
        assert r2["success"] is True
        assert r2["data"]["auth_used"] == "Bearer oauth_tok_2"
        assert token_calls == 2


@pytest.mark.asyncio
async def test_secrets_redacted_from_errors_and_logs():
    activity = HttpApiRequestActivity()

    async def fake_error(self, method, url, **kwargs):
        return _mock_json_response(
            url,
            400,
            {"error": "Rejected secret erp_s_secret_value and Bearer tok_secret_xyz"},
        )

    with patch("httpx.AsyncClient.request", new=fake_error), patch("app.activities.http_request.logger") as mock_log:
        res = await activity.run(
            input_data={
                "url": "https://erp.example.com/api/resource/Item",
                "method": "GET",
                "authentication_type": "erpnext_token",
                "credentials": {"api_key": "erp_k_public", "api_secret": "erp_s_secret_value"},
            },
            config={},
            context={},
        )

    assert res["success"] is False
    assert "erp_s_secret_value" not in (res.get("error") or "")
    assert "erp_k_public" not in (res.get("error") or "")
    for call in mock_log.info.call_args_list + mock_log.warning.call_args_list:
        serialized = json.dumps(call.kwargs, default=str)
        assert "erp_s_secret_value" not in serialized
        assert "erp_k_public" not in serialized


# ---------------------------------------------------------------------------
# 2. Workflow Save / Reload Encryption & Masking + Temporal Payload
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_workflow_save_encrypts_reloads_masked_and_preserves_on_resave(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'wf_auth.db'}")
    async with engine.begin() as conn:
        await conn.run_sync(Workflow.__table__.create)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    wf_json = {
        "nodes": [
            {"id": "start_1", "type": "start", "data": {"label": "Start"}},
            {
                "id": "http_1",
                "type": "activity",
                "data": {
                    "type": "http_api_request",
                    "config": {
                        "method": "GET",
                        "url": "https://your-company.erpnext.com/api/resource/Supplier",
                        "authentication_type": "erpnext_token",
                        "credentials": {
                            "api_key": "live_erp_key_123",
                            "api_secret": "live_erp_secret_456",
                        },
                    },
                },
            },
            {
                "id": "http_tpl",
                "type": "activity",
                "data": {
                    "type": "http_api_request",
                    "config": {
                        "method": "GET",
                        "url": "https://api.example.com/data",
                        "auth_type": "BEARER",
                        "token": "{{prev.data.token}}",
                    },
                },
            },
            {"id": "end_1", "type": "end", "data": {"label": "End"}},
        ],
        "edges": [
            {"id": "e1", "source": "start_1", "target": "http_1"},
            {"id": "e2", "source": "http_1", "target": "http_tpl"},
            {"id": "e3", "source": "http_tpl", "target": "end_1"},
        ],
    }

    async with session_factory() as db:
        created = await workflow_service.create_workflow(
            db,
            WorkflowCreate(workflow_name="ERPNext Auth WF", workflow_json=wf_json),
        )

        # Stored workflow JSON in DB must encrypt secrets, never plaintext, while leaving {{templates}} intact
        stored_creds = created.workflow_json["nodes"][1]["data"]["config"]["credentials"]
        assert stored_creds["api_key"].startswith(ENC_PREFIX)
        assert stored_creds["api_secret"].startswith(ENC_PREFIX)
        assert "live_erp_secret_456" not in json.dumps(created.workflow_json)
        assert created.workflow_json["nodes"][2]["data"]["config"]["token"] == "{{prev.data.token}}"

        # API response schema masks secrets to "****"
        out_dto = WorkflowOut.model_validate(created)
        out_creds = out_dto.workflow_json["nodes"][1]["data"]["config"]["credentials"]
        assert out_creds["api_key"] == MASK_PLACEHOLDER
        assert out_creds["api_secret"] == MASK_PLACEHOLDER
        assert ENC_PREFIX not in json.dumps(out_dto.workflow_json)

        # Re-saving reloaded masked workflow JSON preserves the existing encrypted secrets
        reloaded_json = out_dto.model_dump()["workflow_json"]
        reloaded_json["nodes"][1]["data"]["config"]["url"] = "https://your-company.erpnext.com/api/resource/Item"
        updated = await workflow_service.update_workflow(
            db,
            created.id,
            WorkflowUpdate(workflow_json=reloaded_json),
        )
        updated_creds = updated.workflow_json["nodes"][1]["data"]["config"]["credentials"]
        assert updated_creds["api_key"] == stored_creds["api_key"]
        assert updated_creds["api_secret"] == stored_creds["api_secret"]

        # Executing the encrypted node decrypts in memory and sends the real ERPNext header
        wf_helper = DynamicWorkflow()
        node_input, node_cfg = wf_helper._extract_node_payload(
            updated.workflow_json["nodes"][1],
            updated.workflow_json["nodes"][1]["data"],
            "http_api_request",
        )
        captured: list[dict] = []

        async def fake_request(self, method, url, **kwargs):
            captured.append({"url": url, "headers": kwargs["headers"]})
            return _mock_json_response(url, 200, {"data": []})

        with patch("httpx.AsyncClient.request", new=fake_request):
            exec_res = await HttpApiRequestActivity().run(node_input, node_cfg, {})

        assert exec_res["success"] is True
        assert captured[-1]["headers"]["Authorization"] == "token live_erp_key_123:live_erp_secret_456"

    await engine.dispose()


@pytest.mark.asyncio
async def test_temporal_execute_activity_masks_secrets_in_db_and_sse(tmp_path, monkeypatch):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'temporal_auth.db'}")
    async with engine.begin() as conn:
        await conn.run_sync(WorkflowExecution.__table__.create)
        await conn.run_sync(ActivityExecution.__table__.create)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    monkeypatch.setattr(temporal_activities, "SessionLocal", session_factory)
    published_events: list[dict] = []

    async def fake_publish(execution_id, event):
        published_events.append(event)

    monkeypatch.setattr(temporal_activities, "publish_execution_event", fake_publish)

    encrypted_wf = encrypt_http_node_secrets(
        {
            "nodes": [
                {
                    "id": "http_1",
                    "type": "activity",
                    "data": {
                        "type": "http_api_request",
                        "config": {
                            "url": "https://erp.example.com/api/resource/Supplier",
                            "method": "GET",
                            "authentication_type": "erpnext_token",
                            "credentials": {
                                "api_key": "temporal_key_1",
                                "api_secret": "temporal_secret_2",
                            },
                        },
                    },
                }
            ],
            "edges": [],
        }
    )

    async with session_factory() as db:
        wf_exec = WorkflowExecution(
            execution_key="exec_test_1",
            workflow_id=1,
            status="RUNNING",
            input_data=encrypted_wf,
        )
        db.add(wf_exec)
        await db.commit()
        await db.refresh(wf_exec)
        exec_id = wf_exec.id

    node_cfg = encrypted_wf["nodes"][0]["data"]["config"]

    async def fake_request(self, method, url, **kwargs):
        return _mock_json_response(url, 200, {"data": [{"name": "SUP-1"}]})

    with patch("httpx.AsyncClient.request", new=fake_request):
        res = await temporal_activities.execute_activity(
            {
                "execution_id": exec_id,
                "node_id": "http_1",
                "activity_key": "http_api_request",
                "input_data": dict(node_cfg),
                "config": dict(node_cfg),
                "context": {},
            }
        )

    assert res["success"] is True

    # Confirm Temporal ActivityExecution row & SSE events have no plaintext or encrypted secrets
    async with session_factory() as db:
        row = (await db.execute(ActivityExecution.__table__.select())).mappings().one()
        row_input_json = json.dumps(row["input_data"])
        assert "temporal_secret_2" not in row_input_json
        assert "temporal_key_1" not in row_input_json
        assert ENC_PREFIX not in row_input_json

    for ev in published_events:
        ev_json = json.dumps(ev, default=str)
        assert "temporal_secret_2" not in ev_json
        assert "temporal_key_1" not in ev_json
        assert ENC_PREFIX not in ev_json

    assert mask_http_payload({"password": "p1"})["password"] == MASK_PLACEHOLDER
    assert mask_http_node_secrets(encrypted_wf)["nodes"][0]["data"]["config"]["credentials"]["api_secret"] == MASK_PLACEHOLDER

    # ActivityExecutionOut accepts non-dict output_data (HTML string / JSON list) without ValidationError
    from app.schemas.execution import ActivityExecutionOut

    html_out = ActivityExecutionOut.model_validate(
        {
            "node_id": "http_1",
            "activity_key": "http_api_request",
            "status": "FAILED",
            "input_data": {"url": "https://erp.example.com", "method": "GET"},
            "output_data": "<!DOCTYPE html><html><body>Login</body></html>",
            "error": "HTTP 401",
        }
    )
    assert isinstance(html_out.output_data, str)

    list_out = ActivityExecutionOut.model_validate(
        {
            "node_id": "http_2",
            "activity_key": "http_api_request",
            "status": "COMPLETED",
            "input_data": {"url": "https://erp.example.com", "method": "GET"},
            "output_data": [{"id": 1}, {"id": 2}],
        }
    )
    assert list_out.output_data == [{"id": 1}, {"id": 2}]

    await engine.dispose()


@pytest.mark.asyncio
async def test_rejects_masked_credentials_in_prepare_http_auth_and_skips_empty_get_raw_body():
    activity = HttpApiRequestActivity()

    # Literal "****" credentials must fail locally with a clear error rather than calling the external ERP with "****"
    auth_cfg, err = activity.prepare_http_auth(
        {
            "auth_type": "ERPNEXT_TOKEN",
            "api_key": MASK_PLACEHOLDER,
            "api_secret": MASK_PLACEHOLDER,
        }
    )
    assert auth_cfg is None
    assert err and "****" in err

    # GET with body_type="RAW" and body=None should NOT attach content or Content-Type
    captured_requests = []

    async def capture_get(self, method, url, **kwargs):
        captured_requests.append({"method": method, "url": url, "kwargs": kwargs})
        return _mock_json_response(url, 200, {"message": "test@example.com"})

    with patch("httpx.AsyncClient.request", new=capture_get):
        res = await activity.run(
            input_data={
                "url": "https://erpnext-fwy-ktc.m.frappe.cloud/api/method/frappe.auth.get_logged_user",
                "method": "GET",
                "auth_type": "ERPNEXT_TOKEN",
                "body_type": "RAW",
                "body": None,
                "api_key": "valid_erp_key",
                "api_secret": "valid_erp_secret",
            },
            config={},
            context={},
        )

    assert res["success"] is True
    assert len(captured_requests) == 1
    req_kwargs = captured_requests[0]["kwargs"]
    assert "content" not in req_kwargs
    assert "Content-Type" not in req_kwargs["headers"]
    assert req_kwargs["headers"]["Authorization"] == "token valid_erp_key:valid_erp_secret"


def test_published_api_prefill_and_override_preserve_encrypted_http_secrets():
    from types import SimpleNamespace
    from app.services.agentic_workflow import (
        _apply_runtime_input_overrides,
        _extract_prefilled_inputs,
        _strip_masked_runtime_inputs,
    )

    encrypted_wf = encrypt_http_node_secrets(
        {
            "nodes": [
                {"id": "start_1", "type": "start", "data": {"label": "Start"}},
                {
                    "id": "node_http",
                    "type": "activity",
                    "data": {
                        "type": "http_api_request",
                        "activityKey": "http_api_request",
                        "config": {
                            "url": "https://erp.example.com/api/method/frappe.auth.get_logged_user",
                            "method": "GET",
                            "auth_type": "ERPNEXT_TOKEN",
                            "body_type": "RAW",
                            "api_key": "real_erp_key",
                            "api_secret": "real_erp_secret",
                        },
                    },
                },
                {"id": "end_1", "type": "end", "data": {"label": "End"}},
            ],
            "edges": [],
        }
    )

    # Prefilled View API inputs must NOT leak enc:v1:... or secret field names into sample cURL
    prefilled = _extract_prefilled_inputs([SimpleNamespace(workflow_json=encrypted_wf)])
    input_data = prefilled["input_data"]
    assert input_data["url"] == "https://erp.example.com/api/method/frappe.auth.get_logged_user"
    assert "api_key" not in input_data
    assert "api_secret" not in input_data
    assert ENC_PREFIX not in json.dumps(prefilled)

    # Even if a client sends masked "****" in runtime_inputs, encrypted secrets stay intact
    cleaned = _strip_masked_runtime_inputs(
        {
            "url": "https://erp.example.com/api/method/frappe.auth.get_logged_user",
            "api_key": MASK_PLACEHOLDER,
            "api_secret": MASK_PLACEHOLDER,
        }
    )
    assert "api_key" not in cleaned
    assert "api_secret" not in cleaned

    overridden = _apply_runtime_input_overrides(
        encrypted_wf,
        {
            "api_key": MASK_PLACEHOLDER,
            "api_secret": MASK_PLACEHOLDER,
            "method": "GET",
        },
    )
    cfg = overridden["nodes"][1]["data"]["config"]
    assert cfg["api_key"].startswith(ENC_PREFIX)
    assert cfg["api_secret"].startswith(ENC_PREFIX)
