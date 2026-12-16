"""HTTP API Request activity.

Executes external HTTP requests (GET, POST, PUT, DELETE, PATCH, HEAD, OPTIONS) using httpx
and returns the status code, parsed response, and response headers.
Supports multiple body types: NONE, FORM_DATA (with file and multifile uploads),
FORM_URLENCODED, and RAW (plain text and JSON).
Preserves backward compatibility for legacy body types (JSON, form, multipart, text).
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import copy
import hashlib
import json
import mimetypes
import os
from pathlib import Path
import re
import tempfile
import time
from typing import Any
import urllib.parse
import uuid

from docforensic_common.security.crypto import decrypt, encrypt
import httpx

from app.activities.base import BaseActivity, build_result
from app.activities.http_integrations import IntegrationRequest, find_integration
from app.activities.pdf_activities.utils import resolve_file_path
from app.clients.s3_client import get_default_s3_client, s3_download
from app.config import Settings, logger
from app.services.uploaded_file_processor import (
    DOWNLOADS_DIR,
    decode_base64_content,
    is_s3_url,
    resolve_mime_type as shared_resolve_mime_type,
    sanitize_filename,
)


def build_http_result(
    success: bool,
    *,
    data: Any = None,
    error: str | None = None,
    status_code: int | None = None,
    headers: dict[str, str] | None = None,
    url: str | None = None,
    activity_key: str = "http_api_request",
) -> dict[str, Any]:
    """Standardized HTTP result format fulfilling BaseActivity contract and seed activity schema."""
    return {
        "success": success,
        "data": data,
        "status_code": status_code,
        "is_success": success,
        "url": url,
        "headers": headers if headers is not None else {},
        "metadata": {"activity": activity_key},
        "error": error,
    }


def normalize_body_type(
    raw_body_type: Any,
    has_files: bool = False,
    has_body: bool = False,
) -> str:
    """Normalize body_type input according to the Postman-style contract and backward compatibility rules.

    Contracts:
        none                  -> NONE
        form-data             -> FORM_DATA
        x-www-form-urlencoded -> FORM_URLENCODED
        raw                   -> RAW

    Legacy compatibility:
        none       -> NONE
        json       -> JSON
        JSON       -> JSON
        form       -> FORM_URLENCODED
        multipart  -> FORM_DATA
        text       -> RAW
    """
    if raw_body_type is None or str(raw_body_type).strip() == "":
        if has_files:
            return "FORM_DATA"
        elif has_body:
            return "RAW"
        return "NONE"

    val = str(raw_body_type).strip()
    norm = val.lower().replace("_", "-")

    if norm in {"none", "null"}:
        return "NONE"
    elif norm in {"form-data", "formdata", "multipart", "multipart/form-data"}:
        return "FORM_DATA"
    elif norm in {
        "x-www-form-urlencoded",
        "form-urlencoded",
        "form",
        "urlencoded",
        "application/x-www-form-urlencoded",
    }:
        return "FORM_URLENCODED"
    elif norm in {"raw", "text", "plain", "text/plain"}:
        return "RAW"
    elif norm in {"json", "application/json"}:
        return "JSON"

    raise ValueError(
        f"Unsupported body_type '{raw_body_type}'. Supported types: NONE, JSON, FORM_DATA, FORM_URLENCODED, RAW"
    )


RESERVED_HTTP_KEYS: set[str] = {
    "url",
    "method",
    "headers",
    "query_params",
    "params",
    "body_type",
    "timeout",
    "body",
    "payload",
    "files",
    "attachments",
    "documents",
    "file",
    "file_path",
    "attachment",
    "document",
    "file_field_name",
    "truncate_base64_response",
    "activity_key",
    "execution_id",
    "node_id",
    "connection_id",
    "browser_session_id",
    "email_connection_node_id",
    "email_receive_node_id",
    "s3_connection_node_id",
    "db_connection_node_id",
    "auth_type",
    "authentication_type",
    "auth",
    "credentials",
    "username",
    "password",
    "auth_username",
    "auth_password",
    "token",
    "bearer_token",
    "auth_token",
    "access_token",
    "refresh_token",
    "key_name",
    "key_value",
    "api_key_name",
    "api_key_value",
    "api_key_location",
    "send_in",
    "api_key",
    "api_secret",
    "client_id",
    "client_secret",
    "token_url",
    "grant_type",
    "scope",
    "token_prefix",
    "custom_headers",
}

ENC_PREFIX = "enc:v1:"
MASK_PLACEHOLDER = "****"

SECRET_S3_FIELD_NAMES: frozenset[str] = frozenset(
    {
        "access_key_id",
        "secret_access_key",
        "aws_access_key_id",
        "aws_secret_access_key",
        "access_key",
        "secret_key",
        "session_token",
        "aws_session_token",
    }
)

SECRET_HTTP_FIELD_NAMES: frozenset[str] = frozenset(
    {
        "password",
        "auth_password",
        "pass",
        "token",
        "bearer_token",
        "auth_token",
        "access_token",
        "refresh_token",
        "api_key",
        "api_secret",
        "key_value",
        "api_key_value",
        "client_secret",
        "secret",
        *SECRET_S3_FIELD_NAMES,
    }
)

# Output/execution masking covers everything above plus non-HTTP connection secrets.
SECRET_OUTPUT_FIELD_NAMES: frozenset[str] = frozenset(
    {
        *SECRET_HTTP_FIELD_NAMES,
        "app_password",
        "access_key_id_encrypted",
        "secret_access_key_encrypted",
        "password_encrypted",
    }
)

_SECRET_NODE_KEYS: frozenset[str] = frozenset({"http_api_request", "s3_connection"})

_OAUTH2_TOKEN_CACHE: dict[str, tuple[str, float]] = {}


def _is_template_expr(value: Any) -> bool:
    return isinstance(value, str) and "{{" in value and "}}" in value


def _is_masked_secret(value: Any) -> bool:
    return isinstance(value, str) and value.strip() == MASK_PLACEHOLDER


def _is_sensitive_header_name(name: str) -> bool:
    norm = str(name or "").strip().lower()
    if norm in {
        "authorization",
        "x-api-key",
        "apikey",
        "x-auth-token",
        "x-csrf-token",
        "cookie",
        "set-cookie",
    }:
        return True
    return any(tok in norm for tok in ("secret", "token", "password", "api_key", "apikey", "auth"))


def _decrypt_secret_value(value: Any) -> Any:
    if isinstance(value, str) and value.startswith(ENC_PREFIX):
        return decrypt(value[len(ENC_PREFIX) :])
    return value


def _encrypt_secret_value(value: Any, existing_value: Any = None) -> Any:
    if value in (None, "") or _is_template_expr(value):
        return value
    if isinstance(value, str) and value.startswith(ENC_PREFIX):
        return value
    if isinstance(value, str) and (value == MASK_PLACEHOLDER or "****" in value):
        if isinstance(existing_value, str) and existing_value.startswith(ENC_PREFIX):
            return existing_value
        return value
    return f"{ENC_PREFIX}{encrypt(str(value))}"


def _mask_secret_value(value: Any) -> Any:
    if value in (None, "") or _is_template_expr(value):
        return value
    return MASK_PLACEHOLDER


def _node_matches_types(node: Any, types: frozenset[str]) -> bool:
    if not isinstance(node, dict):
        return False
    data = node.get("data") if isinstance(node.get("data"), dict) else {}
    top_type = str(node.get("type") or "").strip().lower()
    if top_type and top_type != "activity":
        return top_type in types
    for candidate in (
        node.get("activity_key"),
        node.get("activityKey"),
        data.get("activity_key"),
        data.get("activityKey"),
        data.get("type"),
    ):
        if candidate is not None and str(candidate).strip().lower() in types:
            return True
    return False


def _is_http_request_node(node: Any) -> bool:
    return _node_matches_types(node, frozenset({"http_api_request"}))


def _is_secret_node(node: Any) -> bool:
    return _node_matches_types(node, _SECRET_NODE_KEYS)


def _transform_custom_headers_secrets(
    raw_headers: Any,
    *,
    encrypt_mode: bool,
    existing_headers: Any = None,
) -> Any:
    existing_map: dict[str, Any] = {}
    if isinstance(existing_headers, dict):
        existing_map = {str(k).lower(): v for k, v in existing_headers.items()}
    elif isinstance(existing_headers, list):
        for item in existing_headers:
            if isinstance(item, dict):
                k = item.get("key") or item.get("name") or item.get("header")
                if k:
                    existing_map[str(k).lower()] = item.get("value")

    if isinstance(raw_headers, dict):
        out: dict[str, Any] = {}
        for k, v in raw_headers.items():
            if _is_sensitive_header_name(str(k)):
                out[k] = (
                    _encrypt_secret_value(v, existing_map.get(str(k).lower()))
                    if encrypt_mode
                    else _mask_secret_value(v)
                )
            else:
                out[k] = v
        return out

    if isinstance(raw_headers, list):
        out_list: list[Any] = []
        for item in raw_headers:
            if isinstance(item, dict):
                copied = dict(item)
                k = copied.get("key") or copied.get("name") or copied.get("header")
                if k and _is_sensitive_header_name(str(k)):
                    copied["value"] = (
                        _encrypt_secret_value(copied.get("value"), existing_map.get(str(k).lower()))
                        if encrypt_mode
                        else _mask_secret_value(copied.get("value"))
                    )
                out_list.append(copied)
            else:
                out_list.append(item)
        return out_list

    return raw_headers


def _transform_http_mapping(
    mapping: dict[str, Any],
    *,
    encrypt_mode: bool,
    existing_mapping: dict[str, Any] | None = None,
) -> dict[str, Any]:
    existing_mapping = existing_mapping if isinstance(existing_mapping, dict) else {}
    out = dict(mapping)

    for key in list(out.keys()):
        key_lower = str(key).strip().lower()
        val = out[key]
        existing_val = existing_mapping.get(key)

        if key_lower in SECRET_HTTP_FIELD_NAMES:
            out[key] = (
                _encrypt_secret_value(val, existing_val)
                if encrypt_mode
                else _mask_secret_value(val)
            )
        elif key_lower in {"credentials", "auth"} and isinstance(val, dict):
            out[key] = _transform_http_mapping(
                val,
                encrypt_mode=encrypt_mode,
                existing_mapping=existing_val if isinstance(existing_val, dict) else None,
            )
        elif key_lower == "custom_headers":
            out[key] = _transform_custom_headers_secrets(
                val,
                encrypt_mode=encrypt_mode,
                existing_headers=existing_val,
            )
        elif key_lower == "headers" and isinstance(val, (dict, list)):
            out[key] = _transform_custom_headers_secrets(
                val,
                encrypt_mode=encrypt_mode,
                existing_headers=existing_val,
            )
        elif not encrypt_mode and isinstance(val, str) and val.startswith(ENC_PREFIX):
            out[key] = MASK_PLACEHOLDER

    return out


def _transform_http_node(
    node: dict[str, Any],
    *,
    encrypt_mode: bool,
    existing_node: dict[str, Any] | None = None,
) -> dict[str, Any]:
    out = copy.deepcopy(node)
    ex = existing_node if isinstance(existing_node, dict) else {}

    for container_key in ("config", "input"):
        if isinstance(out.get(container_key), dict):
            out[container_key] = _transform_http_mapping(
                out[container_key],
                encrypt_mode=encrypt_mode,
                existing_mapping=ex.get(container_key) if isinstance(ex.get(container_key), dict) else None,
            )

    if isinstance(out.get("data"), dict):
        ex_data = ex.get("data") if isinstance(ex.get("data"), dict) else {}
        out["data"] = _transform_http_mapping(
            out["data"],
            encrypt_mode=encrypt_mode,
            existing_mapping=ex_data,
        )
        for container_key in ("config", "input"):
            if isinstance(out["data"].get(container_key), dict):
                out["data"][container_key] = _transform_http_mapping(
                    out["data"][container_key],
                    encrypt_mode=encrypt_mode,
                    existing_mapping=ex_data.get(container_key) if isinstance(ex_data.get(container_key), dict) else None,
                )

        if isinstance(out["data"].get("fields"), list):
            ex_fields_by_id: dict[str, Any] = {}
            for ef in ex_data.get("fields") or []:
                if isinstance(ef, dict):
                    ek = ef.get("id") or ef.get("name") or ef.get("key") or ef.get("label")
                    if ek:
                        ex_fields_by_id[str(ek).strip().lower()] = ef.get("value")

            new_fields = []
            for field in out["data"]["fields"]:
                if isinstance(field, dict):
                    fc = dict(field)
                    fkey = str(fc.get("id") or fc.get("name") or fc.get("key") or fc.get("label") or "").strip().lower()
                    ftype = str(fc.get("type") or "").strip().lower()
                    if fkey in SECRET_HTTP_FIELD_NAMES or ftype == "password":
                        fc["value"] = (
                            _encrypt_secret_value(fc.get("value"), ex_fields_by_id.get(fkey))
                            if encrypt_mode
                            else _mask_secret_value(fc.get("value"))
                        )
                    elif fkey == "custom_headers":
                        fc["value"] = _transform_custom_headers_secrets(
                            fc.get("value"),
                            encrypt_mode=encrypt_mode,
                            existing_headers=ex_fields_by_id.get(fkey),
                        )
                    new_fields.append(fc)
                else:
                    new_fields.append(field)
            out["data"]["fields"] = new_fields

    return out


def encrypt_http_node_secrets(
    workflow_json: dict[str, Any],
    existing_workflow_json: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Encrypt secret fields inside http_api_request and s3_connection nodes before saving workflow JSON."""
    if not isinstance(workflow_json, dict):
        return workflow_json

    copied = copy.deepcopy(workflow_json)
    existing_by_id: dict[str, dict[str, Any]] = {}
    if isinstance(existing_workflow_json, dict):
        for n in existing_workflow_json.get("nodes") or []:
            if isinstance(n, dict) and n.get("id"):
                existing_by_id[str(n["id"])] = n

    nodes = copied.get("nodes")
    if isinstance(nodes, list):
        copied["nodes"] = [
            _transform_http_node(
                n,
                encrypt_mode=True,
                existing_node=existing_by_id.get(str(n.get("id"))) if isinstance(n, dict) else None,
            )
            if _is_secret_node(n)
            else n
            for n in nodes
        ]
    return copied


