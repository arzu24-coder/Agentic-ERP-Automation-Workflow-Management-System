"""AWS S3 client and operations helper."""

from __future__ import annotations

import mimetypes
import os
from pathlib import Path
import tempfile
from typing import Any

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError, BotoCoreError

from app.config import logger, settings
from app.services.uploaded_file_processor import (
    detect_extension_from_magic_bytes,
    ensure_file_extension,
    guess_content_type,
    guess_extension_from_mime,
    resolve_mime_type,
)


def get_s3_client(
    region: str,
    access_key_id: str,
    secret_access_key: str,
    endpoint_url: str | None = None,
):
    """Instantiate a boto3 S3 client with standard retry configurations."""
    client_config = Config(
        retries={"max_attempts": 3, "mode": "standard"},
        connect_timeout=10,
        read_timeout=30,
    )
    return boto3.client(
        "s3",
        region_name=region or "us-east-1",
        aws_access_key_id=access_key_id,
        aws_secret_access_key=secret_access_key,
        endpoint_url=endpoint_url or None,
        config=client_config,
    )

def get_default_s3_client():
    """
    Create an S3 client using backend AWS credentials.

    No S3 connection ID or database lookup is required.
    """
    client_config = Config(
        retries={"max_attempts": 3, "mode": "standard"},
        connect_timeout=10,
        read_timeout=30,
    )

    kwargs = {
        "service_name": "s3",
        "region_name": settings.aws_region,
        "config": client_config,
    }

    # Use explicit credentials if configured.
    # Otherwise boto3 uses its default credential chain.
    if settings.aws_access_key_id and settings.aws_secret_access_key:
        kwargs["aws_access_key_id"] = settings.aws_access_key_id
        kwargs["aws_secret_access_key"] = settings.aws_secret_access_key

    return boto3.client(**kwargs)


def test_s3_connection(
    bucket_name: str,
    region: str,
    access_key_id: str,
    secret_access_key: str,
    endpoint_url: str | None = None,
) -> tuple[bool, str]:
    """Test S3 credentials and bucket accessibility.

    Returns (True, "Connection successful") or (False, error_message).
    """
    try:
        s3 = get_s3_client(
            region=region,
            access_key_id=access_key_id,
            secret_access_key=secret_access_key,
            endpoint_url=endpoint_url,
        )
        # Check bucket existence and permission
        s3.head_bucket(Bucket=bucket_name)
        return True, f"Successfully connected to bucket '{bucket_name}' in region '{region}'."
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code", "Unknown")
        msg = exc.response.get("Error", {}).get("Message", str(exc))
        logger.warning("S3 test connection failed", error_code=code, error_message=msg)
        return False, f"AWS S3 Error [{code}]: {msg}"
    except Exception as exc:
        logger.warning("S3 connection test failed with unexpected error", error=str(exc))
        return False, f"Failed to connect to S3: {exc}"


