"""HTTP API Request activity.

Executes external HTTP requests (GET, POST, PUT, DELETE, PATCH, HEAD, OPTIONS) using httpx
and returns the status code, parsed response, and response headers.
Supports multiple body types: NONE, FORM_DATA (with file and multifile uploads),
FORM_URLENCODED, and RAW (plain text and JSON).
Preserves backward compatibility for legacy body types (JSON, form, multipart, text).
"""

from __future__ import annotations

import contextlib
import json
import mimetypes
import os
from pathlib import Path
import re
import tempfile
from typing import Any
import urllib.parse

import httpx

from app.activities.base import BaseActivity, build_result
from app.activities.pdf_activities.utils import (
    DOWNLOADS_DIR,
    resolve_file_path,
    sanitize_filename,
)
from app.config import logger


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

        raw_files = payload.get("files")
        single_file = payload.get("file")
        file_field_name = str(payload.get("file_field_name") or "file").strip() or "file"

        has_files_input = bool(raw_files) or bool(single_file)
        has_body_input = raw_body not in (None, "", {}, [])

        raw_body_type = payload.get("body_type")
        try:
            body_type = normalize_body_type(
                raw_body_type,
                has_files=has_files_input,
                has_body=has_body_input,
            )
        except ValueError as exc:
            return build_result(
                False,
                error=str(exc),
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
            files_payload: list[tuple[str, Any]] | None = None
            content_payload: bytes | None = None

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

                    if not any(k.lower() == "content-type" for k in headers) and json_payload is not None:
                        headers["Content-Type"] = "application/json"

            elif body_type == "FORM_DATA":
                # Extract text fields and file specifications
                form_dict, file_specs, extract_err = self._extract_form_data_and_files(
                    raw_body=raw_body,
                    raw_files=raw_files,
                    single_file=single_file,
                    file_field_name=file_field_name,
                )
                if extract_err:
                    return build_result(
                        False,
                        error=extract_err,
                        activity_key=self.activity_key,
                    )

                form_data = form_dict

                if file_specs:
                    files_payload, file_err = self._prepare_files(file_specs, stack)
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
                form_dict, has_file_input = self._normalize_form_urlencoded(raw_body)
                if has_file_input:
                    return build_result(
                        False,
                        error="File inputs are not supported for body_type 'FORM_URLENCODED'. Use 'FORM_DATA' instead.",
                        activity_key=self.activity_key,
                    )
                form_data = form_dict
                if not any(k.lower() == "content-type" for k in headers):
                    headers["Content-Type"] = "application/x-www-form-urlencoded"

            elif body_type == "RAW":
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
                                    return build_result(
                                        False,
                                        error=f"Invalid JSON body: {exc}",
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
                        (k, (None, v))
                        for k, v in form_data.items()
                    ]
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

    @classmethod
    def _extract_form_data_and_files(
        cls,
        raw_body: Any,
        raw_files: Any,
        single_file: Any = None,
        file_field_name: str = "file",
    ) -> tuple[dict[str, str], list[tuple[str, Any]], str | None]:
        """Extract text form fields and file specifications from Postman-style body and files input."""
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

        if isinstance(body_val, list):
            for item in body_val:
                if isinstance(item, dict):
                    k = item.get("key") or item.get("id") or item.get("name") or item.get("field") or item.get("label")
                    v = item.get("value")
                    item_type = str(item.get("type") or "text").strip().lower()
                    if not k:
                        continue
                    if item_type in {"file", "multifile"}:
                        if isinstance(v, str) and v.strip().startswith("["):
                            try:
                                v = json.loads(v)
                            except Exception:
                                pass
                        if isinstance(v, list):
                            for sub_v in v:
                                if sub_v is not None:
                                    file_specs.append((str(k), sub_v))
                        elif v not in (None, ""):
                            file_specs.append((str(k), v))
                    else:
                        if v is not None:
                            form_data[str(k)] = cls._format_scalar_value(v)
        elif isinstance(body_val, dict):
            for k, v in body_val.items():
                if v is not None:
                    form_data[str(k)] = cls._format_scalar_value(v)
        elif isinstance(body_val, str):
            kv_dict = cls._parse_key_value_string(body_val)
            for k, v in kv_dict.items():
                form_data[str(k)] = str(v)

        # 2. Extract from single_file (backward compatibility for direct single file selector)
        if single_file not in (None, ""):
            if isinstance(single_file, str) and single_file.strip():
                file_specs.append((default_field, single_file.strip()))
            elif isinstance(single_file, dict):
                file_specs.append((default_field, single_file))
            elif isinstance(single_file, (list, tuple)):
                for item in single_file:
                    if isinstance(item, str) and item.strip():
                        file_specs.append((default_field, item.strip()))
                    elif item not in (None, ""):
                        file_specs.append((default_field, item))

        # 3. Extract from raw_files (unified files array or dict/list)
        files_val = raw_files
        if isinstance(files_val, str) and files_val.strip().startswith(("{", "[")):
            try:
                files_val = json.loads(files_val)
            except Exception:
                pass

        if isinstance(files_val, str) and files_val.strip():
            file_specs.append((default_field, files_val.strip()))
        elif isinstance(files_val, dict):
            for field_name, file_spec in files_val.items():
                if isinstance(file_spec, list):
                    for sub_spec in file_spec:
                        if sub_spec is not None:
                            file_specs.append((str(field_name), sub_spec))
                elif file_spec not in (None, ""):
                    file_specs.append((str(field_name), file_spec))
        elif isinstance(files_val, list):
            for item in files_val:
                if isinstance(item, str) and item.strip():
                    file_specs.append((default_field, item.strip()))
                elif isinstance(item, dict):
                    k = item.get("key") or item.get("id") or item.get("name") or item.get("field") or item.get("label")
                    v = (
                        item.get("value")
                        or item.get("path")
                        or item.get("file_path")
                        or item.get("storage_path")
                        or item.get("file_url")
                    )
                    if k and v:
                        if isinstance(v, list):
                            for sub_v in v:
                                file_specs.append((str(k), sub_v))
                        else:
                            file_specs.append((str(k), v))
                    elif v:
                        file_specs.append((default_field, v))
                    elif "path" in item or "file_path" in item or "storage_path" in item:
                        file_specs.append((default_field, item))
                elif isinstance(item, (list, tuple)) and len(item) >= 2:
                    file_specs.append((str(item[0]), item[1]))

        return form_data, file_specs, None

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
                if "=" in line:
                    k, v = line.split("=", 1)
                    line_matches.append((k.strip(), v.strip()))
                elif ":" in line:
                    k, v = line.split(":", 1)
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

    def _prepare_files(
        self,
        file_specs: list[tuple[str, Any]],
        stack: contextlib.ExitStack,
    ) -> tuple[list[tuple[str, Any]] | None, str | None]:
        """Validate, open, and format file specs into httpx multipart file tuples."""
        if not file_specs:
            return None, None

        prepared_files: list[tuple[str, Any]] = []

        allowed_roots = [
            DOWNLOADS_DIR.resolve(),
            Path(tempfile.gettempdir()).resolve(),
            Path("/tmp").resolve() if Path("/tmp").is_dir() else Path.cwd().resolve(),
            Path.cwd().resolve(),
        ]

        for field_name, file_spec in file_specs:
            custom_filename: str | None = None
            custom_mime: str | None = None
            file_path_str: str = ""

            if isinstance(file_spec, str):
                file_path_str = file_spec.strip()
            elif isinstance(file_spec, dict):
                file_path_str = str(
                    file_spec.get("path")
                    or file_spec.get("file_path")
                    or file_spec.get("value")
                    or ""
                ).strip()
                custom_filename = file_spec.get("filename")
                custom_mime = file_spec.get("content_type") or file_spec.get("mime_type")
            elif isinstance(file_spec, (list, tuple)) and len(file_spec) >= 2:
                # Already a prepared tuple e.g. (filename, file_handle_or_content, [mime])
                prepared_files.append((field_name, file_spec))
                continue
            else:
                return None, f"Invalid file specification for field '{field_name}': {file_spec}"

            if not file_path_str:
                return None, f"Invalid file specification for field '{field_name}': 'path' is required"

            # Security: null byte check
            if "\x00" in file_path_str:
                return None, f"Invalid file path for field '{field_name}': null byte detected"

            # Clean filename extracted across OS separators (/ and \)
            clean_filename = re.split(r'[\\/]', file_path_str)[-1]

            # Path resolution
            raw_path = Path(file_path_str)
            resolved_file: Path | None = None

            # 1. Try resolve_file_path from utils (handles safe downloads lookup)
            candidate = resolve_file_path(file_path_str)
            if candidate and candidate.is_file():
                resolved_file = candidate
            elif raw_path.is_file():
                resolved_file = raw_path.resolve()
            elif clean_filename:
                # 2. Check if clean_filename exists in DOWNLOADS_DIR
                downloads_candidate = DOWNLOADS_DIR / clean_filename
                if downloads_candidate.is_file():
                    resolved_file = downloads_candidate.resolve()

            if not resolved_file or not resolved_file.is_file():
                return None, f"File not found for field '{field_name}': '{file_path_str}'"

            # Security: ensure resolved file is within allowed roots to prevent path traversal
            resolved_abs = resolved_file.resolve()
            is_allowed = any(
                resolved_abs == root or root in resolved_abs.parents
                for root in allowed_roots
            )
            if not is_allowed and any(part == ".." for part in raw_path.parts):
                return None, f"Path traversal attempt or file not allowed for field '{field_name}': '{file_path_str}'"

            # Determine filename and MIME type
            filename = custom_filename or clean_filename or resolved_file.name
            content_type = custom_mime or mimetypes.guess_type(filename)[0] or "application/octet-stream"

            try:
                file_handle = stack.enter_context(open(resolved_file, "rb"))
            except Exception as exc:
                return None, f"Failed to open file for field '{field_name}' ('{file_path_str}'): {exc}"

            prepared_files.append((field_name, (filename, file_handle, content_type)))

        return prepared_files, None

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
