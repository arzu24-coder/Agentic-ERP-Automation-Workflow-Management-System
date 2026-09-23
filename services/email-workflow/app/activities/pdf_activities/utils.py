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

# Default output directory for generated/converted files
DOWNLOADS_DIR = Path("/app/downloads") if Path("/app").is_dir() else Path("downloads").resolve()
DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)

# Allowed parent directories for file writes (prevents writing to /etc, /bin, system root, etc.)
ALLOWED_WRITE_ROOTS = [
    DOWNLOADS_DIR.resolve(),
    Path(tempfile.gettempdir()).resolve(),
    Path("/tmp").resolve() if Path("/tmp").is_dir() else Path.cwd().resolve(),
    Path.cwd().resolve(),
]


def sanitize_filename(filename: str | None) -> str | None:
    """Strip directory traversal attempts, path separators, and null bytes from a filename."""
    if not filename:
        return None
    # Remove null bytes
    cleaned = filename.replace("\x00", "")
    # Strip dangerous characters like CR/LF/tabs
    cleaned = re.sub(r'[\r\n\t]', '', cleaned)
    # Extract only the base name splitting on BOTH / and \ (prevents directory traversal e.g. ../../ or C:\path\to)
    parts = re.split(r'[\\/]', cleaned)
    base_name = parts[-1].strip() if parts else ""
    return base_name if base_name and base_name not in (".", "..") else None


async def save_uploaded_file(upload_file: Any, filename: str | None = None) -> str:
    """Save an UploadFile or bytes-like object to DOWNLOADS_DIR safely.

    Returns the safe filename (e.g. 'test_pdf.pdf') stored inside DOWNLOADS_DIR.
    Guards against path traversal and ensures the file is placed within DOWNLOADS_DIR.
    """
    raw_name = filename or getattr(upload_file, "filename", None) or "upload.bin"
    safe_name = sanitize_filename(raw_name) or f"upload_{uuid.uuid4().hex[:8]}.bin"

    target_path = (DOWNLOADS_DIR / safe_name).resolve()
    # Verify path remains inside DOWNLOADS_DIR
    if DOWNLOADS_DIR.resolve() not in target_path.parents and target_path != DOWNLOADS_DIR.resolve():
        raise ValueError(f"Invalid target path for uploaded file: {safe_name}")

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
        for k in (
            "path",
            "file",
            "filePath",
            "file_path",
            "filename",
            "file_name",
            "name",
            "url",
            "value",
            "storage_path",
            "location",
            "key",
            "destination",
        ):
            val = path_or_str.get(k)
            if val and val != path_or_str:
                resolved = resolve_file_path(val)
                if resolved:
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
    except Exception:
        pass

    # Return unresolved Path (caller can check path.is_file())
    return raw_path


def get_output_path(
    output_filename: str | None = None,
    default_prefix: str = "output",
    extension: str = ".pdf",
) -> Path:
   
    if not extension.startswith("."):
        extension = f".{extension}"

    if output_filename:
        safe_name = sanitize_filename(output_filename)
        if safe_name:
            out_candidate = Path(output_filename)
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
            # Default safe location: DOWNLOADS_DIR
            return (DOWNLOADS_DIR / safe_name).resolve()

    # Auto-generate unique filename
    unique_name = f"{default_prefix}_{uuid.uuid4().hex[:8]}{extension}"
    return (DOWNLOADS_DIR / unique_name).resolve()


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

