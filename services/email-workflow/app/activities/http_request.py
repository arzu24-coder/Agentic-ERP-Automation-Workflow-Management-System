"""HTTP API Request activity.

Executes external HTTP requests (GET, POST, PUT, DELETE, PATCH) using httpx
and returns the status code, parsed response, and response headers.
Supports multiple body types: NONE, JSON, FORM_DATA (with file uploads),
FORM_URLENCODED, and RAW/TEXT.
"""

from __future__ import annotations

import contextlib
import json
import mimetypes
import os
from typing import Any
import urllib.parse

import httpx

from app.activities.base import BaseActivity, build_result
from app.config import logger


class HttpApiRequestActivity(BaseActivity):
    """Execute generic HTTP/API requests to external services."""

    activity_key = "http_api_request"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        """Execute the HTTP request with the configured method, url, headers, and body."""

        payload = {
            **config,
            **input_data,
        }

        # ------------------------------------------------------------------
        # 1. URL extraction & validation
        # ------------------------------------------------------------------
        url = payload.get("url")
        if not url or not isinstance(url, str) or not url.strip():
            return build_result(
                False,
                error="'url' is required for http_api_request",
                activity_key=self.activity_key,
            )

        url = url.strip()
        if not (url.startswith("http://") or url.startswith("https://")):
            return build_result(
                False,
                error=f"Invalid URL '{url}'. URL must start with 'http://' or 'https://'",
                activity_key=self.activity_key,
            )

        # ------------------------------------------------------------------
        # 2. Method extraction & normalization
        # ------------------------------------------------------------------
        raw_method = payload.get("method") or "GET"
        method = str(raw_method).strip().upper()
        allowed_methods = {"GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS"}
        if method not in allowed_methods:
            return build_result(
                False,
                error=f"Unsupported HTTP method '{method}'. Allowed: {sorted(allowed_methods)}",
                activity_key=self.activity_key,
            )

        # ------------------------------------------------------------------
        # 3. Headers extraction & normalization
        # ------------------------------------------------------------------
        headers = self._normalize_headers(payload.get("headers"))

        # ------------------------------------------------------------------
        # 4. Query params extraction
        # ------------------------------------------------------------------
        params = self._normalize_params(payload.get("params") or payload.get("query_params"))

        # ------------------------------------------------------------------
        # 5. Body & Files extraction & normalization
        # ------------------------------------------------------------------
        raw_body = payload.get("body")
        if raw_body is None:
            raw_body = payload.get("payload")

        raw_files = payload.get("files") or payload.get("file")

        raw_body_type = payload.get("body_type")
        if raw_body_type is None:
            if raw_files:
                body_type = "FORM_DATA"
            elif raw_body not in (None, ""):
                body_type = "JSON"
            else:
                body_type = "NONE"
        else:
            b_type = str(raw_body_type).strip().upper()
            if b_type in {"FORM_DATA", "FORMDATA", "MULTIPART", "MULTIPART/FORM-DATA"}:
                body_type = "FORM_DATA"
            elif b_type in {
                "FORM_URLENCODED",
                "FORM-URLENCODED",
                "URLENCODED",
                "X-WWW-FORM-URLENCODED",
                "APPLICATION/X-WWW-FORM-URLENCODED",
            }:
                body_type = "FORM_URLENCODED"
            elif b_type in {"RAW", "TEXT", "PLAIN", "TEXT/PLAIN"}:
                body_type = "RAW"
            elif b_type in {"JSON", "APPLICATION/JSON"}:
                body_type = "JSON"
            elif b_type in {"NONE", "NULL", ""}:
                body_type = "NONE"
            else:
                return build_result(
                    False,
                    error=f"Unsupported body_type '{raw_body_type}'. Supported types: NONE, JSON, FORM_DATA, FORM_URLENCODED, RAW",
                    activity_key=self.activity_key,
                )

        # ------------------------------------------------------------------
        # 6. Timeout
        # ------------------------------------------------------------------
        timeout_val = payload.get("timeout") or 30.0
        try:
            timeout_seconds = float(timeout_val)
        except (TypeError, ValueError):
            timeout_seconds = 30.0

        safe_url = self._sanitize_url(url)

        logger.info(
            "[HTTP_API_REQUEST] sending request",
            method=method,
            url=safe_url,
            body_type=body_type,
        )

        # ------------------------------------------------------------------
        # 7. Execute HTTP request with ExitStack for file management
        # ------------------------------------------------------------------
        with contextlib.ExitStack() as stack:
            json_payload: Any = None
            form_data: dict[str, str] | None = None
            files_payload: dict[str, Any] | None = None
            content_payload: bytes | str | None = None

            # --------------------------------------------------------------
            # Process body based on body_type
            # --------------------------------------------------------------
            if body_type == "JSON":
                if raw_body not in (None, ""):
                    if isinstance(raw_body, (dict, list)):
                        json_payload = raw_body
                    elif isinstance(raw_body, str):
                        try:
                            json_payload = json.loads(raw_body)
                        except Exception as exc:
                            return build_result(
                                False,
                                error=f"Invalid JSON body: {exc}",
                                activity_key=self.activity_key,
                            )
                    else:
                        json_payload = raw_body

                    if "content-type" not in {k.lower(): v for k, v in headers.items()} and json_payload is not None:
                        headers["Content-Type"] = "application/json"

            elif body_type == "FORM_DATA":
                form_data = self._normalize_form_data(raw_body)
                files_payload, file_err = self._prepare_files(raw_files, stack)
                if file_err:
                    return build_result(
                        False,
                        error=file_err,
                        activity_key=self.activity_key,
                    )

                # Do NOT manually set multipart/form-data header.
                # Remove any existing multipart content-type so httpx generates the boundary automatically.
                for k in list(headers.keys()):
                    if k.lower() == "content-type" and "multipart/form-data" in str(headers[k]).lower():
                        del headers[k]

            elif body_type == "FORM_URLENCODED":
                form_data = self._normalize_form_data(raw_body)
                if "content-type" not in {k.lower(): v for k, v in headers.items()}:
                    headers["Content-Type"] = "application/x-www-form-urlencoded"

            elif body_type == "RAW":
                if isinstance(raw_body, bytes):
                    content_payload = raw_body
                else:
                    content_payload = str(raw_body if raw_body is not None else "").encode("utf-8")
                if "content-type" not in {k.lower(): v for k, v in headers.items()}:
                    headers["Content-Type"] = "text/plain"

            # Construct request kwargs
            request_kwargs: dict[str, Any] = {
                "method": method,
                "url": url,
                "headers": headers,
                "params": params if params else None,
            }

            if body_type == "JSON" and json_payload is not None:
                request_kwargs["json"] = json_payload
            elif body_type == "FORM_DATA":
                if form_data is not None:
                    request_kwargs["data"] = form_data
                if files_payload is not None:
                    request_kwargs["files"] = files_payload
            elif body_type == "FORM_URLENCODED" and form_data is not None:
                request_kwargs["data"] = form_data
            elif body_type == "RAW" and content_payload is not None:
                request_kwargs["content"] = content_payload

            try:
                async with httpx.AsyncClient(timeout=timeout_seconds, follow_redirects=True) as client:
                    response = await client.request(**request_kwargs)
            except httpx.TimeoutException as exc:
                return build_result(
                    False,
                    error=f"HTTP request to '{safe_url}' timed out after {timeout_seconds}s: {exc}",
                    activity_key=self.activity_key,
                )
            except httpx.RequestError as exc:
                return build_result(
                    False,
                    error=f"HTTP request to '{safe_url}' failed: {exc}",
                    activity_key=self.activity_key,
                )
            except Exception as exc:
                return build_result(
                    False,
                    error=f"Unexpected error during HTTP request to '{safe_url}': {exc}",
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
        else:
            response_data = response.text

        # Graceful fallback: if response_data is a JSON string, attempt parsing
        if isinstance(response_data, str) and response_data.strip().startswith(("{", "[")):
            try:
                response_data = json.loads(response_data)
            except Exception:
                pass

        if response.is_success:
            logger.info(
                "[HTTP_API_REQUEST] request succeeded",
                status_code=response.status_code,
                url=safe_url,
            )
            return {
                "success": True,
                "data": response_data,
                "status_code": response.status_code,
                "is_success": True,
                "url": str(response.url),
                "headers": dict(response.headers),
                "metadata": {"activity": self.activity_key},
                "error": None,
            }
        else:
            snippet = str(response_data)[:300]
            error_msg = f"HTTP {response.status_code} error from '{safe_url}': {snippet}"
            logger.warning(
                "[HTTP_API_REQUEST] request returned error status",
                status_code=response.status_code,
                url=safe_url,
            )
            return {
                "success": False,
                "data": response_data,
                "status_code": response.status_code,
                "is_success": False,
                "url": str(response.url),
                "headers": dict(response.headers),
                "metadata": {"activity": self.activity_key},
                "error": error_msg,
            }

    def _prepare_files(
        self,
        raw_files: Any,
        stack: contextlib.ExitStack,
    ) -> tuple[dict[str, Any] | None, str | None]:
        """Validate, open, and format files for httpx multipart request."""
        if not raw_files:
            return None, None

        if isinstance(raw_files, str):
            try:
                raw_files = json.loads(raw_files)
            except Exception:
                return None, f"Invalid 'files' configuration: expected JSON dictionary, got: {raw_files}"

        if not isinstance(raw_files, dict):
            return None, f"Invalid 'files' configuration: expected dictionary of field_name -> file_path or file_spec, got {type(raw_files).__name__}"

        files_dict: dict[str, Any] = {}
        for field_name, file_spec in raw_files.items():
            if isinstance(file_spec, str):
                file_path = file_spec.strip()
                filename = os.path.basename(file_path)
                content_type = mimetypes.guess_type(file_path)[0] or "application/octet-stream"
            elif isinstance(file_spec, dict):
                file_path = str(file_spec.get("path") or file_spec.get("file_path") or "").strip()
                if not file_path:
                    return None, f"Invalid file specification for field '{field_name}': 'path' is required"
                filename = str(file_spec.get("filename") or os.path.basename(file_path))
                content_type = str(file_spec.get("content_type") or mimetypes.guess_type(file_path)[0] or "application/octet-stream")
            elif isinstance(file_spec, (list, tuple)):
                files_dict[field_name] = file_spec
                continue
            else:
                return None, f"Invalid file specification for field '{field_name}': {file_spec}"

            if not os.path.exists(file_path):
                return None, f"File not found for field '{field_name}': '{file_path}'"

            if not os.path.isfile(file_path):
                return None, f"Specified path is not a file for field '{field_name}': '{file_path}'"

            try:
                file_handle = stack.enter_context(open(file_path, "rb"))
            except Exception as exc:
                return None, f"Failed to open file for field '{field_name}' ('{file_path}'): {exc}"

            files_dict[field_name] = (filename, file_handle, content_type)

        return files_dict, None

    @staticmethod
    def _normalize_form_data(raw_body: Any) -> dict[str, str] | None:
        """Normalize form data from dict, JSON string, or key-value list."""
        if raw_body in (None, "", {}):
            return None

        if isinstance(raw_body, str):
            try:
                parsed = json.loads(raw_body)
                if isinstance(parsed, dict):
                    return {str(k): str(v) for k, v in parsed.items()}
                if isinstance(parsed, list):
                    raw_body = parsed
            except Exception:
                if "=" in raw_body:
                    try:
                        parsed_qs = urllib.parse.parse_qsl(raw_body, keep_blank_values=True)
                        return {str(k): str(v) for k, v in parsed_qs}
                    except Exception:
                        pass
                return None

        if isinstance(raw_body, dict):
            return {str(k): str(v) for k, v in raw_body.items()}

        if isinstance(raw_body, list):
            result: dict[str, str] = {}
            for item in raw_body:
                if isinstance(item, dict):
                    k = item.get("key") or item.get("name") or item.get("field")
                    v = item.get("value")
                    if k is not None and v is not None:
                        result[str(k)] = str(v)
            return result

        return None

    @staticmethod
    def _normalize_headers(raw_headers: Any) -> dict[str, str]:
        """Normalize headers from dict, JSON string, or list of {key, value} objects."""
        if not raw_headers:
            return {}

        if isinstance(raw_headers, str):
            try:
                parsed = json.loads(raw_headers)
                if isinstance(parsed, dict):
                    return {str(k): str(v) for k, v in parsed.items()}
                if isinstance(parsed, list):
                    raw_headers = parsed
            except Exception:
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

    @staticmethod
    def _normalize_params(raw_params: Any) -> dict[str, str]:
        """Normalize query params from dict, JSON string, or list of {key, value} objects."""
        if not raw_params:
            return {}

        if isinstance(raw_params, str):
            try:
                parsed = json.loads(raw_params)
                if isinstance(parsed, dict):
                    return {str(k): str(v) for k, v in parsed.items()}
                if isinstance(parsed, list):
                    raw_params = parsed
            except Exception:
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
    def _sanitize_url(url: str) -> str:
        """Mask sensitive query parameters (token, secret, password, api_key) in URLs for safe logging."""
        if not url or "?" not in url:
            return url
        try:
            base, query = url.split("?", 1)
            parts = query.split("&")
            sensitive_keys = {"token", "access_token", "api_key", "apikey", "secret", "password", "auth", "key"}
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
            return url

    @staticmethod
    def _sanitize_headers(headers: dict[str, str]) -> dict[str, str]:
        """Mask sensitive authentication headers (Authorization, X-API-Key, etc.) for safe logging."""
        sensitive_keys = {"authorization", "x-api-key", "token", "secret", "api-key", "cookie"}
        sanitized = {}
        for k, v in headers.items():
            if k.lower() in sensitive_keys:
                str_v = str(v)
                if k.lower() == "authorization" and str_v.lower().startswith("bearer "):
                    sanitized[k] = "Bearer ***"
                else:
                    sanitized[k] = "***"
            else:
                sanitized[k] = v
        return sanitized
