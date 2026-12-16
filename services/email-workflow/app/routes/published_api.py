"""Published API routes for workflow-service.

Provides the single Published Project API endpoint:
- GET /run/projects/{project_id}  -> View API modal (ready cURL, pre-filled inputs, release history)
- POST /run/projects/{project_id} -> Execute published Main Workflow pipeline on Temporal (Postman / cURL)
"""

from __future__ import annotations

import json
from urllib.parse import unquote_plus

from docforensic_common.exceptions.http import BadRequestException
from fastapi import APIRouter, Depends, Request
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.schemas.agentic_workflow import (
    ProjectPublishedApiResponse,
    PublishedApiRunRequest,
    PublishedApiRunResponse,
)
from app.services import agentic_workflow as agentic_service

router = APIRouter(tags=["Published API"])


def _parse_forwarded_header(header_value: str) -> tuple[str | None, str | None]:
    """Extract proto and host from RFC 7239 Forwarded header."""
    proto: str | None = None
    host: str | None = None
    first_entry = header_value.split(",")[0]
    for part in first_entry.split(";"):
        key, sep, val = part.strip().partition("=")
        if not sep:
            continue
        cleaned = val.strip().strip('"')
        lower_key = key.strip().lower()
        if lower_key == "proto" and cleaned.lower() in {"http", "https"} and proto is None:
            proto = cleaned.lower()
        elif lower_key == "host" and cleaned and host is None:
            host = cleaned
    return proto, host


def _resolve_base_url(request: Request) -> str:
    """Resolve external scheme and host cleanly behind TLS-terminating proxies (nginx/Cloudflare)."""
    headers = request.headers
    forwarded_proto, forwarded_host = (
        _parse_forwarded_header(headers["forwarded"])
        if "forwarded" in headers
        else (None, None)
    )

    scheme: str | None = None
    raw_xf_proto = headers.get("x-forwarded-proto", "")
    if raw_xf_proto:
        candidate = raw_xf_proto.split(",")[0].strip().lower()
        if candidate in {"http", "https"}:
            scheme = candidate

    if not scheme and forwarded_proto:
        scheme = forwarded_proto

    if not scheme and (
        headers.get("x-forwarded-ssl", "").strip().lower() == "on"
        or headers.get("front-end-https", "").strip().lower() == "on"
    ):
        scheme = "https"

    if not scheme and "cf-visitor" in headers:
        try:
            cf_scheme = str(json.loads(headers["cf-visitor"]).get("scheme", "")).lower()
            if cf_scheme in {"http", "https"}:
                scheme = cf_scheme
        except (ValueError, TypeError):
            pass

    if not scheme:
        scheme = request.base_url.scheme

    raw_xf_host = headers.get("x-forwarded-host", "").split(",")[0].strip()
    host = raw_xf_host or forwarded_host or headers.get("host", "").strip() or request.base_url.netloc
    if not host:
        return str(request.base_url).rstrip("/")

    return f"{scheme}://{host}".rstrip("/")


def _parse_run_payload(raw_bytes: bytes) -> PublishedApiRunRequest:
    """Parse JSON, text/plain, or URL-encoded JSON request bodies cleanly for Postman/cURL."""
    if not raw_bytes or not raw_bytes.strip():
        return PublishedApiRunRequest()

    text = raw_bytes.decode("utf-8", errors="replace").strip()
    if text.startswith("%7B") or text.startswith("%7b"):
        text = unquote_plus(text).strip()

    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        if '\\"' in text:
            try:
                parsed = json.loads(text.replace('\\"', '"').replace("\\n", "\n"))
            except json.JSONDecodeError as exc2:
                raise BadRequestException(
                    message="Invalid JSON request body",
                    detail=(
                        "Send valid JSON from input_payload like {\"input_data\": {...}} "
                        "with Content-Type: application/json."
                    ),
                ) from exc2
        else:
            raise BadRequestException(
                message="Invalid JSON request body",
                detail=(
                    "Send valid JSON from input_payload like {\"input_data\": {...}} "
                    "with Content-Type: application/json."
                ),
            ) from exc

    if isinstance(parsed, str):
        try:
            parsed = json.loads(parsed)
        except json.JSONDecodeError as exc:
            raise BadRequestException(
                message="Invalid JSON request body",
                detail="Request body decoded to a string instead of a JSON object.",
            ) from exc

    if parsed is None:
        return PublishedApiRunRequest()
    if not isinstance(parsed, dict):
        raise BadRequestException(
            message="Invalid request body type",
            detail="Request body must be a JSON object such as {\"input_data\": {...}}.",
        )

    if "input_payload" in parsed and "input_data" not in parsed and isinstance(parsed["input_payload"], dict):
        parsed = parsed["input_payload"]

    try:
        return PublishedApiRunRequest.model_validate(parsed)
    except ValidationError as exc:
        raise BadRequestException(
            message="Invalid request payload",
            detail=str(exc),
        ) from exc


@router.get(
    "/projects/{project_id}",
    response_model=ProjectPublishedApiResponse,
    summary="View Published API for project",
)
async def get_published_api_details(
    project_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> ProjectPublishedApiResponse:
    """Retrieve Published API cURL, pre-filled inputs, release history, and published workflows."""
    base_url = _resolve_base_url(request)
    return await agentic_service.get_project_published_api_details(
        db=db,
        project_id=project_id,
        base_url=base_url,
    )


@router.post(
    "/projects/{project_id}",
    response_model=PublishedApiRunResponse,
    summary="Run Published Project Workflow on Temporal",
    openapi_extra={
        "requestBody": {
            "required": False,
            "content": {
                "application/json": {
                    "schema": PublishedApiRunRequest.model_json_schema(),
                }
            },
        }
    },
)
async def run_published_api(
    project_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> PublishedApiRunResponse:
    """Execute the published Main Workflow pipeline on Temporal and return output/status."""
    base_url = _resolve_base_url(request)
    run_payload = _parse_run_payload(await request.body())
    return await agentic_service.run_published_project_api(
        db=db,
        project_id=project_id,
        payload=run_payload,
        base_url=base_url,
    )
