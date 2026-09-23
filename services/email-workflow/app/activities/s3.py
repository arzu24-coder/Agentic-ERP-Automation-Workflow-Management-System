"""Consolidated AWS S3 Workflow Activities.

Contains all S3 activity classes and connection resolution helper in a single, clean file.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from app.activities.base import BaseActivity, build_result
from app.activities.pdf_activities.utils import resolve_file_path
from app.clients.s3_client import (
    get_s3_client,
    s3_copy_object,
    s3_create_presigned_url,
    s3_delete_object,
    s3_download,
    s3_get_object_metadata,
    s3_list_objects,
    s3_upload,
)
from sqlalchemy import select

from app.db.session import SessionLocal
from app.models.s3 import S3Connection
from docforensic_common.security.crypto import decrypt, encrypt


# ---------------------------------------------------------------------------
# Helper: Resolve connection and boto3 client
# ---------------------------------------------------------------------------
async def resolve_s3_connection_and_client(
    connection_id: Any,
) -> tuple[S3Connection | None, Any | None, str | None]:
    """Resolve an S3 connection and instantiate an authenticated boto3 S3 client."""
    if connection_id is None:
        return None, None, "'connection_id' is required for S3 activities"

    try:
        conn_id_int = int(connection_id)
    except (TypeError, ValueError):
        return None, None, "'connection_id' must be a valid integer"

    async with SessionLocal() as db:
        connection = await db.get(S3Connection, conn_id_int)

    if connection is None:
        return None, None, f"S3 connection {conn_id_int!r} not found"

    try:
        access_key = decrypt(connection.access_key_id_encrypted)
        secret_key = decrypt(connection.secret_access_key_encrypted)
        client = get_s3_client(
            region=connection.region,
            access_key_id=access_key,
            secret_access_key=secret_key,
        )
        return connection, client, None
    except Exception as exc:
        return None, None, f"Failed to initialize S3 client: {exc}"


def _extract_key(input_data: dict[str, Any], config: dict[str, Any], field: str = "object_key") -> str | None:
    """Helper to extract object key or fallback 'key' from input/config."""
    return input_data.get(field) or config.get(field) or input_data.get("key") or config.get("key")


# ---------------------------------------------------------------------------
# 1. S3 Connection Activity
# ---------------------------------------------------------------------------
class S3ConnectionActivity(BaseActivity):
    """Creates, verifies or selects an AWS S3 connection."""

    activity_key = "s3_connection"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        payload = {**config, **input_data}

        bucket_name = payload.get("bucket_name")
        region = payload.get("region") or "us-east-1"
        access_key_id = payload.get("access_key_id")
        secret_access_key = payload.get("secret_access_key")

        # Fallback to connection_id if provided without credentials
        connection_id = payload.get("connection_id")
        if connection_id is not None and not (bucket_name and access_key_id and secret_access_key):
            try:
                conn_id_int = int(connection_id)
            except (TypeError, ValueError):
                return build_result(False, error="'connection_id' must be a valid integer", activity_key=self.activity_key)

            async with SessionLocal() as db:
                connection = await db.get(S3Connection, conn_id_int)

            if connection is None:
                return build_result(False, error=f"S3 connection {conn_id_int!r} not found", activity_key=self.activity_key)

            return build_result(
                True,
                data={
                    "connection_id": connection.id,
                    "bucket_name": connection.bucket_name,
                    "region": connection.region,
                },
                activity_key=self.activity_key,
            )

        # Validate the 4 required credential fields
        missing = [
            f for f in ("bucket_name", "region", "access_key_id", "secret_access_key")
            if not payload.get(f)
        ]
        if missing:
            return build_result(
                False,
                error=f"s3_connection requires {', '.join(repr(m) for m in missing)}",
                activity_key=self.activity_key,
            )

        clean_bucket = str(bucket_name).strip()
        clean_region = str(region).strip()
        clean_access_key = str(access_key_id).strip()
        clean_secret_key = str(secret_access_key).strip()

        encrypted_access_key = encrypt(clean_access_key)
        encrypted_secret_key = encrypt(clean_secret_key)

        async with SessionLocal() as db:
            existing = await db.scalar(
                select(S3Connection)
                .where(
                    S3Connection.bucket_name == clean_bucket,
                    S3Connection.region == clean_region,
                )
                .order_by(S3Connection.id.desc())
            )

            if existing is not None:
                existing.access_key_id_encrypted = encrypted_access_key
                existing.secret_access_key_encrypted = encrypted_secret_key
                connection = existing
            else:
                connection = S3Connection(
                    bucket_name=clean_bucket,
                    region=clean_region,
                    access_key_id_encrypted=encrypted_access_key,
                    secret_access_key_encrypted=encrypted_secret_key,
                )
                db.add(connection)

            await db.commit()
            await db.refresh(connection)

        return build_result(
            True,
            data={
                "connection_id": connection.id,
                "bucket_name": connection.bucket_name,
                "region": connection.region,
            },
            activity_key=self.activity_key,
        )


# ---------------------------------------------------------------------------
# 2. S3 Upload Activity
# ---------------------------------------------------------------------------
class S3UploadActivity(BaseActivity):
    """Upload a file to an AWS S3 bucket."""

    activity_key = "s3_upload"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        connection_id = config.get("connection_id") or input_data.get("connection_id")
        file_path = input_data.get("file_path") or config.get("file_path")
        object_key = _extract_key(input_data, config, "object_key")
        bucket_name = input_data.get("bucket_name") or config.get("bucket_name")
        content_type = input_data.get("content_type") or config.get("content_type")

        if not file_path:
            return build_result(False, error="'file_path' is required for s3_upload", activity_key=self.activity_key)
        if not object_key:
            return build_result(False, error="'object_key' is required for s3_upload", activity_key=self.activity_key)

        resolved_file = resolve_file_path(file_path)
        if resolved_file and resolved_file.is_file():
            file_path = str(resolved_file)
        elif not os.path.exists(str(file_path)):
            normalized = str(file_path).replace("\\", "/")
            if "email-workflow/" in normalized:
                rel = normalized.split("email-workflow/", 1)[1]
                cand = Path("/app") / rel
                if cand.is_file():
                    file_path = str(cand)

        if not os.path.isfile(str(file_path)):
            safe_name = Path(str(file_path)).name if file_path else "unknown"
            return build_result(False, error=f"Input file not found: {safe_name}", activity_key=self.activity_key)

        connection, s3, err = await resolve_s3_connection_and_client(connection_id)
        if err or connection is None or s3 is None:
            return build_result(False, error=err, activity_key=self.activity_key)

        bucket = bucket_name or connection.bucket_name

        try:
            result = s3_upload(
                s3,
                bucket=bucket,
                object_key=object_key,
                file_path=str(file_path),
                content_type=content_type,
            )
            return build_result(True, data=result, activity_key=self.activity_key)
        except Exception as exc:
            return build_result(False, error=f"Failed to upload to S3: {exc}", activity_key=self.activity_key)


# ---------------------------------------------------------------------------
# 3. S3 Download Activity
# ---------------------------------------------------------------------------
class S3DownloadActivity(BaseActivity):
    """Download an object from an AWS S3 bucket to local storage."""

    activity_key = "s3_download"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        connection_id = config.get("connection_id") or input_data.get("connection_id")
        object_key = _extract_key(input_data, config, "object_key")
        dest_path = input_data.get("dest_path") or config.get("dest_path")

        if not object_key:
            return build_result(False, error="'object_key' is required for s3_download", activity_key=self.activity_key)

        connection, s3, err = await resolve_s3_connection_and_client(connection_id)
        if err or connection is None or s3 is None:
            return build_result(False, error=err, activity_key=self.activity_key)

        bucket = input_data.get("bucket_name") or config.get("bucket_name") or connection.bucket_name

        if dest_path:
            dest_str = str(dest_path).strip()
            normalized = dest_str.replace("\\", "/")
            if "email-workflow/" in normalized:
                rel = normalized.split("email-workflow/", 1)[1]
                dest_path = str(Path("/app") / rel) if Path("/app").is_dir() else str(Path(rel).resolve())
            elif not os.path.isabs(dest_str):
                base_dir = Path("/app") if Path("/app").is_dir() else Path.cwd()
                dest_path = str(base_dir / dest_str)
        else:
            filename = os.path.basename(object_key) or "s3_downloaded_file"
            base_dir = Path("/app/downloads") if Path("/app/downloads").is_dir() else Path("downloads").resolve()
            dest_path = str(base_dir / filename)

        try:
            result = s3_download(
                s3,
                bucket=bucket,
                object_key=object_key,
                dest_path=dest_path,
            )
            return build_result(True, data=result, activity_key=self.activity_key)
        except Exception as exc:
            return build_result(False, error=f"Failed to download from S3: {exc}", activity_key=self.activity_key)


# ---------------------------------------------------------------------------
# 4. S3 List Objects Activity
# ---------------------------------------------------------------------------
class S3ListObjectsActivity(BaseActivity):
    """List objects in an AWS S3 bucket."""

    activity_key = "s3_list_objects"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        connection_id = config.get("connection_id") or input_data.get("connection_id")
        prefix = input_data.get("prefix") or config.get("prefix") or ""
        max_keys = input_data.get("max_keys") or config.get("max_keys") or 100

        connection, s3, err = await resolve_s3_connection_and_client(connection_id)
        if err or connection is None or s3 is None:
            return build_result(False, error=err, activity_key=self.activity_key)

        bucket = input_data.get("bucket_name") or config.get("bucket_name") or connection.bucket_name

        try:
            items = s3_list_objects(
                s3,
                bucket=bucket,
                prefix=prefix,
                max_keys=int(max_keys),
            )
            return build_result(
                True,
                data={"bucket": bucket, "prefix": prefix, "objects": items, "count": len(items)},
                activity_key=self.activity_key,
            )
        except Exception as exc:
            return build_result(False, error=f"Failed to list S3 objects: {exc}", activity_key=self.activity_key)


# ---------------------------------------------------------------------------
# 5. S3 Delete Object Activity
# ---------------------------------------------------------------------------
class S3DeleteObjectActivity(BaseActivity):
    """Delete an object from an AWS S3 bucket."""

    activity_key = "s3_delete_object"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        connection_id = config.get("connection_id") or input_data.get("connection_id")
        object_key = _extract_key(input_data, config, "object_key")

        if not object_key:
            return build_result(False, error="'object_key' is required for s3_delete_object", activity_key=self.activity_key)

        connection, s3, err = await resolve_s3_connection_and_client(connection_id)
        if err or connection is None or s3 is None:
            return build_result(False, error=err, activity_key=self.activity_key)

        bucket = input_data.get("bucket_name") or config.get("bucket_name") or connection.bucket_name

        try:
            result = s3_delete_object(s3, bucket=bucket, object_key=object_key)
            return build_result(True, data=result, activity_key=self.activity_key)
        except Exception as exc:
            return build_result(False, error=f"Failed to delete S3 object: {exc}", activity_key=self.activity_key)


# ---------------------------------------------------------------------------
# 6. S3 Create Presigned URL Activity
# ---------------------------------------------------------------------------
class S3PresignedUrlActivity(BaseActivity):
    """Generate a presigned S3 download/upload URL."""

    activity_key = "s3_create_presigned_url"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        connection_id = config.get("connection_id") or input_data.get("connection_id")
        object_key = _extract_key(input_data, config, "object_key")
        client_method = input_data.get("client_method") or config.get("client_method") or "get_object"
        expires_in = input_data.get("expires_in") or config.get("expires_in") or 3600

        if not object_key:
            return build_result(False, error="'object_key' is required for s3_create_presigned_url", activity_key=self.activity_key)

        connection, s3, err = await resolve_s3_connection_and_client(connection_id)
        if err or connection is None or s3 is None:
            return build_result(False, error=err, activity_key=self.activity_key)

        bucket = input_data.get("bucket_name") or config.get("bucket_name") or connection.bucket_name

        try:
            url = s3_create_presigned_url(
                s3,
                bucket=bucket,
                object_key=object_key,
                client_method=client_method,
                expires_in=int(expires_in),
            )
            return build_result(
                True,
                data={
                    "bucket": bucket,
                    "object_key": object_key,
                    "presigned_url": url,
                    "expires_in": int(expires_in),
                    "client_method": client_method,
                },
                activity_key=self.activity_key,
            )
        except Exception as exc:
            return build_result(False, error=f"Failed to generate presigned S3 URL: {exc}", activity_key=self.activity_key)


# ---------------------------------------------------------------------------
# 7. S3 Get Object Metadata Activity
# ---------------------------------------------------------------------------
class S3GetObjectActivity(BaseActivity):
    """Retrieve metadata/attributes of an S3 object."""

    activity_key = "s3_get_object"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        connection_id = config.get("connection_id") or input_data.get("connection_id")
        object_key = _extract_key(input_data, config, "object_key")

        if not object_key:
            return build_result(False, error="'object_key' is required for s3_get_object", activity_key=self.activity_key)

        connection, s3, err = await resolve_s3_connection_and_client(connection_id)
        if err or connection is None or s3 is None:
            return build_result(False, error=err, activity_key=self.activity_key)

        bucket = input_data.get("bucket_name") or config.get("bucket_name") or connection.bucket_name

        try:
            metadata = s3_get_object_metadata(s3, bucket=bucket, object_key=object_key)
            return build_result(True, data=metadata, activity_key=self.activity_key)
        except Exception as exc:
            return build_result(False, error=f"Failed to get S3 object metadata: {exc}", activity_key=self.activity_key)


# ---------------------------------------------------------------------------
# 8. S3 Copy Object Activity
# ---------------------------------------------------------------------------
class S3CopyObjectActivity(BaseActivity):
    """Copy an object between S3 locations."""

    activity_key = "s3_copy_object"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        connection_id = config.get("connection_id") or input_data.get("connection_id")
        source_object_key = (
            input_data.get("source_object_key")
            or config.get("source_object_key")
            or input_data.get("source_key")
            or config.get("source_key")
            or input_data.get("key")
        )
        destination_object_key = (
            input_data.get("destination_object_key")
            or config.get("destination_object_key")
            or input_data.get("dest_key")
            or config.get("dest_key")
        )

        if not source_object_key:
            return build_result(False, error="'source_object_key' is required for s3_copy_object", activity_key=self.activity_key)
        if not destination_object_key:
            return build_result(False, error="'destination_object_key' is required for s3_copy_object", activity_key=self.activity_key)

        connection, s3, err = await resolve_s3_connection_and_client(connection_id)
        if err or connection is None or s3 is None:
            return build_result(False, error=err, activity_key=self.activity_key)

        source_bucket_name = (
            input_data.get("source_bucket_name")
            or config.get("source_bucket_name")
            or input_data.get("source_bucket")
            or config.get("source_bucket")
            or config.get("bucket_name")
            or input_data.get("bucket_name")
            or (connection.bucket_name if connection else None)
        )
        destination_bucket_name = (
            input_data.get("destination_bucket_name")
            or config.get("destination_bucket_name")
            or input_data.get("dest_bucket")
            or config.get("dest_bucket")
            or config.get("bucket_name")
            or input_data.get("bucket_name")
            or (connection.bucket_name if connection else None)
        )

        try:
            result = s3_copy_object(
                s3,
                source_bucket=source_bucket_name,
                source_key=source_object_key,
                dest_bucket=destination_bucket_name,
                dest_key=destination_object_key,
            )
            return build_result(True, data=result, activity_key=self.activity_key)
        except Exception as exc:
            return build_result(False, error=f"Failed to copy S3 object: {exc}", activity_key=self.activity_key)
