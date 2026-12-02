"""Workflow-service FastAPI application entry point.

Starts a minimal service that will grow into an email workflow engine.
For now it exposes a single GET endpoint that confirms the service is up.
"""

from __future__ import annotations

from contextlib import asynccontextmanager

from docforensic_common.db import TenantMiddleware
from docforensic_common.exceptions.http import register_exception_handlers
from docforensic_common.schemas.common import HealthResponse
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from prometheus_fastapi_instrumentator import Instrumentator
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from app.config import logger, settings
from app.routes.activity import router as activity_router
from app.routes.agentic_workflow import router as agentic_router
from app.routes.email import router as email_router
from app.routes.email_receive import router as email_receive_router
from app.routes.execution import router as execution_router
from app.routes.project import router as project_router
from app.routes.published_api import router as published_api_router
from app.routes.s3 import router as s3_router
from app.routes.schedule import router as schedule_router
from app.routes.workflow import router as workflow_router
from app.routes.users import router as user_router
from app.routes.dashboard import router as dashboard_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup/shutdown hooks for the workflow-service."""
    logger.info("workflow-service starting")
    yield
    logger.info("workflow-service stopped")


# ── App factory ───────────────────────────────────────────────────────────

app = FastAPI(
    title="Workflow Service",
    description="Email workflow automation for DocForensic",
    version="1.0.0",
    lifespan=lifespan,
)

# ── Middleware ─────────────────────────────────────────────────────────────

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition"],
)

app.add_middleware(TenantMiddleware)
app.add_middleware(ProxyHeadersMiddleware, trusted_hosts="*")

# ── Exception handlers ────────────────────────────────────────────────────

register_exception_handlers(app)

# ── State (JWT settings for shared get_current_user dependency) ───────────

app.state.jwt_secret_key = settings.secret_key
app.state.jwt_algorithm = settings.algorithm

# ── Routers ───────────────────────────────────────────────────────────────

app.include_router(activity_router, prefix="/activities")
app.include_router(email_router, prefix="/email")
app.include_router(email_receive_router, prefix="/email/receive")
app.include_router(s3_router, prefix="/s3")
app.include_router(project_router, prefix="/projects")
app.include_router(published_api_router, prefix="/run")
app.include_router(published_api_router, prefix="/published-api", include_in_schema=False)
app.include_router(workflow_router, prefix="/workflows")
app.include_router(agentic_router, prefix="/agentic-workflows")
app.include_router(execution_router, prefix="/executions")
app.include_router(schedule_router, prefix="/api/schedules")
app.include_router(user_router, prefix="/users")
app.include_router(dashboard_router, prefix="/dashboard")

# ── Prometheus metrics ────────────────────────────────────────────────────
Instrumentator(
    should_group_status_codes=False,
    excluded_handlers=["/metrics", "/health"],
).instrument(app).expose(app)


# ── Health ────────────────────────────────────────────────────────────────


@app.get("/health", response_model=HealthResponse)
async def health():
    return HealthResponse(status="ok", service=settings.service_name)


logger.info("workflow-service ready", port=settings.service_port)
