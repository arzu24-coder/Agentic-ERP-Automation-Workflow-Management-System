"""Search for text queries within a PDF document."""

from __future__ import annotations

import re
from typing import Any

from pypdf import PdfReader

from app.activities.base import BaseActivity, build_result
from app.activities.pdf_activities.utils import find_upstream_pdf_file, resolve_file_path


class SearchPdfActivity(BaseActivity):
    """Search for text within a PDF and return page-level matching occurrences and context."""

    activity_key = "search_pdf"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        payload = {**config, **input_data}

        file_input = find_upstream_pdf_file(payload, context)
        if not file_input:
            return build_result(
                False,
                error="'file' parameter could not be found or resolved from upstream activities for search_pdf",
                activity_key=self.activity_key,
            )

        resolved_path = resolve_file_path(file_input)
        if not resolved_path or not resolved_path.is_file():
            return build_result(
                False,
                error=f"Input file not found: {file_input}",
                activity_key=self.activity_key,
            )

        query = payload.get("query")
        if not query or not isinstance(query, str) or not query.strip():
            return build_result(
                False,
                error="'query' parameter is required and must be a non-empty string",
                activity_key=self.activity_key,
            )

        case_sensitive = bool(payload.get("case_sensitive", False))

        try:
            reader = PdfReader(str(resolved_path))
            total_pages = len(reader.pages)
            if total_pages == 0:
                return build_result(
                    False,
                    error="Input PDF contains no pages",
                    activity_key=self.activity_key,
                )

            matches = []
            flags = 0 if case_sensitive else re.IGNORECASE
            escaped_query = re.escape(query.strip())
            pattern = re.compile(f"(?:.{{0,40}}){escaped_query}(?:.{{0,40}})", flags)

            for idx, page in enumerate(reader.pages):
                page_num = idx + 1
                text = page.extract_text() or ""
                if not text:
                    continue

                for match in pattern.finditer(text):
                    snippet = match.group(0).replace("\n", " ").strip()
                    matches.append(
                        {
                            "page": page_num,
                            "text": snippet,
                        }
                    )

            return build_result(
                True,
                data={
                    "status": "success",
                    "found": len(matches) > 0,
                    "query": query,
                    "total_matches": len(matches),
                    "matches": matches,
                },
                activity_key=self.activity_key,
            )
        except Exception as exc:
            return build_result(
                False,
                error=f"Failed to search PDF: {exc}",
                activity_key=self.activity_key,
            )