def s3_upload(
    s3_client,
    bucket: str,
    object_key: str,
    *,
    file_path: str | None = None,
    content: bytes | str | None = None,
    content_type: str | None = None,
    extra_args: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Upload a file or in-memory content to S3."""
    clean_bucket = str(bucket).strip()
    clean_key = str(object_key).strip()
    extra = dict(extra_args or {})
    extra.setdefault("Metadata", {})

    has_ext = bool(Path(clean_key).suffix and len(Path(clean_key).suffix) > 1)

    if file_path:
        if not os.path.exists(file_path):
            raise FileNotFoundError(f"Local file not found: {file_path}")
        size_bytes = os.path.getsize(file_path)
        src_name = Path(file_path).name

        if not has_ext and not clean_key.endswith("/"):
            clean_key = ensure_file_extension(clean_key, mime_type=content_type, content=None)
            if not Path(clean_key).suffix and Path(file_path).suffix:
                clean_key = f"{clean_key}{Path(file_path).suffix}"

        if not content_type:
            content_type = guess_content_type(file_path)

        extra["Metadata"]["original-filename"] = src_name
        if content_type:
            extra.setdefault("ContentType", content_type)

        s3_client.upload_file(
            Filename=file_path,
            Bucket=clean_bucket,
            Key=clean_key,
            ExtraArgs=extra if extra else None,
        )
    elif content is not None:
        raw_bytes = content.encode("utf-8") if isinstance(content, str) else content
        size_bytes = len(raw_bytes)

        if not has_ext and not clean_key.endswith("/"):
            clean_key = ensure_file_extension(clean_key, mime_type=content_type, content=raw_bytes)

        if not content_type:
            content_type = resolve_mime_type(clean_key, raw_bytes)

        put_kwargs: dict[str, Any] = {
            "Bucket": clean_bucket,
            "Key": clean_key,
            "Body": raw_bytes,
        }
        if content_type:
            put_kwargs["ContentType"] = content_type
        if extra.get("Metadata"):
            put_kwargs["Metadata"] = extra["Metadata"]
        s3_client.put_object(**put_kwargs)
    else:
        raise ValueError("Either 'file_path' or 'content' must be provided for S3 upload.")

    return {
        "bucket": clean_bucket,
        "object_key": clean_key,
        "filename": Path(clean_key).name,
        "content_type": content_type,
        "s3_uri": f"s3://{clean_bucket}/{clean_key}",
        "size_bytes": size_bytes,
    }


def s3_download(
    s3_client,
    bucket: str,
    object_key: str,
    *,
    dest_path: str | None = None,
) -> dict[str, Any]:
    """Download an S3 object to a local destination file path."""
    clean_bucket = str(bucket).strip()
    raw_key = str(object_key)
    clean_key = raw_key.strip()

    candidates = [raw_key]
    if clean_key != raw_key:
        candidates.append(clean_key)
    candidates.append(clean_key + " ")

    head = None
    actual_key = raw_key
    last_err = None
    for cand in candidates:
        try:
            head = s3_client.head_object(Bucket=clean_bucket, Key=cand)
            actual_key = cand
            break
        except (ClientError, BotoCoreError) as exc:
            last_err = exc
            continue

    if head is None and not Path(clean_key).suffix:
        for common_ext in (".pdf", ".png", ".jpg", ".jpeg", ".csv", ".json", ".xlsx", ".docx", ".txt", ".zip"):
            try:
                head = s3_client.head_object(Bucket=clean_bucket, Key=f"{clean_key}{common_ext}")
                actual_key = f"{clean_key}{common_ext}"
                break
            except (ClientError, BotoCoreError):
                continue

    if head is None:
        if last_err is not None:
            raise last_err
        raise FileNotFoundError(f"Object '{object_key}' not found in bucket '{clean_bucket}'")

    content_type = head.get("ContentType")
    metadata = head.get("Metadata", {}) or {}
    orig_name = (
        metadata.get("original-filename")
        or metadata.get("original_filename")
        or metadata.get("filename")
    )

    if not dest_path:
        base_name = orig_name or os.path.basename(actual_key.strip()) or "s3_downloaded_file"
        dest_dir = tempfile.gettempdir()
        dest_path = os.path.join(dest_dir, base_name)
    elif os.path.isdir(dest_path) or str(dest_path).endswith(("/", "\\")):
        base_name = orig_name or os.path.basename(actual_key.strip()) or "s3_downloaded_file"
        dest_path = os.path.join(dest_path, base_name)

    dest_dir = os.path.dirname(os.path.abspath(dest_path))
    if dest_dir:
        os.makedirs(dest_dir, exist_ok=True)

    # Ensure dest_path retains or gains the appropriate extension
    if not Path(dest_path).suffix:
        ext = ""
        if orig_name and Path(orig_name).suffix:
            ext = Path(orig_name).suffix
        elif actual_key and Path(actual_key.strip()).suffix:
            ext = Path(actual_key.strip()).suffix
        if not ext and content_type:
            ext = guess_extension_from_mime(content_type)
        if ext:
            dest_path = f"{dest_path}{ext}"

    s3_client.download_file(Bucket=clean_bucket, Key=actual_key, Filename=dest_path)

    # Inspect magic bytes if dest_path still has no extension after download
    if not Path(dest_path).suffix and os.path.isfile(dest_path):
        try:
            with open(dest_path, "rb") as f:
                header = f.read(512)
            detected_ext = detect_extension_from_magic_bytes(header)
            if not detected_ext and content_type:
                detected_ext = guess_extension_from_mime(content_type)
            if detected_ext:
                new_path = f"{dest_path}{detected_ext}"
                os.replace(dest_path, new_path)
                dest_path = new_path
        except Exception:
            pass

    resolved_mime = content_type or guess_content_type(dest_path)

    return {
        "bucket": clean_bucket,
        "object_key": actual_key,
        "dest_path": dest_path,
        "filename": os.path.basename(dest_path),
        "size_bytes": os.path.getsize(dest_path) if os.path.exists(dest_path) else (head.get("ContentLength", 0) if head else 0),
        "content_type": resolved_mime,
        "etag": head.get("ETag", "").strip('"') if head else "",
    }


def s3_list_objects(
    s3_client,
    bucket: str,
    *,
    prefix: str = "",
    max_keys: int = 100,
) -> list[dict[str, Any]]:
    """List objects in an S3 bucket matching a prefix."""
    clean_bucket = str(bucket).strip()
    response = s3_client.list_objects_v2(
        Bucket=clean_bucket,
        Prefix=prefix or "",
        MaxKeys=min(max(1, max_keys), 1000),
    )
    contents = response.get("Contents", [])
    items = []
    for item in contents:
        items.append(
            {
                "key": item.get("Key"),
                "size": item.get("Size"),
                "last_modified": item.get("LastModified").isoformat() if item.get("LastModified") else None,
                "etag": item.get("ETag", "").strip('"'),
            }
        )
    return items


def s3_delete_object(
    s3_client,
    bucket: str,
    object_key: str,
) -> dict[str, Any]:
    """Delete an object from an S3 bucket."""
    clean_bucket = str(bucket).strip()
    clean_key = str(object_key).strip()
    s3_client.delete_object(Bucket=clean_bucket, Key=clean_key)
    return {
        "bucket": clean_bucket,
        "object_key": clean_key,
        "deleted": True,
    }


def s3_get_object_metadata(
    s3_client,
    bucket: str,
    object_key: str,
) -> dict[str, Any]:
    """Get metadata for an S3 object."""
    clean_bucket = str(bucket).strip()
    raw_key = str(object_key)
    clean_key = raw_key.strip()

    candidates = [raw_key]
    if clean_key != raw_key:
        candidates.append(clean_key)
    candidates.append(clean_key + " ")

    head = None
    actual_key = raw_key
    last_err = None
    for cand in candidates:
        try:
            head = s3_client.head_object(Bucket=clean_bucket, Key=cand)
            actual_key = cand
            break
        except (ClientError, BotoCoreError) as exc:
            last_err = exc
            continue

    if head is None and last_err:
        raise last_err

    return {
        "bucket": clean_bucket,
        "object_key": actual_key,
        "content_length": head.get("ContentLength") if head else None,
        "content_type": head.get("ContentType") if head else None,
        "etag": head.get("ETag", "").strip('"') if head else "",
        "last_modified": head.get("LastModified").isoformat() if head and head.get("LastModified") else None,
        "metadata": head.get("Metadata", {}) if head else {},
    }


def s3_create_presigned_url(
    s3_client,
    bucket: str,
    object_key: str,
    *,
    client_method: str = "get_object",
    expires_in: int = 3600,
    response_content_type: str | None = None,
    response_content_disposition: str | None = None,
) -> str:
    """Generate a presigned URL for downloading or uploading to S3."""
    clean_bucket = str(bucket).strip()
    clean_key = str(object_key).strip()
    method = "get_object" if client_method.lower() in ("get", "get_object") else "put_object"
    params: dict[str, Any] = {"Bucket": clean_bucket, "Key": clean_key}

    if method == "get_object":
        resolved_mime = response_content_type or guess_content_type(clean_key)
        if resolved_mime and resolved_mime != "application/octet-stream":
            params["ResponseContentType"] = resolved_mime

        if response_content_disposition:
            params["ResponseContentDisposition"] = response_content_disposition
        elif resolved_mime == "application/pdf":
            params["ResponseContentDisposition"] = "inline"

    return s3_client.generate_presigned_url(
        ClientMethod=method,
        Params=params,
        ExpiresIn=int(expires_in),
    )


def s3_copy_object(
    s3_client,
    source_bucket: str,
    source_key: str,
    dest_bucket: str,
    dest_key: str,
) -> dict[str, Any]:
    """Copy an object within or across S3 buckets."""
    clean_source_bucket = str(source_bucket).strip()
    clean_source_key = str(source_key).strip()
    clean_dest_bucket = str(dest_bucket).strip()
    clean_dest_key = str(dest_key).strip()

    copy_source = {"Bucket": clean_source_bucket, "Key": clean_source_key}
    s3_client.copy_object(
        CopySource=copy_source,
        Bucket=clean_dest_bucket,
        Key=clean_dest_key,
    )
    return {
        "source_bucket_name": clean_source_bucket,
        "source_object_key": clean_source_key,
        "destination_bucket_name": clean_dest_bucket,
        "destination_object_key": clean_dest_key,
        "source_bucket": clean_source_bucket,
        "source_key": clean_source_key,
        "dest_bucket": clean_dest_bucket,
        "dest_key": clean_dest_key,
        "copied": True,
    }
