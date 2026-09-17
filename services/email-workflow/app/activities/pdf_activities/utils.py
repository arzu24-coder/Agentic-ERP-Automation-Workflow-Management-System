"""Helper utilities for PDF activities.

Provides consistent path resolution, output path creation, path traversal prevention,
and input validation for dynamic PDF workflow activities.
"""

from __future__ import annotations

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
    # Extract only the base name (prevents directory traversal e.g. ../../)
    base_name = Path(cleaned).name
    # Strip dangerous characters
    base_name = re.sub(r'[\r\n\t]', '', base_name)
    return base_name if base_name and base_name not in (".", "..") else None


def resolve_file_path(path_or_str: str | Path | None) -> Path | None:
    """Resolve an input file path against the filesystem or downloads directory.

    Guards against path traversal by checking existence safely.
    """
    if not path_or_str:
        return None

    path_str = str(path_or_str).strip()
    if not path_str or "\x00" in path_str:
        return None

    path = Path(path_str)

    if path.is_file():
        return path.resolve()

    # Check relative to downloads directory using sanitized filename
    safe_name = sanitize_filename(path.name)
    if safe_name:
        candidate = DOWNLOADS_DIR / safe_name
        if candidate.is_file():
            return candidate.resolve()

    # Check relative to current working directory
    try:
        cwd_candidate = (Path.cwd() / path).resolve()
        if cwd_candidate.is_file():
            return cwd_candidate
    except Exception:
        pass

    # Return the unresolved path (caller will check path.is_file())
    return path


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

