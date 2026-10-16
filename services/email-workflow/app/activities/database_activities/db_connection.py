"""Database connection workflow activity.

Establishes the database every downstream ``db_*`` activity uses. Two modes,
mirroring ``s3_connection``:

* **Credentials** — ``connection_name``, ``host``, ``database``, ``username``,
  ``password`` (+ optional ``db_type``, ``port``, ``ssl_mode``,
  ``owner_email``). The credentials are verified with ``SELECT 1`` before
  anything is persisted; the password is stored Fernet-encrypted.
  A row with the same identity (owner + name + type + host + database) is
  reused and its credentials refreshed.
* **Saved** — only ``connection_id``: loads an existing connection.

The output exposes ``connection_id`` so the executor can inject it into
downstream ``db_*`` activities. The password is never returned.
"""

from __future__ import annotations

from typing import Any

from docforensic_common.security import encrypt
from sqlalchemy import select

from app.activities.base import BaseActivity, build_result
from app.activities.database_activities.utils import DbActivityError, load_connection
from app.clients import db_client
from app.db.session import SessionLocal
from app.models.db_connection import DbConnection

REQUIRED_FIELDS = ("connection_name", "host", "database", "username", "password")
DEFAULT_OWNER_EMAIL = "default@tdf.com"


class DbConnectionActivity(BaseActivity):
    """Create, verify or select a database connection."""

    activity_key = "db_connection"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        payload = {**config, **input_data}

        has_credentials = any(payload.get(f) for f in REQUIRED_FIELDS)
        if payload.get("connection_id") not in (None, "") and not has_credentials:
            return await self._use_saved(payload)

        missing = [f for f in REQUIRED_FIELDS if not payload.get(f)]
        if missing:
            return build_result(
                False,
                error=f"db_connection requires {', '.join(repr(m) for m in missing)}",
                activity_key=self.activity_key,
            )

        password = str(payload["password"])
        try:
            db_type = db_client.normalize_db_type(payload.get("db_type"))
            port = int(payload.get("port") or db_client.default_port(db_type))
        except (db_client.DbClientError, TypeError, ValueError) as exc:
            return build_result(False, error=str(exc), activity_key=self.activity_key)

        connection_name = str(payload["connection_name"]).strip()
        host = str(payload["host"]).strip()
        database = str(payload["database"]).strip()
        username = str(payload["username"]).strip()
        ssl_mode = str(payload.get("ssl_mode") or "").strip().lower() or None
        owner_email = str(payload.get("owner_email") or DEFAULT_OWNER_EMAIL).strip()

        if db_client.is_platform_database(host, port, database):
            return build_result(
                False,
                error="Access to the workflow platform database is not allowed",
                activity_key=self.activity_key,
            )

        encrypted_password = encrypt(password)
        probe = DbConnection(
            owner_email=owner_email,
            connection_name=connection_name,
            db_type=db_type,
            host=host,
            port=port,
            database=database,
            username=username,
            password_encrypted=encrypted_password,
            ssl_mode=ssl_mode,
        )

        # Verify the credentials before persisting anything.
        try:
            engine = db_client.create_engine_for(probe)
        except db_client.DbClientError as exc:
            return build_result(False, error=str(exc), activity_key=self.activity_key)
        try:
            server_version = await db_client.verify(engine)
        except Exception as exc:
            return build_result(
                False,
                error=f"Database login failed: {db_client.safe_error(exc, password)}",
                activity_key=self.activity_key,
            )
        finally:
            await engine.dispose()

        try:
            async with SessionLocal() as db:
                existing = await db.scalar(
                    select(DbConnection)
                    .where(
                        DbConnection.owner_email == owner_email,
                        DbConnection.connection_name == connection_name,
                        DbConnection.db_type == db_type,
                        DbConnection.host == host,
                        DbConnection.database == database,
                    )
                    .order_by(DbConnection.id.desc())
                )

                if existing is not None:
                    # Identity already matches — refresh the credentials.
                    existing.port = port
                    existing.username = username
                    existing.password_encrypted = encrypted_password
                    existing.ssl_mode = ssl_mode
                    connection = existing
                else:
                    connection = probe
                    db.add(connection)

                await db.commit()
                await db.refresh(connection)
        except Exception as exc:
            return build_result(
                False,
                error=f"Failed to store database connection: {db_client.safe_error(exc, password)}",
                activity_key=self.activity_key,
            )

        if existing is not None:
            await db_client.dispose_connection(connection.id)

        return build_result(
            True,
            data={
                **self._public_fields(connection),
                "server_version": server_version,
                "reused": existing is not None,
            },
            activity_key=self.activity_key,
        )

    async def _use_saved(self, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            connection = await load_connection(payload)
        except DbActivityError as exc:
            return build_result(False, error=str(exc), activity_key=self.activity_key)

        return build_result(
            True,
            data={**self._public_fields(connection), "reused": True},
            activity_key=self.activity_key,
        )

    @staticmethod
    def _public_fields(connection: DbConnection) -> dict[str, Any]:
        return {
            "connection_id": connection.id,
            "connection_name": connection.connection_name,
            "db_type": connection.db_type,
            "host": connection.host,
            "port": connection.port,
            "database": connection.database,
            "username": connection.username,
            "ssl_mode": connection.ssl_mode,
            "owner_email": connection.owner_email,
        }
