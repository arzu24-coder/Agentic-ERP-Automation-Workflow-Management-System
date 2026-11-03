"""HTTP client for the existing (external) Invoice Model Service.

Phase 3 does NOT reimplement invoice extraction — it only calls the
already-existing model service over HTTP. The endpoint is configurable via
``INVOICE_MODEL_URL`` (see ``app/config.py``); never hardcode a host here.
"""

from __future__ import annotations

from typing import Any

import httpx


class InvoiceModelClient:
    """Thin HTTP adapter around the external invoice extraction model service."""

    def __init__(self, base_url: str, *, timeout: float = 60.0) -> None:
        if not base_url:
            raise ValueError("Invoice model URL is not configured (INVOICE_MODEL_URL)")
        self._base_url = base_url
        self._timeout = timeout

    async def extract(self, *, file_url: str, file_name: str | None = None) -> dict[str, Any]:
        """POST ``{file_url, file_name}`` to the model service and return its raw JSON body."""

        
        # ---------------------------------------------------------
        # 1. Download invoice file (supports S3, local, or HTTP URL)
        # ---------------------------------------------------------
        if str(file_url).strip().startswith("s3://"):
            from app.clients.s3_client import get_default_s3_client
            parts = str(file_url).strip()[5:].split("/", 1)
            s3_bucket = parts[0]
            s3_key = parts[1] if len(parts) > 1 else ""
            s3 = get_default_s3_client()
            resp = s3.get_object(Bucket=s3_bucket, Key=s3_key)
            file_bytes = resp["Body"].read()
        elif Path(str(file_url).strip()).is_file():
            file_bytes = Path(str(file_url).strip()).read_bytes()
        else:
            async with httpx.AsyncClient(
                timeout=self._timeout,
                follow_redirects=True,
            ) as client:

                file_response = await client.get(file_url)
                file_response.raise_for_status()

                file_bytes = file_response.content

            # ---------------------------------------------------------
            # 2. Determine filename
            # ---------------------------------------------------------
            if not file_name:
                file_name = file_url.split("/")[-1].split("?")[0]

            if not file_name:
                file_name = "invoice.pdf"

            # ---------------------------------------------------------
            # 3. Prepare multipart/form-data
            # ---------------------------------------------------------
            files = {
                "file": (
                    file_name,
                    file_bytes,
                    "application/pdf",
                )
            }

            data = {
                "doc_type": "",
                "model_used": "",
                "batch": "",
                "challan_no": "",
            }

            # ---------------------------------------------------------
            # 4. Send invoice to external Invoice Model Service
            # ---------------------------------------------------------
            response = await client.post(
                self._base_url,
                files=files,
                data=data,
            )

            response.raise_for_status()

            # ---------------------------------------------------------
            # 5. Return Invoice API response
            # ---------------------------------------------------------
            return response.json()
