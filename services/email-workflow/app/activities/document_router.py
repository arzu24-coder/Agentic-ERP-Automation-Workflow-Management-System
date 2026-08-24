"""Document Router activity.

Classifies an incoming document into a supported document type using
deterministic filename and content-type rules.

The activity intentionally returns a normalized result so downstream
activities can consume the same contract regardless of where the file
originated (email, Outlook, API upload, etc.).
"""

from __future__ import annotations

from pathlib import PurePath
from typing import Any

from app.activities.base import BaseActivity, build_result


class DocumentRouterActivity(BaseActivity):
    """Route a document to its detected document type."""

    activity_key = "document_router"

    # Keep the rules here initially. In a future version these can move
    # to configuration or a dedicated classification service.
    DOCUMENT_RULES: dict[str, tuple[str, ...]] = {
        "invoice": (
            "invoice",
            "inv",
            "bill",
        ),
        "pan": (
            "pan",
            "permanent account number",
        ),
        "aadhaar": (
            "aadhaar",
            "aadhar",
            "uidai",
        ),
        "insurance": (
            "insurance",
            "policy",
        ),
        "loan": (
            "loan",
            "emi",
        ),
        "transcript": (
            "transcript",
            "marksheet",
            "mark_sheet",
        ),
    }

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        """Classify the supplied document."""

        payload = {
            **config,
            **input_data,
        }

        file_name = payload.get("file_name")
        file_path = payload.get("file_path")
        file_url = payload.get("file_url") or file_path
        content_type = payload.get("content_type")

        # file_name is required because this first implementation
        # performs deterministic filename-based routing.
        if not file_name:
            return build_result(
                False,
                error="'file_name' is required for document_router",
                activity_key=self.activity_key,
            )

        document_type, matched_rule = self._classify(
            file_name=file_name,
            content_type=content_type,
        )

        return build_result(
            True,
            data={
                "document_type": document_type,
                "confidence": 1.0 if matched_rule else 0.0,
                "matched_rule": matched_rule,
                "file_name": file_name,
                "file_path": file_path,
                "file_url": file_url,
                "content_type": content_type,
            },
            activity_key=self.activity_key,
        )

    @classmethod
    def _classify(
        cls,
        *,
        file_name: str,
        content_type: str | None,
    ) -> tuple[str, str | None]:
        """Return ``(document_type, matched_rule)``."""

        normalized_name = PurePath(file_name).name.casefold()

        # Remove the extension to avoid matching unrelated extensions.
        stem = PurePath(normalized_name).stem

        for document_type, keywords in cls.DOCUMENT_RULES.items():
            for keyword in keywords:
                if keyword.casefold() in stem:
                    return document_type, keyword

        return "unknown", None