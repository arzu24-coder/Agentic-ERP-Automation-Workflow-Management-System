"""Merge multiple PDF files into one PDF."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from pypdf import PdfWriter

from app.activities.base import BaseActivity, build_result
from app.activities.pdf_activities.utils import (
    get_output_path,
    resolve_file_path,
    sanitize_error_for_log,
    upload_pdf_output_to_s3,
)
from app.config import logger


def _extract_file_path(item: Any) -> str | None:
    """Extract a file path string from various scalar or dictionary item formats."""
    if item is None:
        return None
    if isinstance(item, (str, Path)):
        s = str(item).strip()
        if not s:
            return None
        # Check if item is a JSON string of an object or list
        if (s.startswith("{") and s.endswith("}")) or (s.startswith("[") and s.endswith("]")):
            try:
                parsed = json.loads(s)
                return _extract_file_path(parsed)
            except Exception:
                pass
        return s
    if isinstance(item, dict):
        for k in (
            "path",
            "file",
            "filePath",
            "file_path",
            "filename",
            "name",
            "url",
            "key",
            "location",
            "value",
            "destination",
        ):
            val = item.get(k)
            if val and isinstance(val, (str, Path)):
                s_val = str(val).strip()
                if s_val:
                    return s_val
    return None


def _extract_files_from_source(source: Any) -> list[str]:
    """Recursively extract file paths from lists, json strings, or delimited strings."""
    if source is None:
        return []

    if isinstance(source, (list, tuple, set)):
        results: list[str] = []
        for elem in source:
            results.extend(_extract_files_from_source(elem))
        return results

    if isinstance(source, (str, Path)):
        s = str(source).strip()
        if not s:
            return []

        # JSON array or JSON object string
        if (s.startswith("[") and s.endswith("]")) or (s.startswith("{") and s.endswith("}")):
            try:
                parsed = json.loads(s)
                return _extract_files_from_source(parsed)
            except Exception:
                pass

        # Newline-delimited
        if "\n" in s:
            parts = [p.strip() for p in s.splitlines() if p.strip()]
            if len(parts) > 1:
                return parts

        # Comma-delimited
        if "," in s:
            parts = [p.strip() for p in s.split(",") if p.strip()]
            if len(parts) > 1:
                return parts

        # Semicolon-delimited
        if ";" in s:
            parts = [p.strip() for p in s.split(";") if p.strip()]
            if len(parts) > 1:
                return parts

        single = _extract_file_path(s)
        return [single] if single else []

    if isinstance(source, dict):
        extracted = _extract_file_path(source)
        return [extracted] if extracted else []

    return []


class MergePdfActivity(BaseActivity):
    """Merge two or more PDF files into a single output PDF."""

    activity_key = "merge_pdf"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        payload = {**config, **input_data}
        collected_files: list[str] = []

        # 1. Look for recognized file container keys in payload
        candidate_keys = [
            "files",
            "input_files",
            "Input Files",
            "inputFiles",
            "file_list",
            "pdf_files",
            "file_paths",
            "paths",
            "documents",
            "files[]",
            "file",
            "source_files",
        ]

        for key in candidate_keys:
            val = payload.get(key)
            if val not in (None, "", [], {}):
                extracted = _extract_files_from_source(val)
                for item in extracted:
                    if item and item not in collected_files:
                        collected_files.append(item)

        # Also inspect numbered or indexed keys, e.g. file1, file2, file_1, file_2, files_0, files_1
        for k, v in payload.items():
            if v in (None, "", [], {}):
                continue
            clean_k = k.lower().replace("-", "_").replace("[", "_").replace("]", "")
            if re.match(r'^(file|files|pdf)_\d+$', clean_k) or re.match(r'^(file|files|pdf)\d+$', clean_k):
                extracted = _extract_files_from_source(v)
                for item in extracted:
                    if item and item not in collected_files:
                        collected_files.append(item)

        # 2. Context fallback: If fewer than 2 files found, check upstream nodes in context
        if len(collected_files) < 2 and context:
            for node_id, node_result in context.items():
                if not isinstance(node_result, dict) or not node_result.get("success"):
                    continue
                ndata = node_result.get("data")
                if isinstance(ndata, dict):
                    for k in ("files", "file", "file_path", "paths"):
                        cval = ndata.get(k)
                        if cval:
                            extracted = _extract_files_from_source(cval)
                            for item in extracted:
                                if item and item not in collected_files:
                                    collected_files.append(item)

        # 3. Validation
        if not collected_files:
            return build_result(
                False,
                error="'files' parameter must be a list of at least two file paths",
                activity_key=self.activity_key,
            )

        if len(collected_files) < 2:
            return build_result(
                False,
                error="At least two PDF files are required for merging",
                activity_key=self.activity_key,
            )

        resolved_paths = []
        for f in collected_files:
            path = resolve_file_path(f)
            if not path or not path.is_file():
                safe_name = Path(str(f)).name if f and Path(str(f)).name else "unknown"
                logger.error("[MERGE_PDF] input file not found", file=safe_name)
                return build_result(
                    False,
                    error=f"Input file not found: {safe_name}",
                    activity_key=self.activity_key,
                )
            resolved_paths.append(path)

        output_filename = payload.get("output_filename") or payload.get("output_path")
        try:
            dest_path = get_output_path(output_filename, default_prefix="merged", extension=".pdf")
        except Exception as exc:
            logger.error("[MERGE_PDF] invalid output destination", error=sanitize_error_for_log(exc))
            return build_result(
                False,
                error="Invalid output destination path.",
                activity_key=self.activity_key,
            )

        if not dest_path:
            return build_result(
                False,
                error="Invalid output destination path.",
                activity_key=self.activity_key,
            )

        try:
            writer = PdfWriter()
            for path in resolved_paths:
                try:
                    writer.append(str(path))
                except Exception as exc:
                    logger.error(
                        "[MERGE_PDF] failed to read or append PDF",
                        file=path.name,
                        error=sanitize_error_for_log(exc),
                    )
                    return build_result(
                        False,
                        error=f"Failed to read or append PDF '{path.name}'.",
                        activity_key=self.activity_key,
                    )

            total_pages = len(writer.pages)
            with open(dest_path, "wb") as f_out:
                writer.write(f_out)

            s3_info = upload_pdf_output_to_s3(dest_path, activity_key=self.activity_key)
            return build_result(
                True,
                data={
                    "status": "success",
                    **s3_info,
                    "total_pages": total_pages,
                    "merged_count": len(resolved_paths),
                    "files": [str(p) for p in resolved_paths],
                },
                activity_key=self.activity_key,
            )
        except Exception as exc:
            logger.error("[MERGE_PDF] failed to merge PDFs", error=sanitize_error_for_log(exc))
            return build_result(
                False,
                error="Failed to merge the provided PDF files.",
                activity_key=self.activity_key,
            )
