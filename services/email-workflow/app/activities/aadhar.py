"""Aadhaar activity.

Accepts an Aadhaar number and returns extracted / verified details.

This first implementation is a STUB: it validates that the number is 12
digits and returns a hardcoded dummy response. The real integration
(sending the number to an AI / Aadhaar verification service and parsing
its reply) is marked with a TODO in :meth:`AadharActivity.run`.
"""

from __future__ import annotations

from typing import Any

from app.activities.base import BaseActivity, build_result


class AadharActivity(BaseActivity):
    """Resolve details for a supplied Aadhaar number."""

    activity_key = "aadhar"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        """Validate the Aadhaar number and return a dummy detail record."""

        payload = {
            **config,
            **input_data,
        }

        raw = payload.get("aadhaar_number")

        if not raw:
            return build_result(
                False,
                error="'aadhaar_number' is required for aadhar",
                activity_key=self.activity_key,
            )

        digits = "".join(ch for ch in str(raw) if ch.isdigit())

        if len(digits) != 12:
            return build_result(
                False,
                error="Aadhaar number must be 12 digits",
                activity_key=self.activity_key,
            )

        # TODO: verify `digits` against the government Aadhaar API and set
        # `verified` from its response instead of hardcoding it here.

        return build_result(
            True,
            data={
                "document_type": "aadhaar",
                "aadhaar_number": digits,
                "masked_aadhaar_number": f"XXXX XXXX {digits[-4:]}",
                "verified": True,
                "note": (
                    "stub response — Govt API verification "
                    "not implemented yet"
                ),
            },
            activity_key=self.activity_key,
        )
