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
    base_url = str(request.base_url).rstrip("/")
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
    base_url = str(request.base_url).rstrip("/")
    run_payload = _parse_run_payload(await request.body())
    return await agentic_service.run_published_project_api(
        db=db,
        project_id=project_id,
        payload=run_payload,
        base_url=base_url,
    )
