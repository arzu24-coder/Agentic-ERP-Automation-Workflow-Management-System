"""Consolidated AWS S3 Workflow Activities.

Contains all S3 activity classes and connection resolution helper in a single, clean file.
"""

from __future__ import annotations

from typing import Any

from app.activities.base import BaseActivity, build_result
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
from app.db.session import SessionLocal
from app.models.s3 import S3Connection
from sqlalchemy import select

from docforensic_common.security import decrypt, encrypt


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
    """Select and validate an existing stored S3 connection, or create/store from credential fields."""

    activity_key = "s3_connection"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        payload = {**config, **input_data}
        connection_id = payload.get("connection_id")

        if connection_id is not None:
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

        # Support direct credentials: AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY, AWS_REGION, S3_BUCKET_NAME
        access_key_id = payload.get("AWS_ACCESS_KEY_ID") or payload.get("access_key_id")
        secret_access_key = payload.get("AWS_SECRET_ACCESS_KEY") or payload.get("secret_access_key")
        bucket_name = payload.get("S3_BUCKET_NAME") or payload.get("bucket_name")
        region = payload.get("AWS_REGION") or payload.get("region") or "us-east-1"

        if not access_key_id or not secret_access_key:
            return build_result(
                False,
                error="Either 'connection_id' or ('AWS_ACCESS_KEY_ID' and 'AWS_SECRET_ACCESS_KEY') is required for s3_connection",
                activity_key=self.activity_key,
            )

        if not bucket_name:
            return build_result(
                False,
                error="'S3_BUCKET_NAME' (or 'bucket_name') is required for s3_connection",
                activity_key=self.activity_key,
            )

        try:
            get_s3_client(
                region=region,
                access_key_id=str(access_key_id).strip(),
                secret_access_key=str(secret_access_key).strip(),
            )
        except Exception as exc:
            return build_result(
                False,
                error=f"Failed to initialize S3 client: {exc}",
                activity_key=self.activity_key,
            )

        async with SessionLocal() as db:
            result = await db.execute(
                select(S3Connection).where(
                    S3Connection.bucket_name == bucket_name,
                    S3Connection.region == region,
                )
            )
            connection = result.scalars().first()

            if connection is None:
                connection = S3Connection(
                    bucket_name=bucket_name,
                    region=region,
                    access_key_id_encrypted=encrypt(str(access_key_id).strip()),
                    secret_access_key_encrypted=encrypt(str(secret_access_key).strip()),
                )
                db.add(connection)
                await db.commit()
                await db.refresh(connection)
            else:
                connection.access_key_id_encrypted = encrypt(str(access_key_id).strip())
                connection.secret_access_key_encrypted = encrypt(str(secret_access_key).strip())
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
    """Upload a file or raw content to an AWS S3 bucket."""

    activity_key = "s3_upload"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        connection_id = config.get("connection_id") or input_data.get("connection_id")
        object_key = _extract_key(input_data, config, "object_key")
        file_path = input_data.get("file_path") or config.get("file_path")
        content = input_data.get("content") or config.get("content")
        content_type = input_data.get("content_type") or config.get("content_type")

        if not object_key:
            return build_result(False, error="'object_key' is required for s3_upload", activity_key=self.activity_key)
        if not file_path and content is None:
            return build_result(False, error="Either 'file_path' or 'content' is required for s3_upload", activity_key=self.activity_key)

        connection, s3, err = await resolve_s3_connection_and_client(connection_id)
        if err or connection is None or s3 is None:
            return build_result(False, error=err, activity_key=self.activity_key)

        bucket = input_data.get("bucket_name") or config.get("bucket_name") or connection.bucket_name

        try:
            result = s3_upload(
                s3,
                bucket=bucket,
                object_key=object_key,
                file_path=file_path,
                content=content,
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
        source_key = input_data.get("source_key") or config.get("source_key") or input_data.get("key")
        dest_key = input_data.get("dest_key") or config.get("dest_key")

        if not source_key or not dest_key:
            return build_result(False, error="'source_key' and 'dest_key' are required for s3_copy_object", activity_key=self.activity_key)

        connection, s3, err = await resolve_s3_connection_and_client(connection_id)
        if err or connection is None or s3 is None:
            return build_result(False, error=err, activity_key=self.activity_key)

        source_bucket = input_data.get("source_bucket") or config.get("source_bucket") or connection.bucket_name
        dest_bucket = input_data.get("dest_bucket") or config.get("dest_bucket") or connection.bucket_name

        try:
            result = s3_copy_object(
                s3,
                source_bucket=source_bucket,
                source_key=source_key,
                dest_bucket=dest_bucket,
                dest_key=dest_key,
            )
            return build_result(True, data=result, activity_key=self.activity_key)
        except Exception as exc:
            return build_result(False, error=f"Failed to copy S3 object: {exc}", activity_key=self.activity_key)
