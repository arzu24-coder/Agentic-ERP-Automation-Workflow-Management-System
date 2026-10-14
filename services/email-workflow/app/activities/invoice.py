"""Invoice extraction activity adapter.

This activity downloads the invoice through InvoiceModelClient and sends
the actual document to the external Invoice Model Service.
"""

from __future__ import annotations

from typing import Any

from app.activities.base import BaseActivity, build_result
from app.clients.invoice_client import InvoiceModelClient
from app.config import settings


class InvoiceActivity(BaseActivity):
    """InvoiceActivity -> InvoiceModelClient -> External Invoice API."""

    activity_key = "invoice_extraction"

    def __init__(self, model_url: str | None = None) -> None:
        self._model_url = model_url or settings.invoice_model_url

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:

        file_url = input_data.get("file_url")
        file_name = input_data.get("file_name")

        # ---------------------------------------------------------
        # Validate input
        # ---------------------------------------------------------
        if not file_url:
            return build_result(
                False,
                error="'file_url' is required",
                activity_key=self.activity_key,
            )

        # ---------------------------------------------------------
        # Call Invoice Model Service
        # ---------------------------------------------------------
        client = InvoiceModelClient(self._model_url)

        try:
            raw = await client.extract(
                file_url=file_url,
                file_name=file_name,
            )

        except Exception as exc:
            return build_result(
                False,
                error=f"Invoice model service error: {exc}",
                activity_key=self.activity_key,
            )

        # ---------------------------------------------------------
        # Normalize response
        # ---------------------------------------------------------
        try:
            data = self._normalize(raw)

        except Exception as exc:
            return build_result(
                False,
                error=f"Invoice model returned an unexpected shape: {exc}",
                activity_key=self.activity_key,
            )

        return build_result(
            True,
            data=data,
            activity_key=self.activity_key,
        )

    @staticmethod
    def _normalize(raw: dict[str, Any]) -> dict[str, Any]:
        """Normalize Invoice API response."""

        source = (
            raw.get("data")
            if isinstance(raw.get("data"), dict)
            else raw
        )

        return {
            "invoice_number": source.get("invoice_number"),
            "invoice_date": source.get("invoice_date"),
            "vendor_name": source.get("vendor_name"),
            "total_amount": source.get("total_amount"),
        }