def mask_http_node_secrets(workflow_json: Any) -> Any:
    """Mask encrypted or plaintext secret fields inside http_api_request and s3_connection nodes for API responses."""
    if not isinstance(workflow_json, dict):
        return workflow_json

    copied = copy.deepcopy(workflow_json)
    nodes = copied.get("nodes")
    if isinstance(nodes, list):
        copied["nodes"] = [
            _transform_http_node(n, encrypt_mode=False) if _is_secret_node(n) else n
            for n in nodes
        ]
    return copied


def mask_http_payload(payload: dict[str, Any] | None) -> dict[str, Any]:
    """Mask secret fields in a runtime http_api_request input_data dict before DB/SSE logging."""
    if not isinstance(payload, dict):
        return {}
    return mask_encrypted_values(_transform_http_mapping(copy.deepcopy(payload), encrypt_mode=False))


def mask_encrypted_values(value: Any) -> Any:
    """Recursively replace any 'enc:v1:...' ciphertext (and secret keys) with '****' in outputs."""
    if isinstance(value, str):
        return MASK_PLACEHOLDER if value.startswith(ENC_PREFIX) else value
    if isinstance(value, list):
        return [mask_encrypted_values(item) for item in value]
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for k, v in value.items():
            if str(k).strip().lower() in SECRET_OUTPUT_FIELD_NAMES and v not in (None, "") and not _is_template_expr(v):
                out[k] = MASK_PLACEHOLDER
            else:
                out[k] = mask_encrypted_values(v)
        return out
    return value


