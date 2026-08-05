"""Tenant schema provisioning — creates tenant schemas in service databases.

When a new tenant is registered (in auth-service), every other service's
database also needs the tenant schema + cloned tables.  This module provides:

* ``provision_tenant_schema`` — called by each service to create the schema
  and clone its tables from public.
* ``provision_tenant_route`` — a ready-made FastAPI router with an internal
  ``POST /internal/provision-tenant`` endpoint.

Usage in each service::

    from docforensic_common.db.provision import create_provision_router

    app.include_router(
        create_provision_router(session_factory, ["documents", "ocr_models"]),
    )
"""

from __future__ import annotations

import re
from typing import Any, Mapping, Sequence

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


# ── Core provisioning function ────────────────────────────────────────────


async def provision_tenant_schema(
    session: AsyncSession,
    schema_name: str,
    tables: Sequence[str],
    seed_tables: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Create a tenant schema and clone listed tables from public.

    1. Validate schema name (SQL-injection safe)
    2. CREATE SCHEMA IF NOT EXISTS
    3. For each table: CREATE TABLE ... (LIKE public."table" INCLUDING ALL)
    4. Fix auto-increment sequences for each table's ``id`` column
    5. For each entry in ``seed_tables`` (must also appear in ``tables``):
       copy every row from ``public.<table>`` into ``<schema>.<table>`` and
       advance the tenant's id-sequence past the highest copied id so
       future inserts don't collide. Idempotent: skipped when the tenant
       table already has rows.

    Use ``seed_tables`` for reference data that the service expects in every
    tenant from day one (e.g. ``vidhi_vendor_templates`` — the nine
    bootstrap categories the classifier relies on). Don't list user-data
    tables here; they should start empty per tenant.

    Returns a dict with ``schema_name``, ``tables_created``, ``already_existed``,
    and ``tables_seeded``.
    """
    # Security: reject anything that isn't a valid SQL identifier
    if not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]*", schema_name):
        raise ValueError(f"Invalid schema name: {schema_name}")

    # Check if schema already exists
    result = await session.execute(
        text("SELECT 1 FROM information_schema.schemata WHERE schema_name = :name"),
        {"name": schema_name},
    )
    already_existed = result.scalar() is not None

    if not already_existed:
        await session.execute(text(f'CREATE SCHEMA "{schema_name}"'))

    tables_created: list[str] = []
    for table_name in tables:
        # Check if table already exists in the schema
        tbl_check = await session.execute(
            text(
                "SELECT 1 FROM information_schema.tables "
                "WHERE table_schema = :schema AND table_name = :table"
            ),
            {"schema": schema_name, "table": table_name},
        )
        if tbl_check.scalar():
            continue  # table already exists, skip

        await session.execute(
            text(f'CREATE TABLE "{schema_name}"."{table_name}" (LIKE public."{table_name}" INCLUDING ALL)')
        )

        # Fix sequences: if public table has a serial/identity 'id' column,
        # create a dedicated sequence for the tenant schema
        id_default = await session.execute(
            text(
                "SELECT column_default FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = :table AND column_name = 'id'"
            ),
            {"table": table_name},
        )
        default_val = id_default.scalar()
        if default_val and "nextval" in str(default_val):
            seq_name = f"{table_name}_id_seq"
            await session.execute(
                text(f'CREATE SEQUENCE IF NOT EXISTS "{schema_name}"."{seq_name}"')
            )
            await session.execute(
                text(
                    f'ALTER TABLE "{schema_name}"."{table_name}" '
                    f"ALTER COLUMN id SET DEFAULT nextval('{schema_name}.{seq_name}'::regclass)"
                )
            )
            await session.execute(
                text(f"SELECT setval('{schema_name}.{seq_name}', 1, false)")
            )

        tables_created.append(table_name)

    # ── Seed reference data from public ──────────────────────────────────
    #
    # Run AFTER all CREATE TABLEs so FK targets exist (even though
    # `LIKE INCLUDING ALL` doesn't copy FK constraints — we still copy
    # parent rows before children to keep semantic referential integrity).
    tables_seeded: list[str] = []
    seed_set = set(seed_tables or [])
    # Preserve the caller's ``tables`` order so parents seed before children.
    for table_name in tables:
        if table_name not in seed_set:
            continue
        # Idempotency guard: skip when the tenant table already has rows.
        existing = await session.execute(
            text(f'SELECT 1 FROM "{schema_name}"."{table_name}" LIMIT 1')
        )
        if existing.scalar() is not None:
            continue

        # Copy every column — both schemas share the same definition because
        # of CREATE TABLE ... (LIKE public.<t> INCLUDING ALL), so a plain
        # INSERT ... SELECT * works.
        await session.execute(
            text(
                f'INSERT INTO "{schema_name}"."{table_name}" '
                f'SELECT * FROM public."{table_name}"'
            )
        )

        # Advance the tenant's id-sequence past the highest copied id so
        # the next INSERT (with default-generated id) doesn't collide.
        seq_check = await session.execute(
            text(
                "SELECT column_default FROM information_schema.columns "
                "WHERE table_schema = :schema AND table_name = :table "
                "AND column_name = 'id'"
            ),
            {"schema": schema_name, "table": table_name},
        )
        default_val = seq_check.scalar()
        if default_val and "nextval" in str(default_val):
            seq_name = f"{table_name}_id_seq"
            await session.execute(
                text(
                    f"SELECT setval('\"{schema_name}\".\"{seq_name}\"', "
                    f'COALESCE((SELECT MAX(id) FROM "{schema_name}"."{table_name}"), 1), true)'
                )
            )
        tables_seeded.append(table_name)

    await session.commit()

    return {
        "schema_name": schema_name,
        "tables_created": tables_created,
        "already_existed": already_existed,
        "tables_seeded": tables_seeded,
    }


# ── Pydantic models for the internal HTTP endpoint ────────────────────────


class ProvisionRequest(BaseModel):
    schema_name: str
    # Optional tenant kind — e.g. "vidhi", "sarvodaya", "agreeya", "sahu".
    # When the calling service has split its tables into per-tenant-type
    # groups (see ``tables_by_type`` on the factories), this selects which
    # group to provision. Omitted → the service's default table list is used
    # (backward compatible with callers that don't know about tenant types).
    tenant_type: str | None = None


class ProvisionResponse(BaseModel):
    schema_name: str
    tables_created: list[str]
    already_existed: bool
    tables_seeded: list[str] = []
    tenant_type: str | None = None


def _resolve_tables(
    default_tables: Sequence[str],
    tables_by_type: Mapping[str, Sequence[str]] | None,
    tenant_type: str | None,
) -> list[str]:
    """Pick the right table list for *tenant_type*.

    Falls back to *default_tables* when no type is specified or the type
    isn't in the per-type map — preserves backward compat for callers
    that don't pass ``tenant_type``.
    """
    if tenant_type and tables_by_type and tenant_type in tables_by_type:
        return list(tables_by_type[tenant_type])
    return list(default_tables)


# ── Router factory ────────────────────────────────────────────────────────


def create_provision_router(
    session_factory: async_sessionmaker[AsyncSession],
    tables: Sequence[str],
    seed_tables: Sequence[str] | None = None,
    tables_by_type: Mapping[str, Sequence[str]] | None = None,
    seed_tables_by_type: Mapping[str, Sequence[str]] | None = None,
) -> APIRouter:
    """Return an APIRouter with ``POST /internal/provision-tenant``.

    This endpoint is called by auth-service during tenant registration
    to create the schema and tables in this service's database.

    Parameters
    ----------
    session_factory:
        The service's SQLAlchemy ``async_sessionmaker``.
    tables:
        Default list of table names to clone from public schema. Used when
        the request omits ``tenant_type`` or the type has no entry in
        ``tables_by_type``.
    seed_tables:
        Default subset of ``tables`` whose rows should also be copied.
    tables_by_type:
        Per-tenant-type override: ``{"vidhi": [...], "sarvodaya": [...]}``.
        When the request's ``tenant_type`` matches a key here, that list
        is used instead of ``tables``. This is how a single service can
        host multiple tenant kinds without each tenant getting tables it
        doesn't use (e.g. a vidhi tenant doesn't need sarvodaya tables).
    seed_tables_by_type:
        Same idea for seed data — per-type override of ``seed_tables``.
    """
    router = APIRouter(prefix="/internal", tags=["Internal"])

    @router.post("/provision-tenant", response_model=ProvisionResponse)
    async def provision_tenant(payload: ProvisionRequest):
        """Create a tenant schema with cloned tables (internal endpoint)."""
        try:
            resolved_tables = _resolve_tables(
                tables, tables_by_type, payload.tenant_type
            )
            resolved_seed = _resolve_tables(
                seed_tables or [], seed_tables_by_type, payload.tenant_type
            )
            async with session_factory() as session:
                result = await provision_tenant_schema(
                    session=session,
                    schema_name=payload.schema_name,
                    tables=resolved_tables,
                    seed_tables=resolved_seed,
                )
            return ProvisionResponse(**result, tenant_type=payload.tenant_type)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(exc),
            ) from exc

    return router


# ── RabbitMQ event handler factory ────────────────────────────────────────


def create_tenant_event_handler(
    session_factory: async_sessionmaker[AsyncSession],
    tables: Sequence[str],
    service_name: str = "unknown",
    seed_tables: Sequence[str] | None = None,
    tables_by_type: Mapping[str, Sequence[str]] | None = None,
    seed_tables_by_type: Mapping[str, Sequence[str]] | None = None,
):
    """Return an async handler for ``tenant.schema_created`` events.

    The event body is expected to carry ``schema_name`` and may also carry
    ``tenant_type`` — when present and matched against ``tables_by_type``,
    only that type's tables are provisioned. Older publishers that don't
    set ``tenant_type`` get the default ``tables`` list (backward compat).
    """

    async def _handle_tenant_created(body: dict[str, Any]) -> None:
        schema_name = body.get("schema_name")
        if not schema_name:
            return  # ignore malformed events
        tenant_type = body.get("tenant_type")

        try:
            resolved_tables = _resolve_tables(tables, tables_by_type, tenant_type)
            resolved_seed = _resolve_tables(
                seed_tables or [], seed_tables_by_type, tenant_type
            )
            async with session_factory() as session:
                result = await provision_tenant_schema(
                    session=session,
                    schema_name=schema_name,
                    tables=resolved_tables,
                    seed_tables=resolved_seed,
                )
            if result["tables_created"] or result.get("tables_seeded"):
                # Logging import kept lazy to avoid circular deps
                from docforensic_common.config.settings import get_logger
                logger = get_logger(f"tenant.provision.{service_name}")
                logger.info(
                    "tenant schema provisioned via event",
                    schema_name=schema_name,
                    tenant_type=tenant_type,
                    tables=result["tables_created"],
                    seeded=result.get("tables_seeded", []),
                )
        except Exception:
            from docforensic_common.config.settings import get_logger
            logger = get_logger(f"tenant.provision.{service_name}")
            logger.exception("failed to provision tenant schema", schema_name=schema_name)

    return _handle_tenant_created
