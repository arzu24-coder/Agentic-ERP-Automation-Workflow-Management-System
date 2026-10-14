"""PAN Verification activity."""

from __future__ import annotations

import re
from typing import Any

from app.activities.base import (
    BaseActivity,
    build_result,
)


class PANVerificationActivity(BaseActivity):

    activity_key = "pan_verification"

    PAN_PATTERN = re.compile(
        r"^[A-Z]{5}[0-9]{4}[A-Z]$"
    )

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:

        pan_number = (
            input_data.get("pan_number")
            or config.get("pan_number")
        )

        name = (
            input_data.get("name")
            or config.get("name")
        )

        # Required field validation
        if not pan_number:
            return build_result(
                False,
                error="'pan_number' is required",
                activity_key=self.activity_key,
            )

        # Normalize PAN
        pan_number = str(pan_number).strip().upper()

        # PAN format validation
        if not self.PAN_PATTERN.fullmatch(pan_number):
            return build_result(
                False,
                error="Invalid PAN format. Expected format: ABCDE1234F",
                activity_key=self.activity_key,
            )

        # Temporary/mock verification
        verification_result = {
            "verified": True,
            "pan_number": pan_number,
            "name": name,
        }

        return build_result(
            True,
            data=verification_result,
            activity_key=self.activity_key,
        )