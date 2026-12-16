"""Consolidated AWS S3 Workflow Activities.

Contains all S3 activity classes and connection resolution helper in a single, clean file.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import uuid

from app.activities.base import BaseActivity, build_result
from app.activities.http_request import (
    MASK_PLACEHOLDER,
    _decrypt_secret_value,
    _is_masked_secret,
)
from app.activities.pdf_activities.utils import resolve_file_path
from app.clients.s3_client import (
    get_default_s3_client,
    get_s3_client,
    s3_copy_object,
    s3_create_presigned_url,
    s3_delete_object,
    s3_download,
    s3_get_object_metadata,
    s3_list_objects,
    s3_upload,
)
from app.config import Settings, logger
from app.db.session import SessionLocal
from app.models.s3 import S3Connection
from sqlalchemy import select
from app.services.uploaded_file_processor import (
    decode_base64_content,
    detect_extension_from_magic_bytes,
    ensure_file_extension,
    guess_content_type,
    guess_extension_from_mime,
    read_local_file,
    resolve_mime_type,
    sanitize_filename,
)
from docforensic_common.exceptions.http import BadRequestException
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


class S3Uploader:
    """S3 uploader service for S3-specific upload operations."""

    def __init__(
        self,
        s3_client: Any,
        bucket_name: str,
        region: str = "us-east-1",
        endpoint_url: str | None = None,
    ) -> None:
        self.s3_client = s3_client
        self.bucket_name = bucket_name
        self.region = region or "us-east-1"
        self.endpoint_url = endpoint_url

    def get_s3_url(self, object_key: str) -> str:
        """Generate virtual-hosted or custom S3 URL for an object key."""
        clean_key = object_key.lstrip("/")
        if self.endpoint_url:
            return f"{self.endpoint_url.rstrip('/')}/{self.bucket_name}/{clean_key}"
        return f"https://{self.bucket_name}.s3.amazonaws.com/{clean_key}"

    def upload_bytes(
        self,
        content: bytes,
        filename: str,
        object_key: str | None = None,
        content_type: str | None = None,
    ) -> dict[str, Any]:
        """Upload raw bytes to S3 and return file metadata and generated S3 URL."""
        if not content:
            raise BadRequestException(f"Cannot upload empty content for file '{filename}'")

        safe_name = sanitize_filename(filename) or "upload"
        safe_name = ensure_file_extension(safe_name, mime_type=content_type, content=content)
        mime = content_type or guess_content_type(safe_name)

        if not object_key:
            unique_prefix = f"workflows/{uuid.uuid4().hex[:12]}"
            object_key = f"{unique_prefix}/{safe_name}"
        else:
            object_key = str(object_key).strip()

        try:
            result = s3_upload(
                self.s3_client,
                bucket=self.bucket_name,
                object_key=object_key,
                content=content,
                content_type=mime,
            )
        except Exception as exc:
            logger.exception("S3 upload failed for %s", safe_name)
            raise BadRequestException(
                message="S3 upload failed",
                detail=f"Failed to upload file '{safe_name}' to S3: {exc}",
            ) from exc

        s3_url = self.get_s3_url(object_key)
        result["s3_url"] = s3_url
        result["url"] = s3_url
        result["content_type"] = mime
        result["filename"] = safe_name
        return result

    def upload_base64(
        self,
        base64_data: str,
        filename: str,
        object_key: str | None = None,
        content_type: str | None = None,
    ) -> dict[str, Any]:
        """Decode base64 data and upload bytes to S3."""
        if not filename or not isinstance(filename, str) or not filename.strip():
            raise BadRequestException(
                message="Missing filename",
                detail="Uploaded file item is missing a valid 'filename'",
            )

        raw_bytes, inferred_mime = decode_base64_content(base64_data, filename=filename)
        mime = content_type or inferred_mime or guess_content_type(filename)

        return self.upload_bytes(
            content=raw_bytes,
            filename=filename,
            object_key=object_key,
            content_type=mime,
        )

    def upload_file(
        self,
        file_path: str,
        object_key: str | None = None,
        content_type: str | None = None,
    ) -> dict[str, Any]:
        """Upload a local file from disk to S3."""
        content, safe_name, auto_mime = read_local_file(file_path)
        mime = content_type or auto_mime
        return self.upload_bytes(
            content=content,
            filename=safe_name,
            object_key=object_key,
            content_type=mime,
        )


async def get_s3_uploader_for_connection(connection_id: int) -> S3Uploader:
    """Instantiate an S3Uploader by resolving connection credentials."""
    connection, client, err = await resolve_s3_connection_and_client(connection_id)
    if err or connection is None or client is None:
        raise BadRequestException(
            message="Failed to resolve S3 connection",
            detail=f"S3 connection error: {err or 'Connection not found'}",
        )

    return S3Uploader(
        s3_client=client,
        bucket_name=connection.bucket_name,
        region=connection.region,
    )


def _extract_key(input_data: dict[str, Any], config: dict[str, Any], field: str = "object_key") -> str | None:
    """Helper to extract object key or fallback 'key' from input/config."""
    val = input_data.get(field) or config.get(field) or input_data.get("key") or config.get("key")
    if isinstance(val, dict):
        val = val.get("object_key") or val.get("key") or val.get("s3_uri")
    if val is not None and isinstance(val, str):
        val = val.strip()
        if val.startswith("s3://"):
            parts = val[5:].split("/", 1)
            val = parts[1] if len(parts) > 1 else ""
    return val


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
        payload = {**input_data, **config}

        bucket_name = payload.get("bucket_name")
        region = payload.get("region") or payload.get("region_name") or "us-east-1"
        raw_access_key_id = payload.get("access_key_id") or payload.get("aws_access_key_id")
        raw_secret_access_key = payload.get("secret_access_key") or payload.get("aws_secret_access_key")

        # Fallback to connection_id if provided without credentials
        connection_id = payload.get("connection_id")
        if connection_id is not None and not (bucket_name and raw_access_key_id and raw_secret_access_key):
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
        resolved_fields = {
            "bucket_name": bucket_name,
            "region": region,
            "access_key_id": raw_access_key_id,
            "secret_access_key": raw_secret_access_key,
        }
        missing = [f for f, val in resolved_fields.items() if not val]
        if missing:
            return build_result(
                False,
                error=f"s3_connection requires {', '.join(repr(m) for m in missing)}",
                activity_key=self.activity_key,
            )

        if _is_masked_secret(raw_access_key_id) or _is_masked_secret(raw_secret_access_key):
            return build_result(
                False,
                error=(
                    f"S3 credentials contain masked placeholder '{MASK_PLACEHOLDER}'. "
                    "Please provide valid access_key_id and secret_access_key."
                ),
                activity_key=self.activity_key,
            )

        try:
            access_key_id = _decrypt_secret_value(raw_access_key_id)
            secret_access_key = _decrypt_secret_value(raw_secret_access_key)
        except Exception as exc:
            return build_result(
                False,
                error=f"Failed to decrypt S3 credentials: {exc}",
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
        file_path = (
            input_data.get("file_path")
            or config.get("file_path")
            or input_data.get("file")
            or config.get("file")
            or input_data.get("filePath")
            or config.get("filePath")
            or input_data.get("source_file")
            or config.get("source_file")
            or input_data.get("path")
            or config.get("path")
            or input_data.get("output_file")
            or config.get("output_file")
            or input_data.get("document")
            or config.get("document")
        )
        base64_content = (
            input_data.get("base64")
            or config.get("base64")
            or input_data.get("base64_content")
            or config.get("base64_content")
            or input_data.get("base64_data")
            or config.get("base64_data")
            or input_data.get("content")
            or config.get("content")
        )
        filename = (
            input_data.get("filename")
            or config.get("filename")
            or input_data.get("file_name")
            or config.get("file_name")
        )
        object_key = _extract_key(input_data, config, "object_key")
        raw_bucket = input_data.get("bucket_name") or config.get("bucket_name")
        configured_bucket = str(raw_bucket).strip() if raw_bucket and str(raw_bucket).strip() else None
        content_type = input_data.get("content_type") or config.get("content_type")

        # Auto-discover file output from loop context or upstream completed nodes
        if not file_path and not base64_content and context:
            for loop_key in ("currentItem", "item", "current_item"):
                loop_val = context.get(loop_key)
                if isinstance(loop_val, dict):
                    cand = (
                        loop_val.get("storage_path")
                        or loop_val.get("file_path")
                        or loop_val.get("file")
                        or loop_val.get("filePath")
                        or loop_val.get("path")
                    )
                    if cand and isinstance(cand, str) and cand.strip():
                        file_path = cand.strip()
                        if not filename:
                            filename = loop_val.get("filename") or Path(file_path).name
                        logger.info(
                            "[S3_UPLOAD] auto-discovered file '%s' from %s",
                            file_path,
                            loop_key,
                        )
                        break

            if not file_path:
                for k, val in reversed(list(context.items())):
                    if k in ("variables", "workflow", "error", "__output") or not isinstance(val, dict):
                        continue
                    if not val.get("success"):
                        continue
                    data_val = val.get("data")
                    if isinstance(data_val, dict):
                        candidate = (
                            data_val.get("file")
                            or data_val.get("file_path")
                            or data_val.get("storage_path")
                            or data_val.get("filePath")
                            or data_val.get("output_file")
                            or data_val.get("output_path")
                            or data_val.get("dest_path")
                            or data_val.get("download_path")
                            or data_val.get("path")
                        )
                        if not candidate:
                            atts = data_val.get("attachments")
                            if isinstance(atts, list) and atts:
                                first = atts[0]
                                if isinstance(first, str):
                                    candidate = first
                                elif isinstance(first, dict):
                                    candidate = (
                                        first.get("dest_path")
                                        or first.get("file_path")
                                        or first.get("storage_path")
                                        or first.get("s3_uri")
                                        or (f"s3://{first['bucket']}/{first.get('object_key') or first.get('key')}" if first.get("bucket") and (first.get("object_key") or first.get("key")) else None)
                                    )
                                    if not filename:
                                        filename = first.get("filename") or first.get("file_name")
                        if not candidate and isinstance(data_val.get("messages"), list):
                            for msg in data_val["messages"]:
                                if isinstance(msg, dict):
                                    m_atts = msg.get("attachments")
                                    if isinstance(m_atts, list) and m_atts:
                                        first = m_atts[0]
                                        if isinstance(first, str):
                                            candidate = first
                                            break
                                        elif isinstance(first, dict):
                                            candidate = (
                                                first.get("dest_path")
                                                or first.get("file_path")
                                                or first.get("storage_path")
                                                or first.get("s3_uri")
                                                or (f"s3://{first['bucket']}/{first.get('object_key') or first.get('key')}" if first.get("bucket") and (first.get("object_key") or first.get("key")) else None)
                                            )
                                            if not filename:
                                                filename = first.get("filename") or first.get("file_name")
                                            break
                    if candidate and isinstance(candidate, str) and candidate.strip():
                        file_path = candidate.strip()
                        if not filename and isinstance(data_val, dict):
                            filename = data_val.get("filename") or Path(file_path).name
                        logger.info(
                            "[S3_UPLOAD] auto-discovered upstream file '%s' from node '%s'",
                            file_path,
                            k,
                        )
                        break

                    candidate_b64 = (
                        data_val.get("base64")
                        or data_val.get("base64_content")
                        or data_val.get("base64_data")
                    )
                    if candidate_b64 and isinstance(candidate_b64, str) and candidate_b64.strip():
                        base64_content = candidate_b64.strip()
                        if not filename:
                            filename = data_val.get("filename")
                        logger.info(
                            "[S3_UPLOAD] auto-discovered upstream base64 from node '%s'",
                            k,
                        )
                        break

        if isinstance(file_path, dict):
            if "base64" in file_path or "b64" in file_path or (isinstance(file_path.get("data"), str) and str(file_path.get("data")).startswith("data:")):
                base64_content = file_path.get("base64") or file_path.get("b64") or file_path.get("data")
                filename = filename or file_path.get("filename") or file_path.get("fileName") or file_path.get("file_name") or file_path.get("name")
                file_path = None
            else:
                for k in ("file_path", "path", "file", "local_path", "storage_path", "dest_path", "s3_uri", "filename", "name"):
                    if file_path.get(k):
                        file_path = file_path[k]
                        break

        # Auto-default object_key from filename or file_path if not explicitly provided
        if not object_key:
            if filename:
                object_key = str(filename).strip()
            elif file_path:
                object_key = Path(str(file_path)).name
            elif base64_content:
                object_key = f"upload_{uuid.uuid4().hex[:8]}"

        if object_key:
            object_key = str(object_key).strip()

        if not file_path and not base64_content:
            return build_result(False, error="Either 'file_path' or 'base64' is required for s3_upload", activity_key=self.activity_key)

        connection, s3, err = await resolve_s3_connection_and_client(connection_id)
        if err or connection is None or s3 is None:
            return build_result(False, error=err, activity_key=self.activity_key)

        bucket = configured_bucket or connection.bucket_name
        uploader = S3Uploader(s3_client=s3, bucket_name=bucket, region=connection.region)

        if base64_content:
            safe_filename = filename or (Path(str(object_key)).name if object_key else "upload")
            safe_filename = ensure_file_extension(safe_filename, mime_type=content_type)
            try:
                result = uploader.upload_base64(
                    base64_data=str(base64_content),
                    filename=safe_filename,
                    object_key=object_key,
                    content_type=content_type,
                )
                return build_result(True, data=result, activity_key=self.activity_key)
            except Exception as exc:
                if configured_bucket and configured_bucket != connection.bucket_name:
                    logger.warning(
                        "S3 upload failed for bucket '%s': %s. Retrying with connection bucket '%s'",
                        configured_bucket,
                        exc,
                        connection.bucket_name,
                    )
                    try:
                        fb_uploader = S3Uploader(s3_client=s3, bucket_name=connection.bucket_name, region=connection.region)
                        result = fb_uploader.upload_base64(
                            base64_data=str(base64_content),
                            filename=safe_filename,
                            object_key=object_key,
                            content_type=content_type,
                        )
                        return build_result(True, data=result, activity_key=self.activity_key)
                    except Exception:
                        pass
                return build_result(False, error=f"Failed to upload to S3: {exc}", activity_key=self.activity_key)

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

        try:
            result = uploader.upload_file(
                file_path=str(file_path),
                object_key=object_key,
                content_type=content_type,
            )
            return build_result(True, data=result, activity_key=self.activity_key)
        except Exception as exc:
            if configured_bucket and configured_bucket != connection.bucket_name:
                logger.warning(
                    "S3 upload failed for bucket '%s': %s. Retrying with connection bucket '%s'",
                    configured_bucket,
                    exc,
                    connection.bucket_name,
                )
                try:
                    fb_uploader = S3Uploader(s3_client=s3, bucket_name=connection.bucket_name, region=connection.region)
                    result = fb_uploader.upload_file(
                        file_path=str(file_path),
                        object_key=object_key,
                        content_type=content_type,
                    )
                    return build_result(True, data=result, activity_key=self.activity_key)
                except Exception:
                    pass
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

        # Dynamic S3 reference extraction (e.g. from s3_uri, file, or attachment dict)
        s3_uri = input_data.get("s3_uri") or config.get("s3_uri")
        file_arg = (
            input_data.get("file")
            or config.get("file")
            or input_data.get("attachment")
            or config.get("attachment")
        )
        if isinstance(file_arg, dict):
            if not object_key:
                object_key = file_arg.get("object_key") or file_arg.get("key")
            if not input_data.get("bucket") and not config.get("bucket"):
                raw_b = file_arg.get("bucket") or file_arg.get("bucket_name")
                if raw_b:
                    input_data["bucket"] = raw_b
            if not s3_uri and file_arg.get("s3_uri"):
                s3_uri = file_arg.get("s3_uri")

        if not object_key and isinstance(s3_uri, str) and s3_uri.strip().lower().startswith("s3://"):
            clean_uri = s3_uri.strip()
            uri_bucket, _, uri_key = clean_uri[5:].partition("/")
            if uri_bucket and not (input_data.get("bucket") or config.get("bucket")):
                input_data["bucket"] = uri_bucket
            if uri_key:
                object_key = uri_key

        # If object_key is still not provided, search context for upstream email receive attachments
        if not object_key and context:
            for nid, nval in reversed(list(context.items())):
                if isinstance(nval, dict):
                    nd = nval.get("data")
                    if isinstance(nd, dict) and isinstance(nd.get("messages"), list) and nd["messages"]:
                        first_msg = nd["messages"][0]
                        if isinstance(first_msg, dict):
                            att_list = first_msg.get("attachments") or []
                            excel_att = None
                            for att in att_list:
                                if isinstance(att, dict):
                                    fname = str(att.get("filename") or att.get("file_name") or "").lower()
                                    if fname.endswith((".xlsx", ".xls")) and att.get("object_key"):
                                        excel_att = att
                                        break
                            selected_att = excel_att or (att_list[0] if att_list and isinstance(att_list[0], dict) else None)
                            if selected_att and selected_att.get("object_key"):
                                object_key = selected_att["object_key"]
                                if not (input_data.get("bucket") or config.get("bucket")):
                                    input_data["bucket"] = selected_att.get("bucket")
                                break

        if not object_key:
            return build_result(False, error="'object_key' is required for s3_download", activity_key=self.activity_key)

        connection = None
        s3 = None
        if connection_id is not None:
            connection, s3, err = await resolve_s3_connection_and_client(connection_id)
            if err or connection is None or s3 is None:
                logger.warning("Could not resolve connection %s (%s), falling back to default S3 client", connection_id, err)
                try:
                    s3 = get_default_s3_client()
                except Exception as exc:
                    return build_result(False, error=f"Failed to initialize S3 client: {exc}", activity_key=self.activity_key)
        else:
            try:
                s3 = get_default_s3_client()
            except Exception as exc:
                return build_result(False, error=f"Failed to initialize default S3 client: {exc}", activity_key=self.activity_key)

        raw_bucket = (
            input_data.get("bucket_name")
            or config.get("bucket_name")
            or input_data.get("bucket")
            or config.get("bucket")
        )
        configured_bucket = str(raw_bucket).strip() if raw_bucket and str(raw_bucket).strip() else None
        bucket = (
            configured_bucket
            or (connection.bucket_name if connection else None)
            or Settings().s3_bucket_name.strip()
        )

        if not bucket:
            return build_result(False, error="S3 bucket is required for s3_download", activity_key=self.activity_key)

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
            base_dir = Path("/tmp/workflow_downloads") if Path("/tmp").is_dir() else (Path(tempfile.gettempdir()) / "workflow_downloads").resolve()
            base_dir.mkdir(parents=True, exist_ok=True)
            dest_path = str(base_dir / filename)

        try:
            result = s3_download(
                s3,
                bucket=bucket,
                object_key=object_key,
                dest_path=dest_path,
            )
            result["file_path"] = result["dest_path"]
            result["path"] = result["dest_path"]
            result["file"] = result["dest_path"]
            result["s3_uri"] = f"s3://{bucket}/{object_key}"
            return build_result(True, data=result, activity_key=self.activity_key)
        except Exception as exc:
            if connection and configured_bucket and configured_bucket != connection.bucket_name:
                logger.warning(
                    "S3 download failed for configured bucket '%s' (%s). Retrying with connection bucket '%s'",
                    configured_bucket,
                    exc,
                    connection.bucket_name,
                )
                try:
                    result = s3_download(
                        s3,
                        bucket=connection.bucket_name,
                        object_key=object_key,
                        dest_path=dest_path,
                    )
                    result["file_path"] = result["dest_path"]
                    result["path"] = result["dest_path"]
                    result["file"] = result["dest_path"]
                    result["s3_uri"] = f"s3://{connection.bucket_name}/{object_key}"
                    return build_result(True, data=result, activity_key=self.activity_key)
                except Exception as retry_exc:
                    return build_result(
                        False,
                        error=f"Failed to download from S3 (tried bucket '{configured_bucket}' and connection bucket '{connection.bucket_name}'): {retry_exc}",
                        activity_key=self.activity_key,
                    )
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

        raw_bucket = input_data.get("bucket_name") or config.get("bucket_name")
        configured_bucket = str(raw_bucket).strip() if raw_bucket and str(raw_bucket).strip() else None
        bucket = configured_bucket or connection.bucket_name

        try:
            items = s3_list_objects(
                s3,
                bucket=bucket,
                prefix=str(prefix).strip(),
                max_keys=int(max_keys),
            )
            return build_result(
                True,
                data={"bucket": bucket, "prefix": prefix, "objects": items, "count": len(items)},
                activity_key=self.activity_key,
            )
        except Exception as exc:
            if configured_bucket and configured_bucket != connection.bucket_name:
                try:
                    items = s3_list_objects(
                        s3,
                        bucket=connection.bucket_name,
                        prefix=str(prefix).strip(),
                        max_keys=int(max_keys),
                    )
                    return build_result(
                        True,
                        data={"bucket": connection.bucket_name, "prefix": prefix, "objects": items, "count": len(items)},
                        activity_key=self.activity_key,
                    )
                except Exception:
                    pass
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

        raw_bucket = input_data.get("bucket_name") or config.get("bucket_name")
        configured_bucket = str(raw_bucket).strip() if raw_bucket and str(raw_bucket).strip() else None
        bucket = configured_bucket or connection.bucket_name

        try:
            result = s3_delete_object(s3, bucket=bucket, object_key=object_key)
            return build_result(True, data=result, activity_key=self.activity_key)
        except Exception as exc:
            if configured_bucket and configured_bucket != connection.bucket_name:
                try:
                    result = s3_delete_object(s3, bucket=connection.bucket_name, object_key=object_key)
                    return build_result(True, data=result, activity_key=self.activity_key)
                except Exception:
                    pass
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

        response_content_type = input_data.get("response_content_type") or config.get("response_content_type")
        response_content_disposition = input_data.get("response_content_disposition") or config.get("response_content_disposition")

        raw_bucket = input_data.get("bucket_name") or config.get("bucket_name")
        configured_bucket = str(raw_bucket).strip() if raw_bucket and str(raw_bucket).strip() else None

        # Auto-discover object_key from upstream context if missing
        if not object_key and context:
            for k, val in reversed(list(context.items())):
                if not isinstance(val, dict) or not val.get("success"):
                    continue
                d = val.get("data")
                if isinstance(d, dict):
                    cand = d.get("object_key") or d.get("key")
                    if cand:
                        object_key = str(cand).strip()
                        if not configured_bucket and d.get("bucket"):
                            configured_bucket = str(d["bucket"]).strip()
                        break
                    if d.get("s3_uri") and str(d["s3_uri"]).startswith("s3://"):
                        parts = str(d["s3_uri"])[5:].split("/", 1)
                        if not configured_bucket and parts[0]:
                            configured_bucket = parts[0]
                        object_key = parts[1] if len(parts) > 1 else ""
                        break

        if not object_key:
            return build_result(False, error="'object_key' is required for s3_create_presigned_url", activity_key=self.activity_key)

        connection, s3, err = await resolve_s3_connection_and_client(connection_id)
        if err or connection is None or s3 is None:
            return build_result(False, error=err, activity_key=self.activity_key)

        raw_bucket = input_data.get("bucket_name") or config.get("bucket_name")
        configured_bucket = str(raw_bucket).strip() if raw_bucket and str(raw_bucket).strip() else None
        bucket = configured_bucket or connection.bucket_name

        try:
            url = s3_create_presigned_url(
                s3,
                bucket=bucket,
                object_key=object_key,
                client_method=client_method,
                expires_in=int(expires_in),
                response_content_type=response_content_type,
                response_content_disposition=response_content_disposition,
            )
            return build_result(
                True,
                data={
                    "bucket": bucket,
                    "object_key": object_key,
                    "presigned_url": url,
                    "expires_in": int(expires_in),
                    "client_method": client_method,
                    "response_content_type": response_content_type,
                    "response_content_disposition": response_content_disposition,
                },
                activity_key=self.activity_key,
            )
        except Exception as exc:
            if configured_bucket and configured_bucket != connection.bucket_name:
                try:
                    url = s3_create_presigned_url(
                        s3,
                        bucket=connection.bucket_name,
                        object_key=object_key,
                        client_method=client_method,
                        expires_in=int(expires_in),
                        response_content_type=response_content_type,
                        response_content_disposition=response_content_disposition,
                    )
                    return build_result(
                        True,
                        data={
                            "bucket": connection.bucket_name,
                            "object_key": object_key,
                            "presigned_url": url,
                            "expires_in": int(expires_in),
                            "client_method": client_method,
                            "response_content_type": response_content_type,
                            "response_content_disposition": response_content_disposition,
                        },
                        activity_key=self.activity_key,
                    )
                except Exception:
                    pass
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

        raw_bucket = input_data.get("bucket_name") or config.get("bucket_name")
        configured_bucket = str(raw_bucket).strip() if raw_bucket and str(raw_bucket).strip() else None
        bucket = configured_bucket or connection.bucket_name

        try:
            metadata = s3_get_object_metadata(s3, bucket=bucket, object_key=object_key)
            return build_result(True, data=metadata, activity_key=self.activity_key)
        except Exception as exc:
            if configured_bucket and configured_bucket != connection.bucket_name:
                try:
                    metadata = s3_get_object_metadata(s3, bucket=connection.bucket_name, object_key=object_key)
                    return build_result(True, data=metadata, activity_key=self.activity_key)
                except Exception:
                    pass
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
                source_bucket=str(source_bucket_name).strip(),
                source_key=str(source_object_key).strip(),
                dest_bucket=str(destination_bucket_name).strip(),
                dest_key=str(destination_object_key).strip(),
            )
            return build_result(True, data=result, activity_key=self.activity_key)
        except Exception as exc:
            return build_result(False, error=f"Failed to copy S3 object: {exc}", activity_key=self.activity_key)
