"""AWS S3 client and operations helper."""

from __future__ import annotations

import mimetypes
import os
import tempfile
from typing import Any

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError, BotoCoreError

from app.config import logger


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
    extra = dict(extra_args or {})
    if not content_type and file_path:
        guessed, _ = mimetypes.guess_type(file_path)
        if guessed:
            extra.setdefault("ContentType", guessed)
    elif content_type:
        extra.setdefault("ContentType", content_type)

    if file_path:
        if not os.path.exists(file_path):
            raise FileNotFoundError(f"Local file not found: {file_path}")
        size_bytes = os.path.getsize(file_path)
        s3_client.upload_file(
            Filename=file_path,
            Bucket=bucket,
            Key=object_key,
            ExtraArgs=extra if extra else None,
        )
    elif content is not None:
        raw_bytes = content.encode("utf-8") if isinstance(content, str) else content
        size_bytes = len(raw_bytes)
        put_kwargs: dict[str, Any] = {
            "Bucket": bucket,
            "Key": object_key,
            "Body": raw_bytes,
        }
        if extra.get("ContentType"):
            put_kwargs["ContentType"] = extra["ContentType"]
        s3_client.put_object(**put_kwargs)
    else:
        raise ValueError("Either 'file_path' or 'content' must be provided for S3 upload.")

    return {
        "bucket": bucket,
        "object_key": object_key,
        "s3_uri": f"s3://{bucket}/{object_key}",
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
    if not dest_path:
        filename = os.path.basename(object_key) or "s3_downloaded_file"
        dest_dir = tempfile.gettempdir()
        dest_path = os.path.join(dest_dir, filename)

    dest_dir = os.path.dirname(os.path.abspath(dest_path))
    if dest_dir:
        os.makedirs(dest_dir, exist_ok=True)

    head = s3_client.head_object(Bucket=bucket, Key=object_key)
    s3_client.download_file(Bucket=bucket, Key=object_key, Filename=dest_path)

    return {
        "bucket": bucket,
        "object_key": object_key,
        "dest_path": dest_path,
        "size_bytes": head.get("ContentLength", 0),
        "content_type": head.get("ContentType"),
        "etag": head.get("ETag", "").strip('"'),
    }


def s3_list_objects(
    s3_client,
    bucket: str,
    *,
    prefix: str = "",
    max_keys: int = 100,
) -> list[dict[str, Any]]:
    """List objects in an S3 bucket matching a prefix."""
    response = s3_client.list_objects_v2(
        Bucket=bucket,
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
    s3_client.delete_object(Bucket=bucket, Key=object_key)
    return {
        "bucket": bucket,
        "object_key": object_key,
        "deleted": True,
    }


def s3_get_object_metadata(
    s3_client,
    bucket: str,
    object_key: str,
) -> dict[str, Any]:
    """Get metadata for an S3 object."""
    head = s3_client.head_object(Bucket=bucket, Key=object_key)
    return {
        "bucket": bucket,
        "object_key": object_key,
        "content_length": head.get("ContentLength"),
        "content_type": head.get("ContentType"),
        "etag": head.get("ETag", "").strip('"'),
        "last_modified": head.get("LastModified").isoformat() if head.get("LastModified") else None,
        "metadata": head.get("Metadata", {}),
    }


def s3_create_presigned_url(
    s3_client,
    bucket: str,
    object_key: str,
    *,
    client_method: str = "get_object",
    expires_in: int = 3600,
) -> str:
    """Generate a presigned URL for downloading or uploading to S3."""
    method = "get_object" if client_method.lower() in ("get", "get_object") else "put_object"
    params = {"Bucket": bucket, "Key": object_key}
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
    copy_source = {"Bucket": source_bucket, "Key": source_key}
    s3_client.copy_object(
        CopySource=copy_source,
        Bucket=dest_bucket,
        Key=dest_key,
    )
    return {
        "source_bucket_name": source_bucket,
        "source_object_key": source_key,
        "destination_bucket_name": dest_bucket,
        "destination_object_key": dest_key,
        "source_bucket": source_bucket,
        "source_key": source_key,
        "dest_bucket": dest_bucket,
        "dest_key": dest_key,
        "copied": True,
    }
