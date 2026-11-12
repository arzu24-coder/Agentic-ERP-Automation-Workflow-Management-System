"""Helper utilities for PDF activities.

Provides consistent path resolution, output path creation, path traversal prevention,
and input validation for dynamic PDF workflow activities.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import tempfile
import uuid
from pathlib import Path
from typing import Any

from app.services.uploaded_file_processor import (
    ALLOWED_WRITE_ROOTS,
    DOWNLOADS_DIR,
    ensure_file_extension,
    get_output_path,
    sanitize_filename,
)


async def save_uploaded_file(upload_file: Any, filename: str | None = None) -> str:
    """Save an UploadFile or bytes-like object to DOWNLOADS_DIR safely.

    Returns the safe filename (e.g. 'test_pdf.pdf') stored inside DOWNLOADS_DIR.
    Guards against path traversal and ensures the file is placed within DOWNLOADS_DIR.
    """
    raw_name = filename or getattr(upload_file, "filename", None) or "upload"
    safe_name = sanitize_filename(raw_name) or f"upload_{uuid.uuid4().hex[:8]}"

    if hasattr(upload_file, "read"):
        content = upload_file.read()
        if asyncio.iscoroutine(content):
            content = await content
    elif isinstance(upload_file, (bytes, bytearray)):
        content = upload_file
    elif hasattr(upload_file, "getvalue"):
        content = upload_file.getvalue()
    else:
        raise ValueError("Unsupported upload_file object type")

    safe_name = ensure_file_extension(safe_name, content=content)
    target_path = (DOWNLOADS_DIR / safe_name).resolve()
    # Verify path remains inside DOWNLOADS_DIR
    if DOWNLOADS_DIR.resolve() not in target_path.parents and target_path != DOWNLOADS_DIR.resolve():
        raise ValueError(f"Invalid target path for uploaded file: {safe_name}")

    target_path.write_bytes(content)
    return safe_name


def resolve_file_path(path_or_str: Any) -> Path | None:
    """Resolve an input file path against the filesystem or downloads directory.

    Supports strings, Path objects, dicts (e.g. {'file': '...'}, {'path': '...'}),
    and JSON strings. Guards against path traversal by checking existence safely.
    """
    if not path_or_str:
        return None

    # Handle dictionary representation (e.g. from widgets or upstream nodes)
    if isinstance(path_or_str, dict):
        # Direct UploadedFileItem check (base64 + filename)
        if "base64" in path_or_str or "b64" in path_or_str or (isinstance(path_or_str.get("data"), str) and str(path_or_str.get("data")).startswith("data:")):
            fname = (
                path_or_str.get("filename")
                or path_or_str.get("fileName")
                or path_or_str.get("file_name")
                or path_or_str.get("name")
                or "uploaded_file"
            )
            safe_fname = sanitize_filename(fname) or f"upload_{uuid.uuid4().hex[:8]}"
            b64_content = path_or_str.get("base64") or path_or_str.get("b64") or path_or_str.get("data")
            if isinstance(b64_content, str):
                if b64_content.startswith("data:") and ";base64," in b64_content:
                    b64_content = b64_content.split(";base64,", 1)[1]
                try:
                    import base64 as b64_mod

                    raw = b64_mod.b64decode(b64_content)
                    safe_fname = ensure_file_extension(safe_fname, content=raw)
                    DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)
                    out_path = (DOWNLOADS_DIR / safe_fname).resolve()
                    out_path.parent.mkdir(parents=True, exist_ok=True)
                    out_path.write_bytes(raw)
                    return out_path
                except Exception:
                    pass

        # Check dict for direct S3 fields (bucket, object_key, s3_uri)
        if path_or_str.get("bucket") and (path_or_str.get("object_key") or path_or_str.get("key")):
            s3_uri = f"s3://{path_or_str['bucket']}/{path_or_str.get('object_key') or path_or_str.get('key')}"
            resolved = resolve_file_path(s3_uri)
            if resolved and resolved.is_file():
                return resolved
        if path_or_str.get("s3_uri"):
            resolved = resolve_file_path(path_or_str["s3_uri"])
            if resolved and resolved.is_file():
                return resolved

        for k in (
            "storage_path",
            "file_path",
            "filePath",
            "path",
            "file",
            "local_path",
            "destination",
            "location",
            "filename",
            "file_name",
            "name",
            "url",
            "value",
            "key",
        ):
            val = path_or_str.get(k)
            if val and val != path_or_str:
                resolved = resolve_file_path(val)
                if resolved and resolved.is_file():
                    return resolved
        return None

    # Handle single item list / tuple
    if isinstance(path_or_str, (list, tuple)):
        if len(path_or_str) == 1:
            return resolve_file_path(path_or_str[0])
        return None

    path_str = str(path_or_str).strip()
    if not path_str or "\x00" in path_str:
        return None

    # Handle remote HTTP/HTTPS or S3 URL
    if path_str.startswith(("http://", "https://", "s3://")):
        url_clean = path_str.split("?")[0].split("#")[0]
        url_filename = url_clean.rsplit("/", 1)[-1]
        safe_url_name = sanitize_filename(url_filename) or f"download_{uuid.uuid4().hex[:8]}.bin"
        DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)
        local_target = (DOWNLOADS_DIR / safe_url_name).resolve()
        local_target.parent.mkdir(parents=True, exist_ok=True)

        if local_target.is_file() and local_target.stat().st_size > 0:
            return local_target

        if path_str.startswith(("http://", "https://")):
            try:
                import httpx

                with httpx.Client(timeout=30.0, follow_redirects=True) as client:
                    resp = client.get(path_str)
                    if resp.is_success:
                        local_target.write_bytes(resp.content)
                        return local_target
            except Exception:
                pass

        try:
            from urllib.parse import urlparse
            from app.clients.s3_client import get_s3_client
            from app.config import settings

            s3_bucket = None
            s3_key = None
            if path_str.startswith("s3://"):
                parts = path_str[5:].split("/", 1)
                s3_bucket = parts[0]
                s3_key = parts[1] if len(parts) > 1 else ""
            elif "s3.amazonaws.com" in path_str or ".s3." in path_str:
                parsed = urlparse(path_str)
                host = parsed.netloc
                if ".s3." in host or host.endswith(".s3.amazonaws.com"):
                    s3_bucket = host.split(".s3", 1)[0]
                    s3_key = parsed.path.lstrip("/")

            if s3_bucket and s3_key:
                from app.clients.s3_client import get_default_s3_client, s3_download
                try:
                    s3_client = get_default_s3_client()
                    s3_download(s3_client, bucket=s3_bucket, object_key=s3_key, dest_path=str(local_target))
                    if local_target.is_file():
                        return local_target
                except Exception:
                    aws_access = getattr(settings, "aws_access_key_id", None) or os.getenv("AWS_ACCESS_KEY_ID")
                    aws_secret = getattr(settings, "aws_secret_access_key", None) or os.getenv("AWS_SECRET_ACCESS_KEY")
                    aws_reg = getattr(settings, "aws_region", None) or os.getenv("AWS_REGION") or "ap-south-1"
                    if aws_access and aws_secret:
                        s3 = get_s3_client(region=aws_reg, access_key_id=aws_access, secret_access_key=aws_secret)
                        s3.download_file(Bucket=s3_bucket, Key=s3_key, Filename=str(local_target))
                        if local_target.is_file():
                            return local_target
        except Exception:
            pass

    # Handle JSON string representation of dict or list
    if (path_str.startswith("{") and path_str.endswith("}")) or (path_str.startswith("[") and path_str.endswith("]")):
        try:
            parsed = json.loads(path_str)
            if parsed != path_or_str:
                resolved = resolve_file_path(parsed)
                if resolved:
                    return resolved
        except Exception:
            pass

    # Strip file:// prefix if present
    if path_str.startswith("file://"):
        path_str = path_str[7:]
        if os.name == "nt" and path_str.startswith("/"):
            path_str = path_str.lstrip("/")

    # Security check: if path contains traversal components ('..'), verify it doesn't escape allowed roots
    raw_path = Path(path_str)
    if any(part == ".." for part in raw_path.parts):
        try:
            resolved_abs = raw_path.resolve()
            if not any(resolved_abs == root or root in resolved_abs.parents for root in ALLOWED_WRITE_ROOTS):
                return None
        except Exception:
            return None

    # 1. Direct file on filesystem check
    if raw_path.is_file():
        return raw_path.resolve()

    # 2. Check if absolute path was /app/downloads/<filename> or /downloads/<filename>
    # or client local path (e.g. C:\Users\...\test.pdf or Desktop/test.pdf)
    safe_name = sanitize_filename(path_str)
    if safe_name:
        candidate = DOWNLOADS_DIR / safe_name
        if candidate.is_file():
            return candidate.resolve()

        # Case-insensitive fallback for Linux/Docker environments
        if DOWNLOADS_DIR.is_dir():
            safe_lower = safe_name.lower()
            try:
                for f in DOWNLOADS_DIR.iterdir():
                    if f.is_file() and f.name.lower() == safe_lower:
                        return f.resolve()
            except Exception:
                pass

    # 3. Check direct relative to DOWNLOADS_DIR (in case of subdirectories)
    try:
        cand_dl = (DOWNLOADS_DIR / path_str).resolve()
        if cand_dl.is_file() and (DOWNLOADS_DIR.resolve() in cand_dl.parents or cand_dl == DOWNLOADS_DIR.resolve()):
            return cand_dl
    except Exception:
        pass

    # 4. Check relative to current working directory
    try:
        cwd_candidate = (Path.cwd() / path_str).resolve()
        if cwd_candidate.is_file():
            return cwd_candidate
    except Exception:
        pass

    # 5. Check container /app/downloads if different from DOWNLOADS_DIR
    try:
        container_downloads = Path("/app/downloads")
        if container_downloads.is_dir() and safe_name:
            cand_container = (container_downloads / safe_name).resolve()
            if cand_container.is_file():
                return cand_container
            safe_lower = safe_name.lower()
            for f in container_downloads.iterdir():
                if f.is_file() and f.name.lower() == safe_lower:
                    return f.resolve()
    except Exception:
        pass

    # 6. Check cwd / downloads if different
    try:
        cwd_dl = (Path.cwd() / "downloads").resolve()
        if cwd_dl.is_dir() and safe_name and cwd_dl != DOWNLOADS_DIR.resolve():
            cand_cwd_dl = (cwd_dl / safe_name).resolve()
            if cand_cwd_dl.is_file():
                return cand_cwd_dl
            safe_lower = safe_name.lower()
            for f in cwd_dl.iterdir():
                if f.is_file() and f.name.lower() == safe_lower:
                    return f.resolve()
    except Exception:
        pass

    # Return unresolved Path (caller can check path.is_file())
    return raw_path


def normalize_page_indices(
    pages: Any,
    total_pages: int,
) -> list[int] | None:
    """Convert input page numbers (1-indexed) into 0-indexed integer list.

    Returns None if pages is 'all' or None.
    Raises ValueError if page numbers are invalid or out of bounds.
    """
    if pages is None or (isinstance(pages, str) and pages.strip().lower() == "all"):
        return None

    page_list: list[int] = []

    if isinstance(pages, (int, str)) and not isinstance(pages, bool):
        try:
            pages = [int(pages)]
        except ValueError:
            raise ValueError(f"Invalid page specification: {pages!r}")

    if not isinstance(pages, list):
        raise ValueError(f"Pages must be a list of integers or 'all', got {type(pages).__name__}")

    for item in pages:
        try:
            page_num = int(item)
        except (ValueError, TypeError):
            raise ValueError(f"Invalid page number: {item!r}")

        if page_num < 1 or page_num > total_pages:
            raise ValueError(
                f"Page number {page_num} is out of range. Document has {total_pages} pages (valid: 1..{total_pages})"
            )
        page_list.append(page_num - 1)

    return sorted(list(set(page_list)))


def sanitize_error_for_log(exc: Any, max_len: int = 500) -> str:
    """Sanitize error messages before writing to server logs.

    Masks passwords, secrets, API keys, tokens, and credentials that might
    be embedded in exception messages, URLs, or query parameters.
    """
    if exc is None:
        return ""
    msg = str(exc)
    if not msg:
        return ""

    # Mask embedded credentials in URLs (e.g. http://user:secret@host)
    msg = re.sub(r"://([^:]+):([^@]+)@", r"://\1:***@", msg)

    # Mask key-value or assignment credentials: password=xyz, secret: 'xyz', token="xyz", etc.
    pattern = (
        r"(?i)(password|passwd|pwd|secret|token|api[_-]?key|access[_-]?token|authorization|bearer|private[_-]?key)"
        r"(\s*[:=]\s*|\s+is\s+|\s+)(['\"]?)([^\s,;&'\"]+)(['\"]?)"
    )
    msg = re.sub(pattern, r"\1\2\3***\5", msg)

    # Limit length to avoid massive log entries
    if len(msg) > max_len:
        msg = msg[:max_len] + "... [truncated]"

    return msg


def _looks_like_pdf_ref(value: str) -> bool:
    """Return True if a string looks like a PDF path, S3 URI, or existing local file."""
    cleaned = value.strip()
    if not cleaned:
        return False
    if cleaned.startswith("s3://"):
        return True
    path_part = cleaned.split("?", 1)[0].split("#", 1)[0].lower()
    if path_part.endswith(".pdf"):
        return True
    return Path(cleaned).is_file()


def _extract_pdf_from_item(item: Any) -> Any:
    """Extract a PDF/file reference from a for_each item, or return None if it is not a file item."""
    if isinstance(item, str):
        return item if _looks_like_pdf_ref(item) else None

    if isinstance(item, dict):
        for key in (
            "output_pdf_path",
            "attachment_path",
            "file_path",
            "storage_path",
            "dest_path",
            "file",
            "s3_uri",
        ):
            val = item.get(key)
            if val:
                return val

        if item.get("bucket") and (item.get("object_key") or item.get("key")):
            return f"s3://{item['bucket']}/{item.get('object_key') or item.get('key')}"

        for key in ("path", "url"):
            val = item.get(key)
            if isinstance(val, str) and _looks_like_pdf_ref(val):
                return val

    return None


def find_upstream_pdf_file(payload: dict[str, Any], context: dict[str, Any]) -> Any:
    """Retrieve file from payload, or automatically inherit from upstream edge/context."""
    file_input = payload.get("file") or payload.get("file_path")
    if file_input:
        return file_input

    # 1. Check currentItem from for_each loop only if it actually represents a file/PDF
    current_item = context.get("currentItem") or context.get("item")
    if current_item:
        extracted = _extract_pdf_from_item(current_item)
        if extracted:
            return extracted

    # 2. Search context in reverse (most recent upstream node first)
    for node_id, node_res in reversed(list(context.items())):
        if not isinstance(node_res, dict):
            continue
        data = node_res.get("data")
        if isinstance(data, dict):
            if data.get("attachment_path"):
                return data["attachment_path"]
            if data.get("output_pdf_path"):
                return data["output_pdf_path"]
            if data.get("file_path"):
                return data["file_path"]
            if data.get("file"):
                return data["file"]
            if data.get("s3_uri"):
                return data["s3_uri"]
            if data.get("bucket") and (data.get("object_key") or data.get("key")):
                return f"s3://{data['bucket']}/{data.get('object_key') or data.get('key')}"

            attachments = data.get("attachments")
            if isinstance(attachments, list) and attachments:
                first = attachments[0]
                if isinstance(first, str):
                    return first
                if isinstance(first, dict):
                    if first.get("s3_uri"):
                        return first["s3_uri"]
                    if first.get("bucket") and (first.get("object_key") or first.get("key")):
                        return f"s3://{first['bucket']}/{first.get('object_key') or first.get('key')}"
                    if first.get("dest_path") or first.get("file_path") or first.get("storage_path"):
                        return first.get("dest_path") or first.get("file_path") or first.get("storage_path")
                    return first
            messages = data.get("messages")
            if isinstance(messages, list):
                for msg in messages:
                    if isinstance(msg, dict):
                        for att in msg.get("attachments", []):
                            if isinstance(att, dict):
                                if att.get("s3_uri"):
                                    return att["s3_uri"]
                                if att.get("bucket") and (att.get("object_key") or att.get("key")):
                                    return f"s3://{att['bucket']}/{att.get('object_key') or att.get('key')}"
                                if att.get("dest_path") or att.get("file_path") or att.get("storage_path"):
                                    return att.get("dest_path") or att.get("file_path") or att.get("storage_path")
                                return att
    return None


def extract_s3_ref(file_input: Any) -> dict[str, str] | None:
    """Extract S3 bucket, object_key, and s3_uri from a string or dict input if present."""
    if isinstance(file_input, str):
        cleaned = file_input.strip()
        if cleaned.startswith("s3://"):
            parts = cleaned[5:].split("/", 1)
            bucket = parts[0].strip()
            object_key = parts[1].strip() if len(parts) > 1 else ""
            if bucket and object_key:
                return {"bucket": bucket, "object_key": object_key, "s3_uri": cleaned}
    elif isinstance(file_input, dict):
        if isinstance(file_input.get("s3_uri"), str) and file_input["s3_uri"].strip().startswith("s3://"):
            return extract_s3_ref(file_input["s3_uri"])
        bucket = file_input.get("bucket")
        object_key = file_input.get("object_key") or file_input.get("key")
        if bucket and object_key:
            return {
                "bucket": str(bucket).strip(),
                "object_key": str(object_key).strip(),
                "s3_uri": f"s3://{str(bucket).strip()}/{str(object_key).strip()}",
            }
    return None


def upload_pdf_output_to_s3(
    local_path: str | Path,
    *,
    activity_key: str = "pdf",
) -> dict[str, Any]:
    """Upload a generated PDF/output file to the configured S3 bucket and return S3 metadata."""
    import mimetypes
    from app.clients.s3_client import get_default_s3_client, s3_upload
    from app.config import logger, settings

    path_obj = Path(local_path)
    safe_name = sanitize_filename(path_obj.name) or path_obj.name
    mime_type = mimetypes.guess_type(safe_name)[0] or "application/pdf"

    try:
        bucket = settings.s3_bucket_name.strip()
        if not bucket:
            raise RuntimeError("S3_BUCKET_NAME is not configured")

        content = path_obj.read_bytes()
        prefix = (settings.s3_email_attachment_prefix or "workflow").strip("/") or "workflow"
        object_key = f"{prefix}/pdf/{activity_key}/{uuid.uuid4().hex[:8]}_{safe_name}"

        s3_client = get_default_s3_client()
        s3_upload(
            s3_client,
            bucket=bucket,
            object_key=object_key,
            content=content,
            content_type=mime_type,
            extra_args={
                "Metadata": {
                    "source": activity_key,
                    "original-filename": safe_name,
                }
            },
        )
        s3_uri = f"s3://{bucket}/{object_key}"
        path_obj.unlink(missing_ok=True)
        return {
            "bucket": bucket,
            "object_key": object_key,
            "s3_uri": s3_uri,
            "file": s3_uri,
            "filename": safe_name,
            "size_bytes": len(content),
        }
    except Exception as exc:
        logger.warning(
            "Failed to upload PDF activity output to S3; falling back to local path",
            activity_key=activity_key,
            local_path=str(path_obj),
            error=str(exc),
        )
        return {
            "file": str(path_obj),
            "filename": safe_name,
            "s3_error": str(exc),
        }