class HttpApiRequestActivity(BaseActivity):
    """Execute generic HTTP/API requests to external services."""

    activity_key = "http_api_request"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        """Execute the HTTP request with the configured method, url, headers, auth, and body."""
        payload = {
            **config,
            **input_data,
        }
        return await self.execute_http_request(payload, context=context)

    async def execute_http_request(
        self,
        payload: dict[str, Any],
        *,
        context: dict[str, Any] | None = None,
        follow_redirects: bool = True,
        extra_secrets: list[str] | None = None,
    ) -> dict[str, Any]:
        """Execute HTTPX request with full auth, body, multipart, timeout, and secret redaction."""
        context = context or {}

        # ------------------------------------------------------------------
        # 1. URL extraction & validation
        # ------------------------------------------------------------------
        url = payload.get("url")
        if not url or not isinstance(url, str) or not url.strip():
            return build_http_result(
                False,
                error="'url' is required for http_api_request",
                activity_key=self.activity_key,
            )

        url = url.strip()
        if not (url.startswith("http://") or url.startswith("https://")):
            return build_http_result(
                False,
                error=f"Invalid URL '{url}'. URL must start with 'http://' or 'https://'",
                activity_key=self.activity_key,
            )

        safe_url = self._sanitize_url(url)

        # ------------------------------------------------------------------
        # 2. Method extraction & normalization
        # ------------------------------------------------------------------
        raw_method = payload.get("method") or "GET"
        method = str(raw_method).strip().upper()
        allowed_methods = {"GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS"}
        if method not in allowed_methods:
            return build_http_result(
                False,
                error=f"Unsupported HTTP method '{method}'. Allowed: {sorted(allowed_methods)}",
                url=safe_url,
                activity_key=self.activity_key,
            )

        # ------------------------------------------------------------------
        # 3. Headers extraction & normalization
        # ------------------------------------------------------------------
        headers = self._normalize_headers(payload.get("headers"))

        # Auto-inherit x-csrf-token and cookie from preceding workflow context nodes if not explicitly provided
        if method in ("POST", "PUT", "PATCH", "DELETE"):
            has_csrf = any(k.lower() == "x-csrf-token" for k in headers) and bool(headers.get("x-csrf-token"))
            if not has_csrf and context:
                for nid, nval in reversed(list(context.items())):
                    if isinstance(nval, dict):
                        n_hdrs = nval.get("headers") or {}
                        if isinstance(n_hdrs, dict) and "x-csrf-token" in n_hdrs:
                            token_val = n_hdrs["x-csrf-token"]
                            if token_val and str(token_val).strip().lower() != "fetch":
                                headers["x-csrf-token"] = str(token_val)
                                if "cookie" in n_hdrs and not any(k.lower() == "cookie" for k in headers):
                                    headers["Cookie"] = str(n_hdrs["cookie"])
                                break

        # ------------------------------------------------------------------
        # 4. Query params extraction
        # ------------------------------------------------------------------
        params = self._normalize_params(payload.get("params") or payload.get("query_params"))

        # ------------------------------------------------------------------
        # 4b. Authentication preparation & validation
        # ------------------------------------------------------------------
        auth_cfg, auth_err = self.prepare_http_auth(
            payload,
            method=method,
            body_type=payload.get("body_type"),
        )
        if auth_err:
            return build_http_result(
                False,
                error=auth_err,
                url=safe_url,
                activity_key=self.activity_key,
            )

        assert auth_cfg is not None
        auth_mode: str = auth_cfg["mode"]
        basic_credentials: tuple[str, str] | None = auth_cfg["basic_credentials"]
        auth_headers: dict[str, str] = dict(auth_cfg["headers"])
        auth_query_params: dict[str, str] = dict(auth_cfg["query_params"])
        oauth2_cfg: dict[str, Any] | None = auth_cfg["oauth2_config"]
        auth_secrets: list[str] = list(auth_cfg["secrets"])
        if extra_secrets:
            auth_secrets.extend(extra_secrets)

        timeout_val = payload.get("timeout") or 30.0
        try:
            timeout_seconds = float(timeout_val)
        except (TypeError, ValueError):
            timeout_seconds = 30.0

        verify_ssl = payload.get("verify_ssl", payload.get("ssl_verify", False))
        if isinstance(verify_ssl, str):
            verify_ssl = verify_ssl.strip().lower() in ("true", "1", "yes")

        if oauth2_cfg is not None:
            oauth_token, oauth_err = await self._acquire_oauth2_token(
                oauth2_cfg,
                timeout_seconds=timeout_seconds,
                verify_ssl=bool(verify_ssl),
            )
            if oauth_err:
                return build_http_result(
                    False,
                    error=self._sanitize_error_message(
                        oauth_err,
                        basic_credentials,
                        None,
                        extra_secrets=auth_secrets,
                    ),
                    url=safe_url,
                    activity_key=self.activity_key,
                )
            if oauth_token:
                prefix = oauth2_cfg.get("token_prefix") or "Bearer"
                auth_headers["Authorization"] = f"{prefix} {oauth_token}".strip()
                auth_secrets.append(oauth_token)

        # Merge authoritative auth headers (cannot be overwritten by user headers)
        if auth_headers:
            headers = self._merge_auth_headers(headers, auth_headers)

        # Merge query params from API_KEY query placement
        if auth_query_params:
            params.update(auth_query_params)

        sensitive_query_keys = set(auth_query_params.keys())
        sensitive_header_keys = set(auth_headers.keys())
        safe_url = self._sanitize_url(url, extra_sensitive_keys=sensitive_query_keys)
        bearer_token = (
            auth_headers.get("Authorization", "").split(" ", 1)[1]
            if "Authorization" in auth_headers and " " in auth_headers["Authorization"]
            else None
        )

        # ------------------------------------------------------------------
        # 5. Body & Files extraction & normalization
        # ------------------------------------------------------------------
        raw_body = payload.get("body")
        if raw_body is None:
            raw_body = payload.get("payload")

        # Special protocols (e.g. MCP) live in app/activities/http_integrations/.
        # If one matches this request, it does the work and we return its result.
        integration = find_integration(url, method, raw_body)
        if integration is not None:
            outcome = await integration.run(
                IntegrationRequest(
                    url=url,
                    headers=headers,
                    params=params,
                    timeout_seconds=timeout_seconds,
                    verify_ssl=bool(verify_ssl),
                    follow_redirects=follow_redirects,
                    sanitize=lambda msg: self._sanitize_error_message(
                        msg, basic_credentials, bearer_token, extra_secrets=auth_secrets
                    ),
                )
            )
            return build_http_result(
                outcome.success,
                data=outcome.data,
                error=outcome.error,
                status_code=outcome.status_code,
                headers=outcome.headers,
                url=self._sanitize_url(outcome.url),
                activity_key=self.activity_key,
            )

        raw_files = payload.get("files") or payload.get("attachments") or payload.get("documents")
        single_file = (
            payload.get("file")
            or payload.get("file_path")
            or payload.get("attachment")
            or payload.get("document")
        )
        # Check if upstream context provides an email message (with attachments or parsed fields)
        upstream_email_msg: dict[str, Any] | None = None
        if context:
            for nid, nval in reversed(list(context.items())):
                if isinstance(nval, dict):
                    nd = nval.get("data")
                    if isinstance(nd, dict) and isinstance(nd.get("messages"), list) and nd["messages"]:
                        if isinstance(nd["messages"][0], dict):
                            upstream_email_msg = nd["messages"][0]
                            break

        file_field_name = str(payload.get("file_field_name") or "file").strip() or "file"

        # Check if upstream context provides document/excel extraction data
        upstream_extraction_data = self._find_upstream_extraction_data(context)

        # Detect Excel Extraction API
        is_excel_extract = any(
            token in safe_url.lower()
            for token in ("excel-extract", "excel_extract", "documents/excel-extract")
        )
        if is_excel_extract:
            # Multipart field name for Excel Extraction must remain 'file'
            file_field_name = "file"

        # Check if upstream context provides an s3_download result or email message
        if not single_file and not raw_files:
            # 1. Upstream s3_download or file activity
            upstream_file = self._find_upstream_downloaded_file(context)
            if upstream_file:
                single_file = upstream_file
            # 2. Upstream email receive message attachments
            elif upstream_email_msg:
                att_list = upstream_email_msg.get("attachments") or []
                if is_excel_extract:
                    excel_att = self._find_excel_attachment(att_list)
                    if excel_att:
                        single_file = excel_att
                elif att_list and isinstance(att_list[0], dict):
                    att_path = att_list[0].get("storage_path") or att_list[0].get("file_path") or att_list[0].get("dest_path")
                    single_file = att_path or att_list[0]
        elif is_excel_extract and isinstance(single_file, str) and not single_file.strip():
            # Unresolved empty template string
            upstream_file = self._find_upstream_downloaded_file(context)
            if upstream_file:
                single_file = upstream_file
            elif upstream_email_msg:
                att_list = upstream_email_msg.get("attachments") or []
                excel_att = self._find_excel_attachment(att_list)
                if excel_att:
                    single_file = excel_att

        has_files_input = (
            bool(raw_files)
            or bool(single_file)
            or is_excel_extract
            or any(
                self._is_file_like(k, v)
                for k, v in payload.items()
                if str(k).lower() not in RESERVED_HTTP_KEYS
            )
            or (raw_body is not None and self._has_file_in_body(raw_body))
        )
        has_body_input = raw_body not in (None, "", {}, [])

        raw_body_type = payload.get("body_type")
        if (not raw_body_type or raw_body_type in ("NONE", "")) and has_files_input:
            raw_body_type = "FORM_DATA"
        elif is_excel_extract and has_files_input:
            raw_body_type = "FORM_DATA"

        try:
            body_type = normalize_body_type(
                raw_body_type,
                has_files=has_files_input,
                has_body=has_body_input,
            )
        except ValueError as exc:
            return build_http_result(
                False,
                error=str(exc),
                url=safe_url,
                activity_key=self.activity_key,
            )

        # ------------------------------------------------------------------
        # 6. Logging (never log raw secrets or auth headers)
        # ------------------------------------------------------------------
        safe_headers = self._sanitize_headers(headers, extra_sensitive_keys=sensitive_header_keys)

        logger.info(
            "[HTTP_API_REQUEST] sending request",
            method=method,
            url=safe_url,
            body_type=body_type,
            headers=safe_headers,
            auth_type=auth_mode,
        )

        # ------------------------------------------------------------------
        # 7. Execute HTTP request with ExitStack for file management
        # ------------------------------------------------------------------
        with contextlib.ExitStack() as stack:
            json_payload: Any = None
            form_data: dict[str, str] | None = None
            files_payload: list[tuple[str, Any]] | None = None
            content_payload: bytes | None = None

            # --------------------------------------------------------------
            # Process body based on body_type
            # --------------------------------------------------------------
            if body_type == "JSON" or (body_type in ("NONE", "") and not has_files_input and method in ("POST", "PUT", "PATCH")):
                if raw_body not in (None, ""):
                    if isinstance(raw_body, (dict, list)):
                        json_payload = raw_body
                    elif isinstance(raw_body, str):
                        try:
                            json_payload = json.loads(raw_body)
                        except Exception:
                            # If body_type was explicitly JSON, return error, else treat as raw
                            if body_type == "JSON":
                                return build_http_result(
                                    False,
                                    error=f"Invalid JSON body in request",
                                    url=safe_url,
                                    activity_key=self.activity_key,
                                )
                            json_payload = None
                    else:
                        json_payload = raw_body

                # Generic automatic payload inheritance from upstream extraction data
                is_order_api = any(
                    token in safe_url.lower()
                    for token in ("soheader", "salesorder", "sales_order", "zso_create", "/order", "soitem")
                )

                if (json_payload is None or (isinstance(json_payload, dict) and not json_payload)) and upstream_extraction_data:
                    po_num = (
                        upstream_extraction_data.get("PurchaseOrder")
                        or upstream_extraction_data.get("Purchase Order")
                        or upstream_extraction_data.get("po_number")
                        or "By Mail"
                    )
                    plant_val = (
                        upstream_extraction_data.get("Plant")
                        or upstream_extraction_data.get("Plant Code")
                        or upstream_extraction_data.get("plant_code")
                        or (upstream_email_msg or {}).get("plant_code")
                        or (upstream_email_msg or {}).get("Plant Code")
                        or (upstream_email_msg or {}).get("plant")
                        or ""
                    )
                    cust_val = (
                        upstream_extraction_data.get("SoldToParty")
                        or upstream_extraction_data.get("Sold To Party")
                        or upstream_extraction_data.get("Ship To Party")
                        or (upstream_extraction_data.get("customer_mapping") or {}).get("customer_id")
                        or upstream_extraction_data.get("customer_code")
                        or upstream_extraction_data.get("customer_id")
                        or (upstream_email_msg or {}).get("customer_code")
                        or (upstream_email_msg or {}).get("customer_id")
                        or (upstream_email_msg or {}).get("Sold To Party")
                        or ""
                    )
                    ship_val = (
                        upstream_extraction_data.get("ShipToParty")
                        or upstream_extraction_data.get("Ship To Party")
                        or (upstream_email_msg or {}).get("ship_to_party")
                        or cust_val
                    )

                    if is_order_api:
                        to_items = self._build_sanitized_to_items(
                            upstream_extraction_data=upstream_extraction_data,
                            default_po=str(po_num),
                            default_plant=str(plant_val),
                        )
                        json_payload = {
                            "SalesOrderType": (
                                upstream_extraction_data.get("SalesOrderType")
                                or upstream_extraction_data.get("sales_order_type")
                                or upstream_extraction_data.get("order_type")
                                or "ZDOM"
                            ),
                            "SalesOrganization": (
                                upstream_extraction_data.get("SalesOrganization")
                                or upstream_extraction_data.get("sales_org")
                                or upstream_extraction_data.get("sales_organization")
                                or "1000"
                            ),
                            "DistributionChannel": (
                                upstream_extraction_data.get("DistributionChannel")
                                or upstream_extraction_data.get("distribution_channel")
                                or "10"
                            ),
                            "OrganizationDivision": (
                                upstream_extraction_data.get("OrganizationDivision")
                                or upstream_extraction_data.get("division")
                                or upstream_extraction_data.get("organization_division")
                                or "01"
                            ),
                            "SoldToParty": str(cust_val),
                            "ShipToParty": str(ship_val),
                            "PurchaseOrder": str(po_num),
                            "SalesOrderNumber": "",
                            "ToItems": to_items,
                        }
                    else:
                        json_payload = dict(upstream_extraction_data)

                elif isinstance(json_payload, dict):
                    # Sanitize ToItems if present to prevent SAP rejecting unexpected properties
                    po_num = (
                        json_payload.get("PurchaseOrder")
                        or (upstream_extraction_data or {}).get("Purchase Order")
                        or "By Mail"
                    )
                    plant_val = (
                        (upstream_extraction_data or {}).get("Plant Code")
                        or (upstream_extraction_data or {}).get("plant_code")
                        or ""
                    )
                    if "ToItems" in json_payload:
                        json_payload["ToItems"] = self._sanitize_to_items(
                            json_payload["ToItems"],
                            default_po=str(po_num),
                            default_plant=str(plant_val),
                        )
                    # Backfill SoldToParty / ShipToParty if empty
                    if upstream_extraction_data or upstream_email_msg:
                        cust_val = (
                            (upstream_extraction_data or {}).get("Sold To Party")
                            or ((upstream_extraction_data or {}).get("customer_mapping") or {}).get("customer_id")
                            or (upstream_extraction_data or {}).get("customer_code")
                            or (upstream_extraction_data or {}).get("customer_id")
                            or (upstream_email_msg or {}).get("customer_code")
                            or (upstream_email_msg or {}).get("customer_id")
                            or (upstream_email_msg or {}).get("Sold To Party")
                            or ""
                        )
                        if not json_payload.get("SoldToParty") and cust_val:
                            json_payload["SoldToParty"] = str(cust_val)
                        if not json_payload.get("ShipToParty") and cust_val:
                            json_payload["ShipToParty"] = str(cust_val)

                if json_payload is not None:
                    body_type = "JSON"
                    if not any(k.lower() == "content-type" for k in headers):
                        headers["Content-Type"] = "application/json"
                    if not any(k.lower() == "accept" for k in headers):
                        headers["Accept"] = "application/json"

            elif body_type == "FORM_DATA":
                # Extract text fields and file specifications
                form_dict, file_specs, extract_err = self._extract_form_data_and_files(
                    raw_body=raw_body,
                    raw_files=raw_files,
                    single_file=single_file,
                    file_field_name=file_field_name,
                    payload=payload,
                )
                if extract_err:
                    return build_http_result(
                        False,
                        error=extract_err,
                        url=safe_url,
                        activity_key=self.activity_key,
                    )

                # Generic fallback: inherit parsed scalar key-values from upstream email if not explicitly provided
                if upstream_email_msg:
                    reserved_msg_keys = {
                        "message_id", "uid", "folder", "to", "cc", "bcc", "subject",
                        "date", "body_text", "attachments", "from"
                    }
                    for k, v in upstream_email_msg.items():
                        k_str = str(k).strip()
                        if k_str.lower() not in reserved_msg_keys and k_str not in form_dict:
                            if isinstance(v, (str, int, float, bool)) and v not in (None, ""):
                                form_dict[k_str] = str(v)

                form_data = form_dict

                if file_specs:
                    files_payload, file_err = await self._prepare_files(file_specs, stack)
                    if file_err:
                        return build_http_result(
                            False,
                            error=file_err,
                            url=safe_url,
                            activity_key=self.activity_key,
                        )

                # Do NOT manually set multipart/form-data header.
                # Remove any existing content-type so httpx generates the boundary automatically.
                for k in list(headers.keys()):
                    if k.lower() == "content-type":
                        del headers[k]

            elif body_type == "FORM_URLENCODED":
                form_dict, has_file_input = self._normalize_form_urlencoded(raw_body)
                if has_file_input:
                    return build_http_result(
                        False,
                        error="File inputs are not supported for body_type 'FORM_URLENCODED'. Use 'FORM_DATA' instead.",
                        url=safe_url,
                        activity_key=self.activity_key,
                    )
                form_data = form_dict
                if not any(k.lower() == "content-type" for k in headers):
                    headers["Content-Type"] = "application/x-www-form-urlencoded"

            elif body_type == "RAW":
                if raw_body in (None, "") and method in ("GET", "HEAD"):
                    content_payload = None
                else:
                    if isinstance(raw_body, (dict, list)):
                        raw_str = json.dumps(raw_body)
                        is_json = True
                    elif isinstance(raw_body, bytes):
                        raw_str = raw_body.decode("utf-8", errors="replace")
                        is_json = False
                    else:
                        raw_str = str(raw_body if raw_body is not None else "")
                        is_json = False
                        trimmed = raw_str.strip()
                        if trimmed.startswith(("{", "[")):
                            try:
                                json.loads(trimmed)
                                is_json = True
                            except Exception:
                                is_json = False

                    has_ct = any(k.lower() == "content-type" for k in headers)
                    if not has_ct:
                        headers["Content-Type"] = "application/json" if is_json else "text/plain"
                    else:
                        for k, v in headers.items():
                            if k.lower() == "content-type" and "application/json" in str(v).lower():
                                if raw_str.strip():
                                    try:
                                        json.loads(raw_str)
                                    except Exception as exc:
                                        return build_http_result(
                                            False,
                                            error=f"Invalid JSON body: {exc}",
                                            url=safe_url,
                                            activity_key=self.activity_key,
                                        )

                    content_payload = raw_str.encode("utf-8")

            # Construct request kwargs
            request_kwargs: dict[str, Any] = {
                "method": method,
                "url": url,
                "headers": headers,
                "params": params if params else None,
            }

            if basic_credentials:
                request_kwargs["auth"] = basic_credentials

            if body_type == "JSON" and json_payload is not None:
                request_kwargs["json"] = json_payload
            elif body_type == "FORM_DATA":
                if files_payload:
                    if form_data:
                        request_kwargs["data"] = form_data
                    request_kwargs["files"] = files_payload
                elif form_data:
                    # Text-only FORM_DATA: pass fields via files to force genuine multipart/form-data boundary
                    request_kwargs["files"] = [
                        (k, (None, str(v).encode("utf-8") if isinstance(v, str) else str(v)))
                        for k, v in form_data.items()
                    ]
            elif body_type == "FORM_URLENCODED" and form_data is not None:
                request_kwargs["data"] = form_data
            elif body_type == "RAW" and content_payload is not None:
                request_kwargs["content"] = content_payload

            try:
                async with httpx.AsyncClient(
                    timeout=timeout_seconds,
                    follow_redirects=follow_redirects,
                    verify=bool(verify_ssl),
                ) as client:
                    response = await client.request(**request_kwargs)
                    if (
                        response.status_code == 401
                        and oauth2_cfg is not None
                        and oauth2_cfg.get("token_url")
                    ):
                        refreshed_token, refresh_err = await self._acquire_oauth2_token(
                            oauth2_cfg,
                            timeout_seconds=timeout_seconds,
                            verify_ssl=bool(verify_ssl),
                            force_refresh=True,
                        )
                        if not refresh_err and refreshed_token:
                            prefix = oauth2_cfg.get("token_prefix") or "Bearer"
                            headers = self._merge_auth_headers(
                                headers, {"Authorization": f"{prefix} {refreshed_token}".strip()}
                            )
                            request_kwargs["headers"] = headers
                            auth_secrets.append(refreshed_token)
                            response = await client.request(**request_kwargs)
            except httpx.TimeoutException as exc:
                err_text = self._sanitize_error_message(
                    str(exc), basic_credentials, bearer_token, extra_secrets=auth_secrets
                )
                return build_http_result(
                    False,
                    error=f"HTTP request to '{safe_url}' timed out after {timeout_seconds}s: {err_text}",
                    url=safe_url,
                    activity_key=self.activity_key,
                )
            except httpx.RequestError as exc:
                err_text = self._sanitize_error_message(
                    str(exc), basic_credentials, bearer_token, extra_secrets=auth_secrets
                )
                return build_http_result(
                    False,
                    error=f"HTTP request to '{safe_url}' failed: {err_text}",
                    url=safe_url,
                    activity_key=self.activity_key,
                )
            except Exception as exc:
                err_text = self._sanitize_error_message(
                    str(exc), basic_credentials, bearer_token, extra_secrets=auth_secrets
                )
                return build_http_result(
                    False,
                    error=f"Unexpected error during HTTP request to '{safe_url}': {err_text}",
                    url=safe_url,
                    activity_key=self.activity_key,
                )

        # ------------------------------------------------------------------
        # 8. Parse response & normalize output structure
        # ------------------------------------------------------------------
        content_type = response.headers.get("content-type", "").lower()

        if response.status_code == 204 or not response.content:
            response_data = None
        elif "application/json" in content_type:
            try:
                response_data = response.json()
            except (ValueError, Exception):
                response_data = response.text
        elif any(t in content_type for t in ("image/", "application/pdf", "application/octet-stream", "audio/", "video/")):
            # Save binary content to DOWNLOADS_DIR for workflow downstream consumption
            try:
                filename = ""
                cd = response.headers.get("content-disposition", "")
                if "filename=" in cd:
                    filename = cd.split("filename=")[-1].strip('"\'; ')
                if not filename:
                    ext = mimetypes.guess_extension(content_type.split(";")[0].strip()) or ".bin"
                    filename = f"download_{uuid.uuid4().hex[:8]}{ext}"
                out_path = DOWNLOADS_DIR / filename
                out_path.write_bytes(response.content)
                response_data = {
                    "file_path": str(out_path.resolve()),
                    "filename": filename,
                    "content_type": content_type,
                    "size_bytes": len(response.content),
                }
            except Exception:
                response_data = response.text
        else:
            response_data = response.text

        # Graceful fallback: if response_data is a JSON string, attempt parsing
        if isinstance(response_data, str) and response_data.strip().startswith(("{", "[")):
            try:
                response_data = json.loads(response_data)
            except Exception:
                pass

        # Sanitize large base64 strings in response unless explicitly disabled
        should_truncate_b64 = payload.get("truncate_base64_response", True)
        if should_truncate_b64:
            response_data = self._sanitize_response_data(response_data)

        # Collect response headers and aggregate session cookies for downstream requests
        resp_headers = dict(response.headers)
        if hasattr(response, "cookies") and response.cookies:
            cookie_parts = [f"{c.name}={c.value}" for c in response.cookies.jar]
            if cookie_parts:
                full_cookie_str = "; ".join(cookie_parts)
                resp_headers["cookie"] = full_cookie_str
                resp_headers["cookies"] = full_cookie_str
                resp_headers["set-cookie"] = full_cookie_str
        elif "set-cookie" in response.headers:
            all_set_cookies = response.headers.get_list("set-cookie")
            cookie_parts = [sc.split(";")[0].strip() for sc in all_set_cookies if sc]
            if cookie_parts:
                full_cookie_str = "; ".join(cookie_parts)
                resp_headers["cookie"] = full_cookie_str
                resp_headers["cookies"] = full_cookie_str
                resp_headers["set-cookie"] = full_cookie_str

        if response.is_success:
            logger.info(
                "[HTTP_API_REQUEST] request succeeded",
                status_code=response.status_code,
                url=safe_url,
            )
            return build_http_result(
                True,
                data=response_data,
                status_code=response.status_code,
                headers=resp_headers,
                url=self._sanitize_url(str(response.url), extra_sensitive_keys=sensitive_query_keys),
                activity_key=self.activity_key,
            )
        else:
            snippet = str(response_data)[:300]
            error_msg = f"HTTP {response.status_code} error from '{safe_url}': {snippet}"
            logger.warning(
                "[HTTP_API_REQUEST] request returned error status",
                status_code=response.status_code,
                url=safe_url,
            )
            return build_http_result(
                False,
                data=response_data,
                status_code=response.status_code,
                headers=resp_headers,
                url=self._sanitize_url(str(response.url), extra_sensitive_keys=sensitive_query_keys),
                error=self._sanitize_error_message(
                    error_msg, basic_credentials, bearer_token, extra_secrets=auth_secrets
                ),
                activity_key=self.activity_key,
            )

    @classmethod
    def _sanitize_response_data(cls, data: Any) -> Any:
        """Recursively truncate massive base64 data URIs and long base64 strings in response to keep output clean."""
        if isinstance(data, dict):
            return {k: cls._sanitize_response_data(v) for k, v in data.items()}
        elif isinstance(data, list):
            return [cls._sanitize_response_data(item) for item in data]
        elif isinstance(data, str):
            # Check for data URI base64 (e.g. data:application/pdf;base64,...)
            if data.startswith("data:") and ";base64," in data:
                prefix, b64_part = data.split(";base64,", 1)
                approx_kb = round((len(b64_part) * 3 / 4) / 1024, 1)
                return f"{prefix};base64,<base64 data truncated (~{approx_kb} KB)>"
            # Check for long raw base64 strings (> 500 chars)
            if len(data) > 500 and re.fullmatch(r"[A-Za-z0-9+/=\r\n]+", data):
                approx_kb = round((len(data) * 3 / 4) / 1024, 1)
                return f"<base64 data truncated (~{approx_kb} KB)>"
            return data
        return data

    @classmethod
    def _is_file_dict(cls, d: dict[str, Any]) -> bool:
        """Check if a dictionary represents a single file object rather than a {field: file} mapping."""
        file_keys = {
            "path", "file_path", "storage_path", "file_url", "url",
            "filename", "file_name", "content", "data", "base64",
            "s3_uri", "object_key", "bucket", "dest_path",
        }
        return any(k in d for k in file_keys)

    @staticmethod
    def _parse_s3_ref(spec: Any) -> tuple[str, str] | None:
        """Extract (bucket, object_key) from an S3 reference.

        Accepts an attachment dict ({bucket, object_key} or {s3_uri}), an s3:// URI,
        or a virtual-hosted / path-style https S3 URL. Returns None otherwise.
        """
        if isinstance(spec, dict):
            bucket = spec.get("bucket") or spec.get("bucket_name")
            key = spec.get("object_key") or spec.get("key")
            if bucket and key:
                return str(bucket).strip(), str(key).strip()
            spec = spec.get("s3_uri") or spec.get("url") or spec.get("file_url") or spec.get("path") or ""

        if not isinstance(spec, str):
            return None

        clean = spec.strip()
        if not clean:
            return None

        if clean.lower().startswith("s3://"):
            bucket, _, key = clean[5:].partition("/")
            return (bucket.strip(), key.strip()) if bucket and key else None

        if is_s3_url(clean):
            parsed = urllib.parse.urlparse(clean)
            host = (parsed.hostname or "").lower()
            path = urllib.parse.unquote(parsed.path.lstrip("/"))
            if host.startswith("s3.") or host.startswith("s3-"):
                bucket, _, key = path.partition("/")
            else:
                bucket, key = host.split(".s3", 1)[0], path
            return (bucket.strip(), key.strip()) if bucket and key else None

        return None

    @classmethod
    def _find_upstream_downloaded_file(cls, context: dict[str, Any] | None) -> str | None:
        """Find downloaded file path from upstream s3_download or file-producing workflow nodes."""
        if not context:
            return None
        reserved_keys = {"variables", "workflow", "error", "__execution_id", "__output"}
        for nid, nval in reversed(list(context.items())):
            if str(nid).lower() in reserved_keys or not isinstance(nval, dict):
                continue
            candidates = []
            if isinstance(nval.get("data"), dict):
                candidates.append(nval["data"])
            candidates.append(nval)
            for cand in candidates:
                for k in ("dest_path", "file_path", "path", "output_path", "download_path"):
                    val = cand.get(k)
                    if val and isinstance(val, str) and not is_s3_url(val):
                        if Path(val).is_file() or os.path.exists(val):
                            return val
        return None

    @classmethod
    def _find_excel_attachment(cls, attachments: list[Any]) -> dict[str, Any] | None:
        """Find the Excel attachment (.xlsx / .xls / spreadsheet) from a list of attachment dictionaries."""
        if not attachments or not isinstance(attachments, list):
            return None
        excel_candidates = []
        for att in attachments:
            if not isinstance(att, dict):
                continue
            fname = str(att.get("filename") or att.get("file_name") or "").lower()
            mime = str(att.get("content_type") or att.get("mime_type") or "").lower()
            if fname.endswith((".xlsx", ".xls")) or "spreadsheet" in mime or "excel" in mime:
                excel_candidates.append(att)
        if excel_candidates:
            return excel_candidates[0]
        if attachments and isinstance(attachments[0], dict):
            return attachments[0]
        return None

    @classmethod
    def get_downloads_dir(cls) -> Path:
        """Get the temporary downloads directory, defaulting to ephemeral /tmp to prevent saving to host disk."""
        if Path("/tmp").is_dir():
            tmp_dl = Path("/tmp/workflow_downloads")
            tmp_dl.mkdir(parents=True, exist_ok=True)
            return tmp_dl
        if DOWNLOADS_DIR is not None:
            DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)
            return DOWNLOADS_DIR
        local_dir = (Path(tempfile.gettempdir()) / "workflow_downloads").resolve()
        local_dir.mkdir(parents=True, exist_ok=True)
        return local_dir

    @classmethod
    def _resolve_file_path(cls, file_path_str: str) -> Path | None:
        """Resolve a file path for multipart upload.

        1. If absolute path, use it directly if it exists.
        2. If filename or relative path, automatically resolve relative to /app/downloads (or downloads dir).
        3. Fallback checks for cwd, attachments dir, data dir.
        4. Return Path if file exists, else None.
        """
        if not file_path_str:
            return None

        clean_str = file_path_str.strip()
        if not clean_str or "\x00" in clean_str:
            return None

        # Strip file:// prefix if present
        if clean_str.startswith("file://"):
            clean_str = clean_str[7:]
            if os.name == "nt" and clean_str.startswith("/"):
                clean_str = clean_str.lstrip("/")

        clean_filename = re.split(r"[\\/]", clean_str)[-1]
        downloads_dir = cls.get_downloads_dir()

        # Security check: block path traversal attempts escaping allowed directories
        raw_p = Path(clean_str)
        if any(part == ".." for part in raw_p.parts):
            try:
                r_abs = raw_p.resolve()
                allowed_roots = [downloads_dir.resolve(), DOWNLOADS_DIR.resolve(), Path.cwd().resolve()]
                if not any(r_abs == root or root in r_abs.parents for root in allowed_roots):
                    return None
            except Exception:
                return None

        # Check central resolve_file_path from utils first
        utils_candidate = resolve_file_path(clean_str)
        if utils_candidate and utils_candidate.is_file():
            return utils_candidate.resolve()

        # 1. Absolute path check
        is_abs = (
            os.path.isabs(clean_str)
            or Path(clean_str).is_absolute()
            or clean_str.startswith("/")
            or clean_str.startswith("\\")
        )
        if is_abs:
            abs_path = Path(clean_str)
            if abs_path.is_file():
                return abs_path.resolve()
            # If absolute path was /app/downloads/<filename> or /downloads/<filename>
            # but running on host/Windows where /app doesn't exist, check downloads_dir
            if clean_str.startswith(("/app/downloads/", "\\app\\downloads\\", "/downloads/", "\\downloads\\")):
                candidate = downloads_dir / clean_filename
                if candidate.is_file():
                    return candidate.resolve()
            # Fallback for client local paths (e.g. C:\Users\...\test.pdf) uploaded to downloads_dir
            if clean_filename:
                candidate = downloads_dir / clean_filename
                if candidate.is_file():
                    return candidate.resolve()
            return None

        # 2. Relative path / filename: automatically resolve relative to /app/downloads
        candidate_downloads = downloads_dir / clean_str
        if candidate_downloads.is_file():
            return candidate_downloads.resolve()

        if clean_filename:
            candidate_by_name = downloads_dir / clean_filename
            if candidate_by_name.is_file():
                return candidate_by_name.resolve()

        # 3. Fallback: check direct relative to cwd
        cwd_candidate = Path(clean_str)
        if cwd_candidate.is_file():
            return cwd_candidate.resolve()

        # Fallback: check resolve_file_path from utils
        utils_candidate = resolve_file_path(clean_str)
        if utils_candidate and utils_candidate.is_file():
            return utils_candidate.resolve()

        # Fallback: check email attachment storage path
        try:
            settings = Settings()
            if settings.email_attachment_storage_path and clean_filename:
                att_dir = Path(settings.email_attachment_storage_path).resolve()
                att_candidate = att_dir / clean_filename
                if att_candidate.is_file():
                    return att_candidate.resolve()
        except Exception:
            pass

        # Fallback: check data directory
        if clean_filename:
            data_candidate = Path("data") / clean_filename
            if data_candidate.is_file():
                return data_candidate.resolve()

        return None

    @classmethod
    def _direct_file_exists(cls, path_str: str) -> bool:
        """Check if a string path exists directly on the filesystem or downloads dir."""
        try:
            clean = path_str.strip()
            p = Path(clean)
            if p.is_file():
                return True
            dl = cls.get_downloads_dir()
            clean_filename = re.split(r"[\\/]", clean)[-1]
            if (dl / clean).is_file() or (dl / clean_filename).is_file():
                return True
            return False
        except Exception:
            return False

    @classmethod
    def _is_file_like(cls, key: str, val: Any) -> bool:
        """Determine if a key-value pair or value represents a file upload."""
        if val is None or val == "":
            return False

        # If val is a dict representing a file
        if isinstance(val, dict):
            return cls._is_file_dict(val)

        # If val is a list of items, check if any items look like files
        if isinstance(val, list):
            return any(cls._is_file_like(key, item) for item in val if item not in (None, ""))

        # If val is a string
        if isinstance(val, str):
            clean_val = val.strip()
            if not clean_val:
                return False

            # Data URI base64
            if clean_val.startswith("data:") and ";base64," in clean_val:
                return True

            # If clean_val is a JSON string of a list or dict
            if clean_val.startswith(("{", "[")):
                try:
                    parsed = json.loads(clean_val)
                    return cls._is_file_like(key, parsed)
                except Exception:
                    pass

            # Check if key name indicates a file field
            file_key_names = {
                "file", "files", "image", "images", "img", "imgs", "photo", "photos", "picture", "pictures",
                "pdf", "pdfs", "doc", "docs", "document", "documents",
                "attachment", "attachments", "upload", "uploads", "avatar", "media"
            }
            clean_key = str(key).strip().lower().replace("-", "_").replace(" ", "_")
            if clean_key in file_key_names or any(
                clean_key.startswith(k + "_") or clean_key.endswith("_" + k) for k in file_key_names
            ):
                return True

            # Check if filename or path has a recognized file extension
            path_part = clean_val.split("?")[0].split("#")[0]
            clean_filename = re.split(r"[\\/]", path_part)[-1]
            if "." in clean_filename:
                ext = "." + clean_filename.rsplit(".", 1)[-1].lower()
                common_file_exts = {
                    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".tiff", ".tif", ".svg", ".ico",
                    ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".txt", ".rtf", ".csv",
                    ".tsv", ".zip", ".tar", ".gz", ".7z", ".rar", ".mp3", ".wav", ".ogg", ".mp4",
                    ".avi", ".mov", ".mkv", ".json", ".xml", ".bin"
                }
                if ext in common_file_exts:
                    return True

            # Check if exists on filesystem or in downloads directory
            try:
                dl_dir = cls.get_downloads_dir()
                if (
                    Path(clean_val).is_file()
                    or (dl_dir / clean_val).is_file()
                    or (dl_dir / clean_filename).is_file()
                    or (DOWNLOADS_DIR / clean_filename).is_file()
                ):
                    return True
            except Exception:
                pass

        return False

    @classmethod
    def _has_file_in_body(cls, raw_body: Any) -> bool:
        """Check if raw_body contains any file indicators."""
        if not raw_body:
            return False
        body_val = raw_body
        if isinstance(body_val, str) and body_val.strip().startswith(("{", "[")):
            try:
                body_val = json.loads(body_val)
            except Exception:
                pass
        if isinstance(body_val, list):
            for item in body_val:
                if isinstance(item, dict):
                    k = item.get("key") or item.get("id") or item.get("name") or item.get("field") or ""
                    v = item.get("value")
                    t = str(item.get("type") or "").strip().lower()
                    if t in {"file", "multifile"} or cls._is_file_like(str(k), v):
                        return True
        elif isinstance(body_val, dict):
            return any(cls._is_file_like(str(k), v) for k, v in body_val.items())
        return False

    @classmethod
    def _find_upstream_extraction_data(cls, context: dict[str, Any] | None) -> dict[str, Any] | None:
        """Find extracted document/excel data from upstream workflow nodes."""
        if not context:
            return None
        reserved_keys = {"variables", "workflow", "error", "__execution_id", "__output"}
        for nid, nval in reversed(list(context.items())):
            if str(nid).lower() in reserved_keys or not isinstance(nval, dict):
                continue
            candidates: list[dict[str, Any]] = []
            if isinstance(nval.get("data"), dict):
                candidates.append(nval["data"])
            if isinstance(nval.get("output_data"), dict):
                candidates.append(nval["output_data"])
            candidates.append(nval)

            for cand in candidates:
                has_items = any(isinstance(cand.get(k), list) and bool(cand[k]) for k in ("sap_items", "items", "order_items"))
                has_extract_keys = any(
                    k in cand
                    for k in (
                        "Material Code", "material_code", "Sold To Party", "customer_mapping",
                        "Plant Code", "plant_code", "Extraction Status"
                    )
                )
                if has_items or has_extract_keys:
                    return cand
        return None

    @classmethod
    def _sanitize_to_items(
        cls,
        raw_items: Any,
        default_po: str = "By Mail",
        default_plant: str = "",
    ) -> list[dict[str, str]]:
        """Sanitize line items strictly for SAP OData SOItemSet schema.

        SAP strictly rejects unexpected properties like 'description', 'line_number', 'raw_text'.
        Allowed properties: PurchaseOrder, PurchaseItem, Material, RequestedQuantity, RequestedQuantityUnit, Plant.
        """
        if isinstance(raw_items, str):
            raw_str = raw_items.strip()
            if raw_str.startswith("["):
                try:
                    raw_items = json.loads(raw_str)
                except Exception:
                    try:
                        import ast
                        raw_items = ast.literal_eval(raw_str)
                    except Exception:
                        raw_items = []
            elif not raw_str:
                return []

        if not isinstance(raw_items, list):
            return []

        sanitized: list[dict[str, str]] = []
        for idx, item in enumerate(raw_items):
            if not isinstance(item, dict):
                continue
            material = (
                item.get("Material")
                or item.get("material_code")
                or item.get("material")
                or (item.get("material_mapping") or {}).get("material_code")
                or ""
            )
            if not material:
                continue
            qty = (
                item.get("RequestedQuantity")
                or item.get("quantity")
                or item.get("qty")
                or "1"
            )
            unit = (
                item.get("RequestedQuantityUnit")
                or item.get("unit")
                or item.get("uom")
                or (item.get("material_mapping") or {}).get("uom")
                or "PC"
            )
            plant = (
                item.get("Plant")
                or item.get("Plant Code")
                or item.get("plant_code")
                or default_plant
                or ""
            )
            po = (
                item.get("PurchaseOrder")
                or item.get("purchase_order")
                or item.get("Purchase Order")
                or default_po
                or "By Mail"
            )
            item_no = (
                item.get("PurchaseItem")
                or item.get("purchase_item")
                or str((idx + 1) * 10)
            )

            sanitized.append({
                "PurchaseOrder": str(po),
                "PurchaseItem": str(item_no),
                "Material": str(material).strip(),
                "RequestedQuantity": str(qty).strip(),
                "RequestedQuantityUnit": str(unit).strip(),
                "Plant": str(plant).strip(),
            })
        return sanitized

    @classmethod
    def _build_sanitized_to_items(
        cls,
        upstream_extraction_data: dict[str, Any],
        default_po: str = "By Mail",
        default_plant: str = "",
    ) -> list[dict[str, str]]:
        """Build sanitized SAP OData ToItems from upstream extraction data."""
        raw_items = (
            upstream_extraction_data.get("sap_items")
            or upstream_extraction_data.get("items")
            or upstream_extraction_data.get("order_items")
        )
        if isinstance(raw_items, list) and raw_items:
            return cls._sanitize_to_items(raw_items, default_po=default_po, default_plant=default_plant)

        materials_str = str(upstream_extraction_data.get("Material Code") or upstream_extraction_data.get("material_code") or "")
        if materials_str:
            mat_list = [m.strip() for m in materials_str.split(",") if m.strip()]
            qty_str = str(upstream_extraction_data.get("Quantity") or upstream_extraction_data.get("quantity") or "")
            qty_list = [q.strip() for q in qty_str.split(",") if q.strip()]
            uom_str = str(upstream_extraction_data.get("UOM") or upstream_extraction_data.get("uom") or "")
            uom_list = [u.strip() for u in uom_str.split(",") if u.strip()]

            out: list[dict[str, str]] = []
            for idx, mat in enumerate(mat_list):
                out.append({
                    "PurchaseOrder": default_po,
                    "PurchaseItem": str((idx + 1) * 10),
                    "Material": mat,
                    "RequestedQuantity": qty_list[idx] if idx < len(qty_list) else "1",
                    "RequestedQuantityUnit": uom_list[idx] if idx < len(uom_list) else "PC",
                    "Plant": default_plant,
                })
            return out

        return []

    @classmethod
    def _extract_form_data_and_files(
        cls,
        raw_body: Any,
        raw_files: Any,
        single_file: Any = None,
        file_field_name: str = "file",
        payload: dict[str, Any] | None = None,
    ) -> tuple[dict[str, str], list[tuple[str, Any]], str | None]:
        """Extract text form fields and file specifications from Postman-style body, files input, and payload."""
        form_data: dict[str, str] = {}
        file_specs: list[tuple[str, Any]] = []
        default_field = str(file_field_name or "file").strip() or "file"

        # 1. Parse raw_body if JSON string
        body_val = raw_body
        if isinstance(body_val, str) and body_val.strip().startswith(("{", "[")):
            try:
                body_val = json.loads(body_val)
            except Exception:
                pass

        # If a single Postman-style row dict was passed as body (e.g. {"key": "file", "value": "test_pdf.pdf", "type": "file"})
        if (
            isinstance(body_val, dict)
            and ("key" in body_val or "field" in body_val or "id" in body_val)
            and "value" in body_val
        ):
            body_val = [body_val]

        if isinstance(body_val, list):
            for item in body_val:
                if isinstance(item, dict):
                    k = item.get("key") or item.get("id") or item.get("name") or item.get("field") or item.get("label")
                    v = item.get("value")
                    item_type = str(item.get("type") or "text").strip().lower()
                    if not k:
                        continue

                    k_str = str(k)
                    is_file = item_type in {"file", "multifile"} or cls._is_file_like(k_str, v)
                    if is_file:
                        if isinstance(v, str) and v.strip().startswith("["):
                            try:
                                v = json.loads(v)
                            except Exception:
                                pass
                        if isinstance(v, str) and ("," in v or "\n" in v) and not cls._direct_file_exists(v):
                            for sub_v in re.split(r"[\n,]", v):
                                if sub_v.strip():
                                    file_specs.append((k_str, sub_v.strip()))
                        elif isinstance(v, list):
                            for sub_v in v:
                                if sub_v not in (None, ""):
                                    file_specs.append((k_str, sub_v))
                        elif v not in (None, ""):
                            file_specs.append((k_str, v))
                    else:
                        if v is not None:
                            form_data[k_str] = cls._format_scalar_value(v)
                elif item not in (None, ""):
                    if cls._is_file_like(default_field, item):
                        file_specs.append((default_field, item))
        elif isinstance(body_val, dict):
            for k, v in body_val.items():
                if v is None:
                    continue
                k_str = str(k)
                if cls._is_file_like(k_str, v):
                    if isinstance(v, str) and v.strip().startswith("["):
                        try:
                            v = json.loads(v)
                        except Exception:
                            pass
                    if isinstance(v, str) and ("," in v or "\n" in v) and not cls._direct_file_exists(v):
                        for sub_v in re.split(r"[\n,]", v):
                            if sub_v.strip():
                                file_specs.append((k_str, sub_v.strip()))
                    elif isinstance(v, list):
                        for sub_v in v:
                            if sub_v not in (None, ""):
                                file_specs.append((k_str, sub_v))
                    elif v not in (None, ""):
                        file_specs.append((k_str, v))
                else:
                    form_data[k_str] = cls._format_scalar_value(v)
        elif isinstance(body_val, str):
            kv_dict = cls._parse_key_value_string(body_val)
            for k, v in kv_dict.items():
                if cls._is_file_like(str(k), v):
                    file_specs.append((str(k), v))
                else:
                    form_data[str(k)] = str(v)

        # 2. Extract from single_file (backward compatibility for direct single file selector)
        if single_file not in (None, ""):
            if isinstance(single_file, str) and single_file.strip():
                sf_str = single_file.strip()
                if ("," in sf_str or "\n" in sf_str) and not cls._direct_file_exists(sf_str):
                    for sub in re.split(r"[\n,]", sf_str):
                        if sub.strip():
                            file_specs.append((default_field, sub.strip()))
                else:
                    file_specs.append((default_field, sf_str))
            elif isinstance(single_file, dict):
                k = single_file.get("field") or single_file.get("field_name") or single_file.get("key") or default_field
                file_specs.append((str(k), single_file))
            elif isinstance(single_file, (list, tuple)):
                for item in single_file:
                    if isinstance(item, str) and item.strip():
                        file_specs.append((default_field, item.strip()))
                    elif item not in (None, ""):
                        file_specs.append((default_field, item))

        # 3. Extract from raw_files (unified files array or dict/list)
        if raw_files not in (None, "", {}, []):
            files_val = raw_files
            if isinstance(files_val, str) and files_val.strip().startswith(("{", "[")):
                try:
                    files_val = json.loads(files_val)
                except Exception:
                    pass

            if isinstance(files_val, str) and files_val.strip():
                fv_str = files_val.strip()
                if ("," in fv_str or "\n" in fv_str) and not cls._direct_file_exists(fv_str):
                    for sub in re.split(r"[\n,]", fv_str):
                        if sub.strip():
                            file_specs.append((default_field, sub.strip()))
                else:
                    file_specs.append((default_field, fv_str))
            elif isinstance(files_val, dict):
                if cls._is_file_dict(files_val):
                    # Single file dict (e.g. from attachment_selector)
                    k = files_val.get("field") or files_val.get("field_name") or files_val.get("key") or default_field
                    file_specs.append((str(k), files_val))
                else:
                    # Key-value mapping of {field_name: file_spec}
                    for field_name, file_spec in files_val.items():
                        if isinstance(file_spec, list):
                            for sub_spec in file_spec:
                                if sub_spec not in (None, ""):
                                    file_specs.append((str(field_name), sub_spec))
                        elif file_spec not in (None, ""):
                            file_specs.append((str(field_name), file_spec))
            elif isinstance(files_val, list):
                for item in files_val:
                    if isinstance(item, str) and item.strip():
                        it_str = item.strip()
                        if ("," in it_str or "\n" in it_str) and not cls._direct_file_exists(it_str):
                            for sub in re.split(r"[\n,]", it_str):
                                if sub.strip():
                                    file_specs.append((default_field, sub.strip()))
                        else:
                            file_specs.append((default_field, it_str))
                    elif isinstance(item, dict):
                        if cls._is_file_dict(item):
                            k = item.get("field") or item.get("field_name") or item.get("key") or item.get("id") or default_field
                            file_specs.append((str(k), item))
                        else:
                            k = item.get("key") or item.get("id") or item.get("name") or item.get("field") or default_field
                            v = item.get("value")
                            if v not in (None, ""):
                                if isinstance(v, list):
                                    for sub_v in v:
                                        file_specs.append((str(k), sub_v))
                                else:
                                    file_specs.append((str(k), v))
                            else:
                                file_specs.append((default_field, item))
                    elif isinstance(item, (list, tuple)) and len(item) >= 2:
                        file_specs.append((str(item[0]), item[1]))

        # 4. Extract extra file keys and form fields from top-level payload
        if payload:
            for k, v in payload.items():
                k_lower = str(k).strip().lower()
                if k_lower in RESERVED_HTTP_KEYS or v in (None, "", {}, []):
                    continue
                k_str = str(k).strip()
                if cls._is_file_like(k_str, v):
                    if isinstance(v, str) and ("," in v or "\n" in v) and not cls._direct_file_exists(v):
                        for sub in re.split(r"[\n,]", v):
                            if sub.strip():
                                file_specs.append((k_str, sub.strip()))
                    elif isinstance(v, list):
                        for sub in v:
                            if sub not in (None, ""):
                                file_specs.append((k_str, sub))
                    else:
                        file_specs.append((k_str, v))
                elif k_str not in form_data:
                    form_data[k_str] = cls._format_scalar_value(v)

        # 5. Deduplicate file_specs preserving order
        unique_file_specs: list[tuple[str, Any]] = []
        seen_specs: set[tuple[str, str]] = set()
        for fn, fs in file_specs:
            spec_key = (
                str(fn),
                json.dumps(fs, sort_keys=True) if isinstance(fs, (dict, list)) else str(fs).strip()
            )
            if spec_key not in seen_specs:
                seen_specs.add(spec_key)
                unique_file_specs.append((fn, fs))

        return form_data, unique_file_specs, None

    @classmethod
    def _parse_key_value_string(cls, text: str) -> dict[str, str]:
        """Parse key-value text from multiline (key = value, key=value, key: value) or URL query-string."""
        if not text or not isinstance(text, str):
            return {}

        raw_str = text.strip()
        lines = [line.strip() for line in raw_str.splitlines() if line.strip()]
        result: dict[str, str] = {}

        # If multiline or clean key=value / key: value without URL-query '&'
        if len(lines) > 1 or (len(lines) == 1 and "&" not in raw_str and ("=" in raw_str or ":" in raw_str)):
            line_matches = []
            for line in lines:
                if ":" in line:
                    k, v = line.split(":", 1)
                    line_matches.append((k.strip(), v.strip()))
                elif "=" in line:
                    k, v = line.split("=", 1)
                    line_matches.append((k.strip(), v.strip()))
                else:
                    line_matches = []
                    break

            if line_matches:
                for k, v in line_matches:
                    if k:
                        result[str(k)] = str(v)
                return result

        # Fallback to standard URL query string (e.g. name=Arzu&role=developer)
        if "=" in raw_str:
            try:
                parsed_qs = urllib.parse.parse_qsl(raw_str, keep_blank_values=True)
                for k, v in parsed_qs:
                    result[str(k).strip()] = str(v).strip()
            except Exception:
                pass

        return result

    @classmethod
    def _normalize_form_urlencoded(cls, raw_body: Any) -> tuple[dict[str, str] | None, bool]:
        """Normalize form data for application/x-www-form-urlencoded and detect if any file row was included."""
        if raw_body in (None, "", {}):
            return None, False

        has_file = False
        body_val = raw_body
        if isinstance(body_val, str) and body_val.strip().startswith(("{", "[")):
            try:
                body_val = json.loads(body_val)
            except Exception:
                pass

        if isinstance(body_val, list):
            result: dict[str, str] = {}
            for item in body_val:
                if isinstance(item, dict):
                    item_type = str(item.get("type") or "text").strip().lower()
                    if item_type in {"file", "multifile"}:
                        has_file = True
                    k = item.get("key") or item.get("id") or item.get("name") or item.get("field") or item.get("label")
                    v = item.get("value")
                    if k is not None and v is not None:
                        result[str(k)] = cls._format_scalar_value(v)
            return result, has_file

        if isinstance(body_val, dict):
            return {str(k): cls._format_scalar_value(v) for k, v in body_val.items()}, False

        if isinstance(body_val, str):
            kv_dict = cls._parse_key_value_string(body_val)
            if kv_dict:
                return kv_dict, False

        return None, False

    @staticmethod
    def _format_scalar_value(v: Any) -> str:
        """Format boolean, numeric, and string scalar values."""
        if isinstance(v, bool):
            return "true" if v else "false"
        if isinstance(v, (int, float)):
            return str(v)
        if isinstance(v, (dict, list)):
            return json.dumps(v)
        return str(v)

    @classmethod
    def _resolve_mime_type(cls, filename: str, content: bytes | None = None, custom_mime: str | None = None) -> str:
        """Resolve precise MIME type for uploaded files using shared file service."""
        return shared_resolve_mime_type(filename, content, custom_mime)

    async def _prepare_files(
        self,
        file_specs: list[tuple[str, Any]],
        stack: contextlib.ExitStack,
    ) -> tuple[list[tuple[str, Any]] | None, str | None]:
        """Validate, open, and format file specs into httpx multipart file tuples."""
        if not file_specs:
            return None, None

        prepared_files: list[tuple[str, Any]] = []

        downloads_dir = self.get_downloads_dir()
        allowed_roots = [
            downloads_dir.resolve(),
            DOWNLOADS_DIR.resolve(),
            Path(tempfile.gettempdir()).resolve(),
            Path.cwd().resolve(),
        ]
        if Path("/app/downloads").is_dir():
            allowed_roots.append(Path("/app/downloads").resolve())
        if Path("/app").is_dir():
            allowed_roots.append(Path("/app").resolve())
        if Path("/tmp").is_dir():
            allowed_roots.append(Path("/tmp").resolve())
        try:
            settings = Settings()
            if settings.email_attachment_storage_path:
                allowed_roots.append(Path(settings.email_attachment_storage_path).resolve())
        except Exception:
            pass
        data_dir = Path("data").resolve()
        if data_dir.is_dir():
            allowed_roots.append(data_dir)

        for field_name, file_spec in file_specs:
            custom_filename: str | None = None
            custom_mime: str | None = None
            file_path_str: str = ""
            raw_content: bytes | None = None

            if isinstance(file_spec, str):
                file_path_str = file_spec.strip()
            elif isinstance(file_spec, dict):
                file_path_str = str(
                    file_spec.get("path")
                    or file_spec.get("file")
                    or file_spec.get("file_path")
                    or file_spec.get("filePath")
                    or file_spec.get("storage_path")
                    or file_spec.get("dest_path")
                    or file_spec.get("file_url")
                    or file_spec.get("url")
                    or file_spec.get("s3_uri")
                    or file_spec.get("value")
                    or ""
                ).strip()
                if not file_path_str and file_spec.get("bucket") and file_spec.get("object_key"):
                    file_path_str = f"s3://{str(file_spec['bucket']).strip()}/{str(file_spec['object_key']).strip()}"
                custom_filename = (
                    file_spec.get("filename")
                    or file_spec.get("file_name")
                    or file_spec.get("name")
                    or file_spec.get("file")
                )
                raw_mime = (
                    file_spec.get("content_type")
                    or file_spec.get("contentType")
                    or file_spec.get("mime_type")
                    or file_spec.get("mimeType")
                )
                if raw_mime and "/" in str(raw_mime):
                    custom_mime = str(raw_mime).strip().lower()

                if file_spec.get("content") is not None:
                    c = file_spec["content"]
                    if isinstance(c, bytes):
                        raw_content = c
                    elif isinstance(c, str):
                        try:
                            raw_content = base64.b64decode(c)
                        except Exception:
                            raw_content = c.encode("utf-8")
                elif file_spec.get("base64") is not None:
                    try:
                        raw_content = base64.b64decode(file_spec["base64"])
                    except Exception:
                        pass
            elif isinstance(file_spec, (list, tuple)) and len(file_spec) >= 2:
                # Format: (filename, file_handle_or_content, [mime])
                fname = file_spec[0]
                fcontent = file_spec[1]
                fmime = file_spec[2] if len(file_spec) > 2 else None
                if isinstance(fcontent, str) and Path(fcontent).is_file():
                    try:
                        f_bytes = Path(fcontent).read_bytes()
                        content_type = self._resolve_mime_type(str(fname), f_bytes, fmime)
                        prepared_files.append((
                            field_name,
                            (
                                str(fname),
                                f_bytes,
                                content_type,
                            ),
                        ))
                        continue
                    except Exception as exc:
                        return None, f"Failed to read file for field '{field_name}': {exc}"
                else:
                    prepared_files.append((field_name, file_spec))
                    continue
            else:
                return None, f"Invalid file specification for field '{field_name}': {file_spec}"

            # Check for data URI
            if file_path_str.startswith("data:") and ";base64," in file_path_str:
                try:
                    meta_part, b64_part = file_path_str.split(";base64,", 1)
                    raw_content = base64.b64decode(b64_part)
                    inferred_mime = meta_part.replace("data:", "").strip()
                    if "/" in inferred_mime:
                        custom_mime = custom_mime or inferred_mime
                except Exception as exc:
                    return None, f"Invalid data URI for field '{field_name}': {exc}"

            if raw_content is not None:
                filename = custom_filename or f"upload_{len(prepared_files)}"
                content_type = self._resolve_mime_type(filename, raw_content, custom_mime)
                prepared_files.append((field_name, (filename, raw_content, content_type)))
                continue

            if not file_path_str:
                return None, f"Invalid file specification for field '{field_name}': 'path' is required"

            # Prevent unauthenticated HTTP GET on AWS S3 URLs & fetch via authenticated S3 client
            s3_ref = self._parse_s3_ref(file_spec if isinstance(file_spec, dict) else file_path_str)
            if s3_ref or is_s3_url(file_path_str):
                s3_bucket, s3_key = s3_ref if s3_ref else (self._parse_s3_ref(file_path_str) or ("", ""))
                if not s3_bucket or not s3_key:
                    return None, f"Invalid S3 reference for field '{field_name}': '{file_path_str}'"

                candidate_name = custom_filename or s3_key.rsplit("/", 1)[-1] or f"upload_{len(prepared_files)}.xlsx"

                # Fetch directly from AWS S3 using existing S3 client and s3_download
                try:
                    s3_client = get_default_s3_client()
                    downloads_dir = self.get_downloads_dir()
                    unique_tmp_name = f"tmp_{uuid.uuid4().hex[:8]}_{candidate_name}"
                    dest_file_path = str(downloads_dir / unique_tmp_name)

                    def _dl():
                        return s3_download(
                            s3_client,
                            bucket=s3_bucket,
                            object_key=s3_key,
                            dest_path=dest_file_path,
                        )

                    dl_result = await asyncio.to_thread(_dl)
                    local_path = Path(dl_result.get("dest_path") or dest_file_path)
                    if not local_path.is_file():
                        return None, f"S3 download completed but destination file was not found: '{dest_file_path}'"

                    raw_bytes = local_path.read_bytes()
                    # Schedule automatic cleanup on exit and unlink immediately
                    stack.callback(lambda p=local_path: p.unlink(missing_ok=True) if hasattr(p, "unlink") else None)
                    try:
                        local_path.unlink(missing_ok=True)
                    except Exception:
                        pass

                    filename = custom_filename or dl_result.get("filename") or candidate_name
                    content_type = self._resolve_mime_type(filename, raw_bytes, custom_mime or dl_result.get("content_type"))
                    prepared_files.append((field_name, (filename, raw_bytes, content_type)))
                    continue
                except Exception as exc:
                    err_msg = f"Failed to download attachment from S3 (bucket: '{s3_bucket}', key: '{s3_key}'): {exc}"
                    logger.error("[HTTP_API_REQUEST] S3 download error: %s", err_msg)
                    return None, err_msg

            # Support remote HTTP/HTTPS file URLs
            if file_path_str.startswith(("http://", "https://")):
                try:
                    async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as dl_client:
                        dl_resp = await dl_client.get(file_path_str)
                        if dl_resp.status_code >= 400:
                            return None, f"Failed to download remote file for field '{field_name}' ('{file_path_str}'): HTTP {dl_resp.status_code}"
                        raw_content = dl_resp.content
                        cd = dl_resp.headers.get("content-disposition", "")
                        if "filename=" in cd:
                            custom_filename = custom_filename or cd.split("filename=")[-1].strip('"\'; ')
                        if not custom_filename:
                            url_name = file_path_str.split("?")[0].split("#")[0].rsplit("/", 1)[-1]
                            custom_filename = url_name or f"upload_{len(prepared_files)}"
                        custom_mime = custom_mime or dl_resp.headers.get("content-type")
                    filename = custom_filename
                    content_type = self._resolve_mime_type(filename, raw_content, custom_mime)
                    prepared_files.append((field_name, (filename, raw_content, content_type)))
                    continue
                except Exception as exc:
                    return None, f"Failed to download remote file for field '{field_name}' ('{file_path_str}'): {exc}"

            # Security: null byte check
            if "\x00" in file_path_str:
                return None, f"Invalid file path for field '{field_name}': null byte detected"

            # Strip file:// prefix if present
            if file_path_str.startswith("file://"):
                file_path_str = file_path_str[7:]
                if os.name == "nt" and file_path_str.startswith("/"):
                    file_path_str = file_path_str.lstrip("/")

            # Clean filename extracted across OS separators (/ and \)
            clean_filename = re.split(r'[\\/]', file_path_str)[-1]

            # Path resolution
            resolved_file = self._resolve_file_path(file_path_str)

            if not resolved_file or not resolved_file.is_file():
                return None, f"File not found for field '{field_name}': '{file_path_str}'"

            # Security: ensure resolved file is within allowed roots to prevent path traversal
            resolved_abs = resolved_file.resolve()
            is_allowed = any(
                resolved_abs == root or root in resolved_abs.parents
                for root in allowed_roots
            )
            raw_path = Path(file_path_str)
            if not is_allowed and any(part == ".." for part in raw_path.parts):
                return None, f"Path traversal attempt or file not allowed for field '{field_name}': '{file_path_str}'"

            # Determine filename and MIME type
            filename = custom_filename or clean_filename or resolved_file.name

            try:
                raw_bytes = resolved_file.read_bytes()
            except Exception as exc:
                return None, f"Failed to read file for field '{field_name}' ('{file_path_str}'): {exc}"

            content_type = self._resolve_mime_type(filename, raw_bytes, custom_mime)
            prepared_files.append((field_name, (filename, raw_bytes, content_type)))

        return prepared_files, None

    @classmethod
    def _normalize_headers(cls, raw_headers: Any) -> dict[str, str]:
        """Normalize headers from dict, JSON string, list of {key, value}, or multiline key: value text."""
        if not raw_headers:
            return {}

        if isinstance(raw_headers, str):
            trimmed = raw_headers.strip()
            if trimmed.startswith(("{", "[")):
                try:
                    parsed = json.loads(trimmed)
                    if isinstance(parsed, dict):
                        return {str(k): str(v) for k, v in parsed.items()}
                    if isinstance(parsed, list):
                        raw_headers = parsed
                except Exception:
                    pass
            if isinstance(raw_headers, str):
                kv_dict = cls._parse_key_value_string(raw_headers)
                if kv_dict:
                    return kv_dict
                return {}

        if isinstance(raw_headers, dict):
            return {str(k): str(v) for k, v in raw_headers.items()}

        if isinstance(raw_headers, list):
            result: dict[str, str] = {}
            for item in raw_headers:
                if isinstance(item, dict):
                    k = item.get("key") or item.get("name") or item.get("header")
                    v = item.get("value")
                    if k is not None and v is not None:
                        result[str(k)] = str(v)
            return result

        return {}

    @classmethod
    def _normalize_params(cls, raw_params: Any) -> dict[str, str]:
        """Normalize query params from dict, JSON string, query string, or list of {key, value} objects."""
        if not raw_params:
            return {}

        if isinstance(raw_params, str):
            trimmed = raw_params.strip()
            if trimmed.startswith(("{", "[")):
                try:
                    parsed = json.loads(trimmed)
                    if isinstance(parsed, dict):
                        return {str(k): str(v) for k, v in parsed.items()}
                    if isinstance(parsed, list):
                        raw_params = parsed
                except Exception:
                    pass
            if isinstance(raw_params, str):
                kv_dict = cls._parse_key_value_string(raw_params)
                if kv_dict:
                    return kv_dict
                return {}

        if isinstance(raw_params, dict):
            return {str(k): str(v) for k, v in raw_params.items()}

        if isinstance(raw_params, list):
            result: dict[str, str] = {}
            for item in raw_params:
                if isinstance(item, dict):
                    k = item.get("key") or item.get("name")
                    v = item.get("value")
                    if k is not None and v is not None:
                        result[str(k)] = str(v)
            return result

        return {}

    @staticmethod
    def _merge_auth_headers(
        user_headers: dict[str, str],
        auth_headers: dict[str, str],
    ) -> dict[str, str]:
        """Apply authoritative auth headers so unsafe user headers cannot overwrite them."""
        merged = dict(user_headers)
        for auth_key, auth_val in auth_headers.items():
            for existing_key in [k for k in merged if k.lower() == auth_key.lower()]:
                del merged[existing_key]
            merged[auth_key] = auth_val
        return merged

    @classmethod
    def _pick_auth_field(
        cls,
        payload: dict[str, Any],
        creds: dict[str, Any],
        raw_auth: Any,
        *keys: str,
    ) -> Any:
        auth_dict = raw_auth if isinstance(raw_auth, dict) else {}
        for source in (payload, creds, auth_dict):
            for key in keys:
                if key in source and source[key] not in (None, ""):
                    return _decrypt_secret_value(source[key])
        return None

    @classmethod
    def prepare_http_auth(
        cls,
        payload: dict[str, Any],
        *,
        method: str = "GET",
        body_type: Any = None,
    ) -> tuple[dict[str, Any] | None, str | None]:
        """Prepare normalized auth config for NONE, BASIC, BEARER, API_KEY, ERPNEXT_TOKEN, OAUTH2, CUSTOM_HEADERS."""
        raw_auth = payload.get("auth")
        raw_creds = payload.get("credentials")
        creds = raw_creds if isinstance(raw_creds, dict) else {}

        # Handle legacy tuple/list basic or bearer auth
        if isinstance(raw_auth, (tuple, list)):
            if len(raw_auth) == 2:
                u = str(_decrypt_secret_value(raw_auth[0])).strip()
                p = str(_decrypt_secret_value(raw_auth[1])) if raw_auth[1] is not None else ""
                if not u:
                    return None, "Username is required when Basic Authentication is selected"
                return {
                    "mode": "BASIC",
                    "basic_credentials": (u, p),
                    "headers": {},
                    "query_params": {},
                    "oauth2_config": None,
                    "secrets": [p] if p else [],
                }, None
            if len(raw_auth) == 1:
                tok = str(_decrypt_secret_value(raw_auth[0])).strip()
                if not tok:
                    return None, "Token is required when Bearer Authentication is selected"
                return {
                    "mode": "BEARER",
                    "basic_credentials": None,
                    "headers": {"Authorization": f"Bearer {tok}"},
                    "query_params": {},
                    "oauth2_config": None,
                    "secrets": [tok],
                }, None
            return None, "Invalid authentication format: 'auth' list/tuple must contain [username, password] or [token]"

        raw_auth_type = payload.get("auth_type") or payload.get("authentication_type")
        if raw_auth_type is None and creds:
            raw_auth_type = creds.get("auth_type") or creds.get("authentication_type") or creds.get("type")
        if raw_auth_type is None and isinstance(raw_auth, dict):
            raw_auth_type = raw_auth.get("auth_type") or raw_auth.get("authentication_type") or raw_auth.get("type")

        norm_type: str | None = None
        if raw_auth_type is not None and str(raw_auth_type).strip():
            raw_str = str(raw_auth_type).strip().upper().replace(" ", "_").replace("-", "_")
            if raw_str in {"BASIC", "BASIC_AUTH", "HTTP_BASIC"}:
                norm_type = "BASIC"
            elif raw_str in {"BEARER", "BEARER_TOKEN", "TOKEN"}:
                norm_type = "BEARER"
            elif raw_str in {"API_KEY", "APIKEY"}:
                norm_type = "API_KEY"
            elif raw_str in {"ERPNEXT_TOKEN", "ERPNEXT", "FRAPPE_TOKEN"}:
                norm_type = "ERPNEXT_TOKEN"
            elif raw_str in {"OAUTH2", "OAUTH_2", "OAUTH_2_0", "OAUTH2.0", "OAUTH"}:
                norm_type = "OAUTH2"
            elif raw_str in {"CUSTOM_HEADERS", "CUSTOM_HEADER", "CUSTOM"}:
                norm_type = "CUSTOM_HEADERS"
            elif raw_str in {"NONE", "NO_AUTH", "DISABLED", "OFF", "NULL"}:
                norm_type = "NONE"
            else:
                return (
                    None,
                    f"Unsupported authentication type '{raw_auth_type}'. Supported types: "
                    "NONE, BASIC, BEARER, API_KEY, ERPNEXT_TOKEN, OAUTH2, CUSTOM_HEADERS",
                )

        if norm_type == "NONE":
            return {
                "mode": "NONE",
                "basic_credentials": None,
                "headers": {},
                "query_params": {},
                "oauth2_config": None,
                "secrets": [],
            }, None

        # Implicit inference for backward compatibility when auth_type is omitted
        if norm_type is None:
            if isinstance(raw_auth, dict):
                if "token" in raw_auth or "bearer" in raw_auth or "access_token" in raw_auth:
                    norm_type = "BEARER"
                elif "username" in raw_auth or "user" in raw_auth:
                    norm_type = "BASIC"
            elif payload.get("auth_username") or creds.get("username"):
                norm_type = "BASIC"
            elif payload.get("bearer_token") or payload.get("auth_token") or creds.get("access_token") or creds.get("token"):
                norm_type = "BEARER"
            elif (
                payload.get("username") is not None
                and payload.get("password") is not None
                and (
                    method.upper() in {"GET", "HEAD", "OPTIONS"}
                    or str(body_type).strip().upper() in {"NONE", ""}
                )
            ):
                norm_type = "BASIC"

        if norm_type is None:
            return {
                "mode": "NONE",
                "basic_credentials": None,
                "headers": {},
                "query_params": {},
                "oauth2_config": None,
                "secrets": [],
            }, None

        if norm_type == "BASIC":
            username = cls._pick_auth_field(payload, creds, raw_auth, "username", "auth_username", "user")
            password = cls._pick_auth_field(payload, creds, raw_auth, "password", "auth_password", "pass")
            if username is None or not str(username).strip():
                return None, "Username is required when Basic Authentication is selected"
            u_str = str(username).strip()
            p_str = str(password) if password is not None else ""
            if _is_masked_secret(p_str):
                return (
                    None,
                    "Password appears masked ('****'). Re-enter your password in the workflow node or omit masked fields from runtime inputs.",
                )
            return {
                "mode": "BASIC",
                "basic_credentials": (u_str, p_str),
                "headers": {},
                "query_params": {},
                "oauth2_config": None,
                "secrets": [p_str] if p_str else [],
            }, None

        if norm_type == "BEARER":
            token = cls._pick_auth_field(
                payload, creds, raw_auth, "access_token", "token", "bearer_token", "auth_token", "bearer"
            )
            if token is None or not str(token).strip():
                return None, "Access Token is required when Bearer Token Authentication is selected"
            tok_str = str(token).strip()
            if _is_masked_secret(tok_str):
                return (
                    None,
                    "Access Token appears masked ('****'). Re-enter your token in the workflow node or omit masked fields from runtime inputs.",
                )
            return {
                "mode": "BEARER",
                "basic_credentials": None,
                "headers": {"Authorization": f"Bearer {tok_str}"},
                "query_params": {},
                "oauth2_config": None,
                "secrets": [tok_str],
            }, None

        if norm_type == "API_KEY":
            key_name = cls._pick_auth_field(
                payload, creds, raw_auth, "key_name", "api_key_name", "header_name", "param_name"
            )
            key_value = cls._pick_auth_field(
                payload, creds, raw_auth, "key_value", "api_key_value", "api_key", "value"
            )
            raw_loc = (
                cls._pick_auth_field(
                    payload, creds, raw_auth, "api_key_location", "send_in", "location", "in"
                )
                or "header"
            )
            loc = str(raw_loc).strip().lower().replace("-", "_")
            if key_name is None or not str(key_name).strip():
                return None, "Key Name is required when API Key Authentication is selected"
            if key_value is None or not str(key_value).strip():
                return None, "Key Value is required when API Key Authentication is selected"
            kn = str(key_name).strip()
            kv = str(key_value).strip()
            if _is_masked_secret(kv):
                return (
                    None,
                    "API Key Value appears masked ('****'). Re-enter the value in the workflow node or omit masked fields from runtime inputs.",
                )
            if loc in {"query", "query_param", "query_params", "query_parameter", "params"}:
                return {
                    "mode": "API_KEY",
                    "basic_credentials": None,
                    "headers": {},
                    "query_params": {kn: kv},
                    "oauth2_config": None,
                    "secrets": [kv],
                }, None
            if loc in {"header", "headers"}:
                return {
                    "mode": "API_KEY",
                    "basic_credentials": None,
                    "headers": {kn: kv},
                    "query_params": {},
                    "oauth2_config": None,
                    "secrets": [kv],
                }, None
            return None, f"Unsupported API Key location '{raw_loc}'. Supported: header, query"

        if norm_type == "ERPNEXT_TOKEN":
            api_key = cls._pick_auth_field(payload, creds, raw_auth, "api_key", "key_value")
            api_secret = cls._pick_auth_field(payload, creds, raw_auth, "api_secret", "secret")
            if api_key is None or not str(api_key).strip():
                return None, "API Key is required when ERPNext Token Authentication is selected"
            if api_secret is None or not str(api_secret).strip():
                return None, "API Secret is required when ERPNext Token Authentication is selected"
            ak = str(api_key).strip()
            sec = str(api_secret).strip()
            if _is_masked_secret(ak) or _is_masked_secret(sec):
                return (
                    None,
                    "ERPNext API Key/Secret appears masked ('****'). Re-enter your ERPNext API Key & Secret in the workflow node and re-publish, or pass real credentials instead of '****'.",
                )
            return {
                "mode": "ERPNEXT_TOKEN",
                "basic_credentials": None,
                "headers": {"Authorization": f"token {ak}:{sec}"},
                "query_params": {},
                "oauth2_config": None,
                "secrets": [ak, sec],
            }, None

        if norm_type == "OAUTH2":
            token_url = cls._pick_auth_field(payload, creds, raw_auth, "token_url")
            client_id = cls._pick_auth_field(payload, creds, raw_auth, "client_id")
            client_secret = cls._pick_auth_field(payload, creds, raw_auth, "client_secret")
            refresh_token = cls._pick_auth_field(payload, creds, raw_auth, "refresh_token")
            grant_type = cls._pick_auth_field(payload, creds, raw_auth, "grant_type")
            scope = cls._pick_auth_field(payload, creds, raw_auth, "scope")
            access_token = cls._pick_auth_field(payload, creds, raw_auth, "access_token", "token")
            token_prefix = cls._pick_auth_field(payload, creds, raw_auth, "token_prefix") or "Bearer"
            username = cls._pick_auth_field(payload, creds, raw_auth, "username")
            password = cls._pick_auth_field(payload, creds, raw_auth, "password")
            expires_at = cls._pick_auth_field(payload, creds, raw_auth, "expires_at")

            for secret_label, secret_val in (
                ("Client Secret", client_secret),
                ("Refresh Token", refresh_token),
                ("Access Token", access_token),
                ("Password", password),
            ):
                if _is_masked_secret(secret_val):
                    return (
                        None,
                        f"OAuth 2.0 {secret_label} appears masked ('****'). Re-enter it in the workflow node or omit masked fields from runtime inputs.",
                    )

            norm_grant = (
                str(grant_type).strip().lower()
                if grant_type
                else ("refresh_token" if refresh_token else "client_credentials")
            )
            if not access_token or token_url:
                if not token_url or not str(token_url).strip().startswith(("http://", "https://")):
                    return None, "Valid Token URL (http:// or https://) is required for OAuth 2.0"
                if not client_id or not str(client_id).strip():
                    return None, "Client ID is required for OAuth 2.0"
                if not client_secret or not str(client_secret).strip():
                    return None, "Client Secret is required for OAuth 2.0"
                if norm_grant == "refresh_token" and not (refresh_token and str(refresh_token).strip()):
                    return None, "Refresh Token is required for OAuth 2.0 refresh_token grant"
                if norm_grant == "password" and not (username and str(username).strip()):
                    return None, "Username is required for OAuth 2.0 password grant"

            secrets = [
                str(s).strip()
                for s in (client_secret, refresh_token, password, access_token)
                if s is not None and str(s).strip()
            ]
            return {
                "mode": "OAUTH2",
                "basic_credentials": None,
                "headers": {},
                "query_params": {},
                "oauth2_config": {
                    "token_url": str(token_url).strip() if token_url else "",
                    "client_id": str(client_id).strip() if client_id else "",
                    "client_secret": str(client_secret).strip() if client_secret else "",
                    "grant_type": norm_grant,
                    "scope": str(scope).strip() if scope else None,
                    "refresh_token": str(refresh_token).strip() if refresh_token else None,
                    "username": str(username).strip() if username else None,
                    "password": str(password) if password is not None else None,
                    "access_token": str(access_token).strip() if access_token else None,
                    "expires_at": expires_at,
                    "token_prefix": str(token_prefix).strip() or "Bearer",
                },
                "secrets": secrets,
            }, None

        if norm_type == "CUSTOM_HEADERS":
            raw_custom = (
                payload.get("custom_headers")
                or creds.get("custom_headers")
                or creds.get("headers")
                or (raw_auth.get("custom_headers") if isinstance(raw_auth, dict) else None)
            )
            custom_hdrs = cls._normalize_headers(raw_custom)
            decrypted_hdrs = {
                k: str(_decrypt_secret_value(v))
                for k, v in custom_hdrs.items()
                if k and v is not None
            }
            if not decrypted_hdrs:
                return None, "At least one header key-value pair is required for Custom Headers authentication"
            secrets = [
                v for k, v in decrypted_hdrs.items() if _is_sensitive_header_name(k) and v
            ]
            return {
                "mode": "CUSTOM_HEADERS",
                "basic_credentials": None,
                "headers": decrypted_hdrs,
                "query_params": {},
                "oauth2_config": None,
                "secrets": secrets,
            }, None

        return None, None

    @classmethod
    async def _acquire_oauth2_token(
        cls,
        oauth2_cfg: dict[str, Any],
        *,
        timeout_seconds: float = 30.0,
        verify_ssl: bool = False,
        force_refresh: bool = False,
    ) -> tuple[str | None, str | None]:
        """Acquire or return a cached OAuth 2.0 access token without logging secrets."""
        pre_token = oauth2_cfg.get("access_token")
        token_url = oauth2_cfg.get("token_url") or ""
        if pre_token and not force_refresh:
            expires_at = oauth2_cfg.get("expires_at")
            if expires_at in (None, ""):
                return str(pre_token), None
            try:
                if time.time() < float(expires_at) - 30:
                    return str(pre_token), None
            except (TypeError, ValueError):
                return str(pre_token), None

        if not token_url:
            return (str(pre_token), None) if pre_token else (None, "Token URL is required for OAuth 2.0")

        refresh_digest = hashlib.sha256(
            str(oauth2_cfg.get("refresh_token") or "").encode("utf-8")
        ).hexdigest()[:12]
        cache_key = (
            f"{token_url}|{oauth2_cfg.get('client_id')}|"
            f"{oauth2_cfg.get('grant_type')}|{oauth2_cfg.get('scope') or ''}|{refresh_digest}"
        )

        if not force_refresh:
            cached = _OAUTH2_TOKEN_CACHE.get(cache_key)
            if cached is not None:
                cached_tok, exp = cached
                if time.time() < exp - 30:
                    return cached_tok, None
        else:
            _OAUTH2_TOKEN_CACHE.pop(cache_key, None)

        form_data: dict[str, str] = {
            "grant_type": oauth2_cfg["grant_type"],
            "client_id": oauth2_cfg["client_id"],
            "client_secret": oauth2_cfg["client_secret"],
        }
        if oauth2_cfg.get("scope"):
            form_data["scope"] = oauth2_cfg["scope"]
        if oauth2_cfg["grant_type"] == "refresh_token" and oauth2_cfg.get("refresh_token"):
            form_data["refresh_token"] = oauth2_cfg["refresh_token"]
        elif oauth2_cfg["grant_type"] == "password":
            form_data["username"] = oauth2_cfg.get("username") or ""
            form_data["password"] = oauth2_cfg.get("password") or ""

        try:
            async with httpx.AsyncClient(
                timeout=timeout_seconds,
                follow_redirects=False,
                verify=verify_ssl,
            ) as token_client:
                resp = await token_client.request(
                    "POST",
                    token_url,
                    data=form_data,
                    headers={"Accept": "application/json"},
                )
        except Exception as exc:
            return None, f"OAuth 2.0 token request failed: {exc}"

        if not resp.is_success:
            return None, f"OAuth 2.0 token endpoint returned HTTP {resp.status_code}"

        try:
            token_data = resp.json()
        except Exception:
            return None, "OAuth 2.0 token endpoint returned invalid JSON"

        access_token = str(token_data.get("access_token") or "").strip()
        if not access_token:
            return None, "OAuth 2.0 token response did not contain 'access_token'"

        try:
            expires_in = float(token_data.get("expires_in") or 3600)
        except (TypeError, ValueError):
            expires_in = 3600.0
        _OAUTH2_TOKEN_CACHE[cache_key] = (access_token, time.time() + max(expires_in, 60.0))

        if token_data.get("refresh_token"):
            oauth2_cfg["refresh_token"] = str(token_data["refresh_token"])

        return access_token, None

    @classmethod
    def _resolve_auth(
        cls,
        payload: dict[str, Any],
        method: str = "GET",
        body_type: Any = None,
    ) -> tuple[tuple[str, str] | None, str | None, str | None]:
        """Backward-compatible wrapper around :meth:`prepare_http_auth`."""
        auth_cfg, err = cls.prepare_http_auth(payload, method=method, body_type=body_type)
        if err or auth_cfg is None:
            return None, None, err
        bearer = None
        auth_header = auth_cfg["headers"].get("Authorization", "")
        if auth_header.startswith("Bearer "):
            bearer = auth_header[7:].strip()
        return auth_cfg["basic_credentials"], bearer, None

    @staticmethod
    def _sanitize_url(url: str, *, extra_sensitive_keys: set[str] | None = None) -> str:
        """Mask sensitive query parameters (token, secret, password, api_key) and user credentials in URLs for safe logging."""
        if not url:
            return url
        # Mask user:pass in http(s)://user:pass@host
        masked_url = re.sub(r"(://[^:]+:)([^@]+)(@)", r"\1***\3", url)
        if "?" not in masked_url:
            return masked_url
        try:
            base, query = masked_url.split("?", 1)
            parts = query.split("&")
            sensitive_keys = {"token", "access_token", "api_key", "apikey", "secret", "password", "auth", "key"}
            if extra_sensitive_keys:
                sensitive_keys |= {k.lower() for k in extra_sensitive_keys}
            sanitized_parts = []
            for part in parts:
                if "=" in part:
                    k, v = part.split("=", 1)
                    if k.lower() in sensitive_keys:
                        sanitized_parts.append(f"{k}=***")
                    else:
                        sanitized_parts.append(part)
                else:
                    sanitized_parts.append(part)
            return f"{base}?{'&'.join(sanitized_parts)}"
        except Exception:
            return masked_url

    @staticmethod
    def _sanitize_headers(
        headers: dict[str, str],
        *,
        extra_sensitive_keys: set[str] | None = None,
    ) -> dict[str, str]:
        """Mask sensitive authentication headers (Authorization, X-API-Key, etc.) for safe logging."""
        sensitive_keys = {
            "authorization",
            "x-api-key",
            "apikey",
            "x-auth-token",
            "x-csrf-token",
            "token",
            "secret",
            "api-key",
            "cookie",
            "set-cookie",
        }
        if extra_sensitive_keys:
            sensitive_keys |= {k.lower() for k in extra_sensitive_keys}
        sanitized = {}
        for k, v in headers.items():
            if k.lower() in sensitive_keys or _is_sensitive_header_name(k):
                str_v = str(v)
                lower_v = str_v.lower()
                if k.lower() == "authorization" and lower_v.startswith("bearer "):
                    sanitized[k] = "Bearer ***"
                elif k.lower() == "authorization" and lower_v.startswith("basic "):
                    sanitized[k] = "Basic ***"
                elif k.lower() == "authorization" and lower_v.startswith("token "):
                    sanitized[k] = "token ***"
                elif k.lower() == "authorization" and lower_v.startswith("zoho-oauthtoken "):
                    sanitized[k] = "Zoho-oauthtoken ***"
                else:
                    sanitized[k] = "***"
            else:
                sanitized[k] = v
        return sanitized

    @staticmethod
    def _sanitize_error_message(
        msg: str,
        basic_credentials: tuple[str, str] | None = None,
        bearer_token: str | None = None,
        *,
        extra_secrets: list[str] | None = None,
    ) -> str:
        """Strip passwords and authorization tokens from error messages."""
        if not msg:
            return msg
        cleaned = re.sub(r"Basic\s+[A-Za-z0-9+/=]+", "Basic ***", msg, flags=re.IGNORECASE)
        cleaned = re.sub(r"Bearer\s+[A-Za-z0-9._~+/-]+", "Bearer ***", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"token\s+[A-Za-z0-9._~:/+-]+", "token ***", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(
            r"Zoho-oauthtoken\s+[A-Za-z0-9._~+/-]+",
            "Zoho-oauthtoken ***",
            cleaned,
            flags=re.IGNORECASE,
        )
        cleaned = re.sub(r"(://[^:]+:)([^@]+)(@)", r"\1***\3", cleaned)
        if basic_credentials and len(basic_credentials) >= 2:
            password = basic_credentials[1]
            if password and len(password) >= 2:
                cleaned = cleaned.replace(password, "***")
        if bearer_token and len(bearer_token) >= 3:
            cleaned = cleaned.replace(bearer_token, "***")
        if extra_secrets:
            for secret in extra_secrets:
                if secret and len(secret) >= 2:
                    cleaned = cleaned.replace(secret, "***")
        return cleaned
