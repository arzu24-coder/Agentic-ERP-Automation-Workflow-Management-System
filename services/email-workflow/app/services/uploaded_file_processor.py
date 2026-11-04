"""Central workflow uploaded file processing and resolution service.

Handles:
- Common generic file operations (sanitization, MIME detection, base64 decoding, local storage)
- Safe local file resolution and path traversal protection
- S3 URL pattern detection (without AWS dependencies)
- Activity-specific uploaded file routing:
  * Non-S3 activities (PDF, HTTP, Email, Browser, etc.) use local storage and DOWNLOADS_DIR paths
  * S3-dependent activities require an explicit S3 connection and upload to S3
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
import mimetypes
import os
from pathlib import Path
import re
import tempfile
from typing import Any
import urllib.parse
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.s3 import S3Connection
from docforensic_common.exceptions.http import BadRequestException

# Default downloads directory for workflow runtime (uses ephemeral /tmp to prevent saving to host disk)
try:
    if Path("/tmp").is_dir():
        DOWNLOADS_DIR = Path("/tmp/workflow_downloads")
        DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)
    else:
        DOWNLOADS_DIR = (Path(tempfile.gettempdir()) / "workflow_downloads").resolve()
        DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)
except Exception:
    DOWNLOADS_DIR = (Path(tempfile.gettempdir()) / "workflow_downloads").resolve()
    DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)

# Allowed parent directories for writing files
ALLOWED_WRITE_ROOTS = [
    DOWNLOADS_DIR.resolve(),
    Path(tempfile.gettempdir()).resolve(),
    Path("/tmp").resolve() if Path("/tmp").is_dir() else Path.cwd().resolve(),
    Path("/app/downloads").resolve() if Path("/app/downloads").is_dir() else Path.cwd().resolve(),
    Path.cwd().resolve(),
]

# Common extension to MIME type mappings
EXTENSION_MIME_TYPES: dict[str, str] = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".bmp": "image/bmp",
    ".svg": "image/svg+xml",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".xls": "application/vnd.ms-excel",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".doc": "application/msword",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".ppt": "application/vnd.ms-powerpoint",
    ".txt": "text/plain",
    ".csv": "text/csv",
    ".json": "application/json",
    ".xml": "application/xml",
    ".zip": "application/zip",
}

COMMON_MIME_TO_EXT: dict[str, str] = {
    "application/pdf": ".pdf",
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/pjpeg": ".jpg",
    "image/gif": ".gif",
    "image/webp": ".webp",
    "image/bmp": ".bmp",
    "image/tiff": ".tiff",
    "image/svg+xml": ".svg",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "application/msword": ".doc",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",
    "application/vnd.ms-excel": ".xls",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": ".pptx",
    "application/vnd.ms-powerpoint": ".ppt",
    "text/csv": ".csv",
    "text/plain": ".txt",
    "application/json": ".json",
    "application/xml": ".xml",
    "text/xml": ".xml",
    "text/html": ".html",
    "application/zip": ".zip",
    "application/x-zip-compressed": ".zip",
    "application/gzip": ".gz",
    "application/x-tar": ".tar",
}


def guess_extension_from_mime(mime_type: str | None) -> str:
    """Return standard extension (including leading dot) for a given MIME type."""
    if not mime_type:
        return ""
    clean_mime = mime_type.split(";")[0].strip().lower()
    if clean_mime in COMMON_MIME_TO_EXT:
        return COMMON_MIME_TO_EXT[clean_mime]
    guessed = mimetypes.guess_extension(clean_mime)
    if guessed:
        if guessed == ".jpe":
            return ".jpg"
        return guessed
    return ""


def detect_extension_from_magic_bytes(content: bytes | None) -> str:
    """Detect file extension from initial magic bytes of content."""
    if not content or len(content) < 4:
        return ""
    if content.startswith(b"%PDF-"):
        return ".pdf"
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if content.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if content.startswith((b"GIF87a", b"GIF89a")):
        return ".gif"
    if content.startswith(b"RIFF") and len(content) >= 12 and content[8:12] == b"WEBP":
        return ".webp"
    if content.startswith(b"BM"):
        return ".bmp"
    if content.startswith(b"PK\x03\x04"):
        head_sample = content[:2000]
        if b"word/" in head_sample:
            return ".docx"
        if b"xl/" in head_sample:
            return ".xlsx"
        if b"ppt/" in head_sample:
            return ".pptx"
        return ".zip"
    if content.startswith(b"\x1f\x8b"):
        return ".gz"
    stripped = content[:256].strip()
    if stripped.startswith((b"{", b"[")):
        return ".json"
    if stripped.startswith(b"<?xml"):
        return ".xml"
    if stripped.startswith(b"<html") or stripped.startswith(b"<!doctype html"):
        return ".html"
    return ""


def ensure_file_extension(
    filename: str,
    mime_type: str | None = None,
    content: bytes | None = None,
) -> str:
    """Ensure a filename has an appropriate file extension.

    If the filename already has a recognized non-empty extension, returns it as is.
    Otherwise, determines extension from magic bytes or MIME type and appends it.
    """
    if not filename:
        filename = "upload"

    p = Path(filename)
    if p.suffix and 1 < len(p.suffix) <= 8 and not p.suffix.endswith("/"):
        return filename

    ext = detect_extension_from_magic_bytes(content)
    if not ext and mime_type:
        ext = guess_extension_from_mime(mime_type)

    if ext:
        clean = filename.rstrip(".")
        return f"{clean}{ext}"
    return filename


@dataclass
class ProcessedFile:
    """Standardized representation of a processed workflow file."""

    filename: str
    content: bytes
    content_type: str
    size: int
    local_path: str | None = None


def sanitize_filename(filename: str | None) -> str | None:
    """Strip directory traversal attempts, path separators, and null bytes from a filename."""
    if not filename:
        return None
    # Remove null bytes
    cleaned = filename.replace("\x00", "")
    # Strip dangerous characters like CR/LF/tabs
    cleaned = re.sub(r"[\r\n\t]", "", cleaned)
    # Extract only the base name splitting on BOTH / and \ (prevents directory traversal e.g. ../../ or C:\path\to)
    parts = re.split(r"[\\/]", cleaned)
    base_name = parts[-1].strip() if parts else ""
    return base_name if base_name and base_name not in (".", "..") else None


def guess_content_type(filename: str, default: str = "application/octet-stream") -> str:
    """Determine MIME type based on file extension with explicit common type mapping."""
    if not filename:
        return default
    clean_name = filename.split("?")[0].split("#")[0]
    ext = os.path.splitext(clean_name)[1].lower()
    if ext in EXTENSION_MIME_TYPES:
        return EXTENSION_MIME_TYPES[ext]
    guessed, _ = mimetypes.guess_type(clean_name)
    return guessed or default


def resolve_mime_type(
    filename: str,
    content: bytes | None = None,
    custom_mime: str | None = None,
) -> str:
    """Resolve accurate MIME type using custom override, magic numbers, or file extension.

    Ignores non-MIME values like 'file' or 'multifile'.
    """
    if custom_mime and "/" in custom_mime and custom_mime.strip().lower() not in ("file", "multifile"):
        return custom_mime.strip().lower()

    if content:
        ext = detect_extension_from_magic_bytes(content)
        if ext and ext in EXTENSION_MIME_TYPES:
            return EXTENSION_MIME_TYPES[ext]

    return guess_content_type(filename)


def parse_data_uri(data_str: str) -> tuple[str, str | None]:
    """Parse a data URI string.

    Returns (clean_base64_data, inferred_mime_type).
    If not a data URI, returns (data_str, None).
    """
    if not data_str or not isinstance(data_str, str):
        return "", None
    clean = data_str.strip()
    if clean.startswith("data:") and ";base64," in clean:
        header, b64 = clean.split(";base64,", 1)
        mime = header.replace("data:", "").strip()
        return b64.strip(), (mime if "/" in mime else None)
    return clean, None


def decode_base64_content(
    base64_data: str,
    filename: str | None = None,
) -> tuple[bytes, str | None]:
    """Decode base64 data, handling data URI headers if present.

    Returns (raw_bytes, inferred_mime_type).
    Raises BadRequestException on invalid encoding or empty content.
    """
    if not base64_data or not isinstance(base64_data, str) or not base64_data.strip():
        raise BadRequestException(
            message="Missing base64 content",
            detail=f"File '{filename or 'upload'}' is missing valid base64 content",
        )

    clean_b64, inferred_mime = parse_data_uri(base64_data)

    try:
        raw_bytes = base64.b64decode(clean_b64, validate=True)
    except Exception:
        try:
            raw_bytes = base64.b64decode(clean_b64)
        except Exception as exc:
            raise BadRequestException(
                message="Invalid base64 encoding",
                detail=f"Invalid base64 encoding for file '{filename or 'upload'}': {exc}",
            ) from exc

    if not raw_bytes:
        raise BadRequestException(
            message="Empty file content",
            detail=f"Decoded content for file '{filename or 'upload'}' is empty",
        )

    return raw_bytes, inferred_mime


def read_local_file(file_path: str | Path) -> tuple[bytes, str, str]:
    """Read a local file from disk.

    Returns (raw_bytes, filename, content_type).
    Raises BadRequestException if file does not exist, cannot be read, or is empty.
    """
    p = Path(file_path)
    if not p.is_file():
        raise BadRequestException(
            message="File not found",
            detail=f"Local file not found: {file_path}",
        )

    try:
        content = p.read_bytes()
    except Exception as exc:
        raise BadRequestException(
            message="Failed to read file",
            detail=f"Failed to read local file '{file_path}': {exc}",
        ) from exc

    if not content:
        raise BadRequestException(
            message="Empty file content",
            detail=f"Local file '{file_path}' is empty",
        )

    safe_name = sanitize_filename(p.name) or "upload.bin"
    mime = resolve_mime_type(safe_name, content)
    return content, safe_name, mime


def save_file_locally(
    content: bytes,
    filename: str,
    target_dir: Path | None = None,
) -> str:
    """Save bytes to a local directory (defaults to DOWNLOADS_DIR) and return the normalized path."""
    out_dir = target_dir or DOWNLOADS_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    safe_name = sanitize_filename(filename) or f"upload_{uuid.uuid4().hex[:8]}"
    safe_name = ensure_file_extension(safe_name, content=content)
    target_path = (out_dir / safe_name).resolve()
    target_path.parent.mkdir(parents=True, exist_ok=True)
    target_path.write_bytes(content)
    return str(target_path).replace("\\", "/")


def get_output_path(
    output_filename: str | None = None,
    default_prefix: str = "output",
    extension: str = ".pdf",
    target_dir: Path | None = None,
) -> Path:
    """Generate or sanitize an output file path, strictly ensuring the proper file extension is present.

    If output_filename has no extension (e.g. 'merge_pdf', 'test'), the appropriate extension
    (e.g. '.pdf') is automatically appended so the resulting file is never saved as a generic 'file'.
    """
    if not extension.startswith("."):
        extension = f".{extension}"

    out_dir = target_dir or DOWNLOADS_DIR

    if output_filename:
        clean_name = str(output_filename).strip()
        safe_name = sanitize_filename(clean_name)
        if safe_name:
            # Ensure the filename has the expected extension if missing
            if not Path(safe_name).suffix:
                safe_name = f"{safe_name}{extension}"

            out_candidate = Path(clean_name)
            if not out_candidate.suffix:
                out_candidate = out_candidate.with_name(f"{out_candidate.name}{extension}")

            # If absolute or multi-part path, verify it stays within allowed roots
            if out_candidate.is_absolute() or len(out_candidate.parts) > 1:
                try:
                    resolved = out_candidate.resolve()
                    for allowed in ALLOWED_WRITE_ROOTS:
                        if resolved == allowed or allowed in resolved.parents:
                            resolved.parent.mkdir(parents=True, exist_ok=True)
                            return resolved
                except Exception:
                    pass
            # Default safe location: out_dir
            return (out_dir / safe_name).resolve()

    # Auto-generate unique filename
    unique_name = f"{default_prefix}_{uuid.uuid4().hex[:8]}{extension}"
    return (out_dir / unique_name).resolve()


def is_uploaded_file_item(item: Any) -> bool:
    """Determine whether an object represents a frontend UploadedFileItem."""
    if not isinstance(item, dict):
        return False
    has_b64 = any(k in item for k in ("base64", "b64")) or (
        isinstance(item.get("data"), str) and str(item.get("data")).startswith("data:")
    )
    has_filename = any(k in item for k in ("filename", "fileName", "file_name", "name"))
    return bool(has_b64 and has_filename)


def has_uploaded_files(data: Any) -> bool:
    """Recursively check whether data contains any UploadedFileItem objects."""
    if is_uploaded_file_item(data):
        return True
    if isinstance(data, dict):
        return any(has_uploaded_files(v) for v in data.values())
    if isinstance(data, (list, tuple)):
        return any(has_uploaded_files(item) for item in data)
    return False


def process_uploaded_file_item(
    item: dict[str, Any],
    save_locally: bool = False,
    target_dir: Path | None = None,
) -> ProcessedFile:
    """Process an UploadedFileItem dict, validate, decode bytes, and optionally save locally."""
    fname = (
        item.get("filename")
        or item.get("fileName")
        or item.get("file_name")
        or item.get("name")
        or "uploaded_file"
    )
    safe_name = sanitize_filename(fname) or f"upload_{uuid.uuid4().hex[:8]}"
    base64_data = item.get("base64") or item.get("b64") or item.get("data") or ""

    raw_bytes, inferred_mime = decode_base64_content(base64_data, filename=safe_name)

    raw_mime = item.get("content_type") or item.get("mime_type")
    custom_mime = (
        raw_mime
        if (isinstance(raw_mime, str) and "/" in raw_mime and raw_mime.strip().lower() not in ("file", "multifile"))
        else inferred_mime
    )

    content_type = resolve_mime_type(safe_name, raw_bytes, custom_mime)
    safe_name = ensure_file_extension(safe_name, mime_type=content_type, content=raw_bytes)

    local_path = None
    if save_locally:
        local_path = save_file_locally(raw_bytes, safe_name, target_dir)

    return ProcessedFile(
        filename=safe_name,
        content=raw_bytes,
        content_type=content_type,
        size=len(raw_bytes),
        local_path=local_path,
    )


def save_local_uploaded_file(data: Any) -> str:
    """Save an UploadedFileItem locally into DOWNLOADS_DIR and return the path."""
    processed = process_uploaded_file_item(data, save_locally=True)
    return processed.local_path or ""


def transform_uploaded_files_locally(data: Any) -> Any:
    """Recursively scan data, save any UploadedFileItem locally to DOWNLOADS_DIR, and replace with local path."""
    if is_uploaded_file_item(data):
        return save_local_uploaded_file(data)

    if isinstance(data, dict):
        return {
            k: transform_uploaded_files_locally(v)
            for k, v in data.items()
        }

    if isinstance(data, list):
        return [
            transform_uploaded_files_locally(elem)
            for elem in data
        ]

    return data


def is_s3_url(url: str | None) -> bool:
    """Generic check whether a URL or path is an AWS S3 URL or S3 URI.

    Does NOT require S3 credentials, configuration, or S3 client.
    Matches standard virtual-hosted, path-style, and custom S3 URLs without hardcoding bucket names.
    """
    if not url or not isinstance(url, str):
        return False
    clean = url.strip()
    clean_lower = clean.lower()
    if clean_lower.startswith("s3://"):
        return True
    if clean_lower.startswith(("http://", "https://")):
        try:
            parsed = urllib.parse.urlparse(clean_lower)
            hostname = parsed.hostname or ""
            if hostname.endswith(".amazonaws.com"):
                parts = hostname.split(".")
                if any(part == "s3" or part.startswith("s3-") for part in parts):
                    return True
            if ".s3." in hostname or hostname.startswith("s3."):
                return True
        except Exception:
            pass
    return False


def resolve_local_file_path(
    file_path_str: str | None,
    allowed_dirs: list[Path] | None = None,
) -> Path | None:
    """Resolve a local file path safely against allowed directories, preventing traversal."""
    if not file_path_str:
        return None

    clean_str = file_path_str.strip()
    if not clean_str or "\x00" in clean_str:
        return None

    # Strip file:// prefix if present
    if clean_str.startswith("file://"):
        clean_str = clean_str[7:]
        if os.name == "nt" and clean_str.startswith("/"):
            clean_str = clean_str.lstrip("/")

    clean_filename = sanitize_filename(clean_str)
    roots = allowed_dirs or [DOWNLOADS_DIR.resolve(), Path.cwd().resolve()]

    # Security check: block path traversal attempts escaping allowed directories
    raw_p = Path(clean_str)
    if any(part == ".." for part in raw_p.parts):
        try:
            r_abs = raw_p.resolve()
            if not any(r_abs == root or root in r_abs.parents for root in roots):
                return None
        except Exception:
            return None

    # 1. Absolute path check
    is_abs = os.path.isabs(clean_str) or Path(clean_str).is_absolute() or clean_str.startswith(("/", "\\"))
    if is_abs:
        abs_path = Path(clean_str)
        if abs_path.is_file():
            return abs_path.resolve()
        # Fallback to DOWNLOADS_DIR
        if clean_filename:
            cand = DOWNLOADS_DIR / clean_filename
            if cand.is_file():
                return cand.resolve()
        return None

    # 2. Relative to DOWNLOADS_DIR
    cand_dl = DOWNLOADS_DIR / clean_str
    if cand_dl.is_file():
        return cand_dl.resolve()

    if clean_filename:
        cand_name = DOWNLOADS_DIR / clean_filename
        if cand_name.is_file():
            return cand_name.resolve()

    # 3. Relative to CWD
    cand_cwd = Path(clean_str)
    if cand_cwd.is_file():
        return cand_cwd.resolve()

    return None


# ---------------------------------------------------------------------------
# S3 Activity Identification & Resolution
# ---------------------------------------------------------------------------

S3_DEPENDENT_ACTIVITIES = {
    "s3_upload",
    "s3_download",
    "s3_get_object",
    "s3_delete_object",
    "s3_copy_object",
    "s3_list_objects",
    "s3_create_presigned_url",
    "s3_presigned_url",
}


def is_s3_dependent_activity(node: dict[str, Any]) -> bool:
    """Determine whether an activity strictly requires an AWS S3 connection to operate.

    PDF activities (merge_pdf, split_pdf, etc.) and HTTP requests do NOT require an S3 connection.
    Only explicit AWS S3 activities belong to this set.
    """
    if not isinstance(node, dict):
        return False
    node_type = str(node.get("type") or node.get("activity_key") or "").strip().lower()
    data = node.get("data") if isinstance(node.get("data"), dict) else {}
    data_type = str(data.get("type") or data.get("activityKey") or "").strip().lower()

    return (
        node_type in S3_DEPENDENT_ACTIVITIES
        or data_type in S3_DEPENDENT_ACTIVITIES
        or (node_type.startswith("s3_") and node_type != "s3_connection")
        or (data_type.startswith("s3_") and data_type != "s3_connection")
    )


S3_ACTIVITY_KEYS = S3_DEPENDENT_ACTIVITIES


def _is_s3_connection_node(node: dict[str, Any]) -> bool:
    """Determine whether a workflow node represents an explicit S3 connection node."""
    if not isinstance(node, dict):
        return False
    node_type = str(node.get("type") or node.get("activity_key") or "").strip().lower()
    data = node.get("data") if isinstance(node.get("data"), dict) else {}
    data_type = str(data.get("type") or data.get("activityKey") or "").strip().lower()
    node_id = str(node.get("id") or "").strip().lower()
    return (
        node_type == "s3_connection"
        or data_type == "s3_connection"
        or (node_id.startswith("s3_connection") and ("connection" in node_type or not node_type))
    )


def _is_s3_activity_node(node: dict[str, Any]) -> bool:
    """Determine whether a node is an AWS S3 activity node (e.g. s3_upload)."""
    if not isinstance(node, dict):
        return False
    node_type = str(node.get("type") or node.get("activity_key") or "").strip().lower()
    data = node.get("data") if isinstance(node.get("data"), dict) else {}
    data_type = str(data.get("type") or data.get("activityKey") or "").strip().lower()
    return node_type in S3_ACTIVITY_KEYS or data_type in S3_ACTIVITY_KEYS or node_type.startswith("s3_")


def _extract_s3_connection_id_from_s3_node(node: dict[str, Any]) -> int | None:
    """Extract connection_id or s3_connection_id from an S3-specific node."""
    if not isinstance(node, dict):
        return None

    # 1. Direct top-level keys
    for k in ("connection_id", "s3_connection_id", "connectionId", "s3ConnectionId", "s3_conn_id"):
        val = node.get(k)
        if val is not None and str(val).strip():
            try:
                return int(val)
            except (ValueError, TypeError):
                pass

    # 2. Inspect containers: data, config, data.config, data.input
    data = node.get("data") if isinstance(node.get("data"), dict) else {}
    config = node.get("config") if isinstance(node.get("config"), dict) else {}
    data_config = data.get("config") if isinstance(data.get("config"), dict) else {}
    data_input = data.get("input") if isinstance(data.get("input"), dict) else {}

    for container in (data_config, config, data, data_input):
        if not isinstance(container, dict):
            continue
        for k in ("connection_id", "s3_connection_id", "connectionId", "s3ConnectionId", "s3_conn_id"):
            val = container.get(k)
            if val is not None and str(val).strip():
                try:
                    return int(val)
                except (ValueError, TypeError):
                    pass

    # 3. Check fields array in data or node
    fields = data.get("fields") or node.get("fields") or []
    if isinstance(fields, list):
        for f in fields:
            if isinstance(f, dict):
                f_name = str(f.get("name") or f.get("id") or f.get("key") or f.get("label") or "").strip().lower()
                if f_name in ("connection_id", "s3_connection_id", "connection id", "connectionid"):
                    val = f.get("value") if f.get("value") is not None else f.get("default")
                    if val is not None and str(val).strip():
                        try:
                            return int(val)
                        except (ValueError, TypeError):
                            pass

    return None


def _extract_explicit_s3_override(node: dict[str, Any]) -> int | None:
    """Extract an explicit S3-specific connection ID override (s3_connection_id) from a node.

    Crucial: generic 'connection_id' is intentionally ignored here to prevent Email,
    Browser, or HTTP connection IDs from being mistakenly treated as S3 connections.
    """
    if not isinstance(node, dict):
        return None

    # Check direct s3_connection_id keys ONLY (not generic connection_id)
    for k in ("s3_connection_id", "s3ConnectionId", "s3_conn_id"):
        val = node.get(k)
        if val is not None and str(val).strip():
            try:
                return int(val)
            except (ValueError, TypeError):
                pass

    data = node.get("data") if isinstance(node.get("data"), dict) else {}
    config = node.get("config") if isinstance(node.get("config"), dict) else {}
    data_config = data.get("config") if isinstance(data.get("config"), dict) else {}
    data_input = data.get("input") if isinstance(data.get("input"), dict) else {}

    for container in (data_config, config, data, data_input):
        if not isinstance(container, dict):
            continue
        for k in ("s3_connection_id", "s3ConnectionId", "s3_conn_id"):
            val = container.get(k)
            if val is not None and str(val).strip():
                try:
                    return int(val)
                except (ValueError, TypeError):
                    pass

    # Check fields array for s3_connection_id
    fields = data.get("fields") or node.get("fields") or []
    if isinstance(fields, list):
        for f in fields:
            if isinstance(f, dict):
                f_name = str(f.get("name") or f.get("id") or f.get("key") or f.get("label") or "").strip().lower()
                if f_name in ("s3_connection_id", "s3connectionid", "s3 connection id"):
                    val = f.get("value") if f.get("value") is not None else f.get("default")
                    if val is not None and str(val).strip():
                        try:
                            return int(val)
                        except (ValueError, TypeError):
                            pass

    return None


def find_workflow_s3_connection_id(workflow_json: dict[str, Any]) -> int | None:
    """Synchronously inspect workflow JSON for an explicit S3 connection ID.

    Resolution order:
    1. Inspects any node explicitly designated as 's3_connection'.
    2. Inspects existing S3 activity nodes (e.g. 's3_upload', 's3_download').
    3. Inspects workflow root level for explicit 's3_connection_id'.

    Non-S3 nodes (such as email_connection, browser_connection, http_api_request)
    are strictly IGNORED to prevent connection ID collisions.
    """
    if not isinstance(workflow_json, dict):
        return None

    nodes = workflow_json.get("nodes") or []

    # Priority 1: Check nodes explicitly designated as s3_connection
    for node in nodes:
        if _is_s3_connection_node(node):
            conn_id = _extract_s3_connection_id_from_s3_node(node)
            if conn_id is not None:
                return conn_id

    # Priority 2: Check other S3 activity nodes (e.g. s3_upload)
    for node in nodes:
        if _is_s3_activity_node(node):
            conn_id = _extract_s3_connection_id_from_s3_node(node)
            if conn_id is not None:
                return conn_id

    # Priority 3: Check workflow root level ONLY for explicit s3_connection_id
    for k in ("s3_connection_id", "s3ConnectionId"):
        val = workflow_json.get(k)
        if val is not None and str(val).strip():
            try:
                return int(val)
            except (ValueError, TypeError):
                pass

    root_config = workflow_json.get("config") if isinstance(workflow_json.get("config"), dict) else {}
    for k in ("s3_connection_id", "s3ConnectionId"):
        val = root_config.get(k)
        if val is not None and str(val).strip():
            try:
                return int(val)
            except (ValueError, TypeError):
                pass

    return None


async def resolve_workflow_s3_connection_id(
    workflow_json: dict[str, Any],
    db: AsyncSession | None = None,
) -> int | None:
    """Resolve the S3 connection ID from the workflow configuration.

    Resolution order:
    1. Inspects workflow/nodes for an explicit S3 connection node or S3 activity.
    2. If an s3_connection node is present with a specific bucket_name, resolves matching ID from database.
    3. Returns None if no explicit S3 connection could be identified.

    IMPORTANT:
    - Never uses connection_id from Email, Browser, HTTP, or other non-S3 nodes.
    - Never falls back to arbitrary/default S3 connections from the database.
    """
    conn_id = find_workflow_s3_connection_id(workflow_json)
    if conn_id is not None:
        return conn_id

    # If an s3_connection node is present with a bucket_name and db session is provided,
    # find the specific S3Connection record matching that bucket_name
    if not isinstance(workflow_json, dict):
        return None

    nodes = workflow_json.get("nodes") or []
    s3_conn_node_bucket: str | None = None

    for node in nodes:
        if _is_s3_connection_node(node):
            data = node.get("data") if isinstance(node.get("data"), dict) else {}
            cfg = data.get("config") or node.get("config") or data or {}
            if isinstance(cfg, dict) and cfg.get("bucket_name"):
                s3_conn_node_bucket = str(cfg["bucket_name"]).strip()

    if s3_conn_node_bucket and db is not None:
        try:
            res = await db.execute(
                select(S3Connection)
                .where(S3Connection.bucket_name == s3_conn_node_bucket)
                .order_by(S3Connection.id.desc())
            )
            conn = res.scalars().first()
            if conn:
                return conn.id
        except Exception:
            pass

    return None


async def get_s3_uploader_for_connection(connection_id: int) -> Any:
    """Resolve an S3 uploader dynamically without top-level circular imports."""
    from app.activities.s3 import get_s3_uploader_for_connection as _get_uploader
    return await _get_uploader(connection_id)


async def transform_uploaded_files(data: Any, uploader: Any) -> Any:
    """Recursively scan data, upload any UploadedFileItem to S3, and replace with generated S3 URL."""
    if is_uploaded_file_item(data):
        filename = (
            data.get("filename")
            or data.get("fileName")
            or data.get("file_name")
        )
        base64_data = data.get("base64")

        # Fix MIME type detection:
        # Do NOT use data.get("type") as content_type because in HTTP multipart,
        # "type": "file" specifies the field type, not a MIME type.
        # Only use valid content_type or mime_type strings containing '/'.
        raw_mime = data.get("content_type") or data.get("mime_type")
        content_type = raw_mime if (isinstance(raw_mime, str) and "/" in raw_mime) else None

        safe_filename = filename or "uploaded_file"
        try:
            raw_bytes, inferred_mime = decode_base64_content(base64_data, filename=safe_filename)
            effective_mime = content_type or inferred_mime
            safe_filename = ensure_file_extension(safe_filename, mime_type=effective_mime, content=raw_bytes)
        except Exception:
            pass

        # Always also save locally to DOWNLOADS_DIR so disk has the file on both Local and Live
        try:
            save_file_locally(raw_bytes, safe_filename)
        except Exception:
            pass

        upload_res = uploader.upload_base64(
            base64_data=base64_data,
            filename=safe_filename,
            content_type=content_type,
        )
        return upload_res["s3_url"]

    if isinstance(data, dict):
        return {
            k: await transform_uploaded_files(v, uploader)
            for k, v in data.items()
        }

    if isinstance(data, list):
        return [
            await transform_uploaded_files(elem, uploader)
            for elem in data
        ]

    return data


async def process_workflow_uploaded_files(
    db: AsyncSession,
    workflow_json: dict[str, Any],
) -> dict[str, Any]:
    """Inspect workflow_json for UploadedFileItem objects.

    If none found, returns workflow_json unchanged.
    If found:
    - Save all uploaded files directly into DOWNLOADS_DIR so they are physically
      available on disk across all nodes and activities on both Local and Live environments.
    """
    if not isinstance(workflow_json, dict):
        return workflow_json

    if not has_uploaded_files(workflow_json):
        return workflow_json

    nodes = workflow_json.get("nodes") or []

    # Check if ANY S3-dependent node actually has uploaded files
    has_s3_uploaded_files = any(
        isinstance(node, dict) and is_s3_dependent_activity(node) and has_uploaded_files(node)
        for node in nodes
    )

    # Resolve S3 connection ONLY if an S3-dependent activity needs to upload files
    workflow_conn_id = None
    if has_s3_uploaded_files:
        workflow_conn_id = await resolve_workflow_s3_connection_id(workflow_json, db)

    uploaders_cache: dict[int, Any] = {}

    async def get_uploader(conn_id: int) -> Any:
        if conn_id not in uploaders_cache:
            uploaders_cache[conn_id] = await get_s3_uploader_for_connection(conn_id)
        return uploaders_cache[conn_id]

    cleaned_json = dict(workflow_json)
    nodes = cleaned_json.get("nodes") or []
    processed_nodes = []

    for node in nodes:
        if not isinstance(node, dict):
            processed_nodes.append(node)
            continue

        # Auto-normalize any node config output_filename to guarantee proper extension
        node_data = node.get("data") if isinstance(node.get("data"), dict) else node
        node_cfg = node_data.get("config") if isinstance(node_data.get("config"), dict) else None
        if isinstance(node_cfg, dict):
            out_fn = node_cfg.get("output_filename") or node_cfg.get("output_path")
            if out_fn and isinstance(out_fn, str) and out_fn.strip() and not Path(out_fn.strip()).suffix:
                node_type = str(node.get("type") or node.get("activity_key") or node_data.get("type") or "").lower()
                ext = ".pdf"
                if "excel" in node_type or "xlsx" in node_type:
                    ext = ".xlsx"
                elif "word" in node_type or "docx" in node_type:
                    ext = ".docx"
                elif "image" in node_type or "png" in node_type:
                    ext = ".png"
                clean_out = f"{out_fn.strip()}{ext}"
                if "output_filename" in node_cfg:
                    node_cfg["output_filename"] = clean_out
                if "output_path" in node_cfg:
                    node_cfg["output_path"] = clean_out

        if has_uploaded_files(node):
            node_type = str(node.get("type") or node.get("activity_key") or (node.get("data") or {}).get("type") or "").strip().lower()
            # For s3_upload and all general/PDF activities, save uploaded files locally to DOWNLOADS_DIR
            # so they are immediately available on disk at runtime on both Local and Live environments.
            if node_type == "s3_upload" or not is_s3_dependent_activity(node):
                node = transform_uploaded_files_locally(node)
            else:
                # Other S3 activities: check node-specific S3 connection, or fallback to local DOWNLOADS_DIR
                node_conn_id = (
                    _extract_explicit_s3_override(node)
                    or _extract_s3_connection_id_from_s3_node(node)
                    or workflow_conn_id
                )

                if node_conn_id is not None:
                    try:
                        uploader = await get_uploader(node_conn_id)
                        node = await transform_uploaded_files(node, uploader)
                    except Exception:
                        node = transform_uploaded_files_locally(node)
                else:
                    node = transform_uploaded_files_locally(node)

        processed_nodes.append(node)

    cleaned_json["nodes"] = processed_nodes

    # Handle any files outside of nodes (if any)
    for k, v in list(cleaned_json.items()):
        if k == "nodes":
            continue
        if has_uploaded_files(v):
            cleaned_json[k] = transform_uploaded_files_locally(v)

    return cleaned_json
