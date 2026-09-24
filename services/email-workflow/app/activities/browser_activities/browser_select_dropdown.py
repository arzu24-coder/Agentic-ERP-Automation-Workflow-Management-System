"""Browser Select Dropdown Activity.

Selects one or more options from an HTML <select> element in an
existing browser session.
"""

from __future__ import annotations

from typing import Any

from app.activities.base import BaseActivity, build_result
from app.services.browser import browser_session_manager
from app.utils.input_normalizer import (
    normalize_int,
    normalize_required_string,
    normalize_selector,
    normalize_session_id,
    normalize_timeout,
)


VALID_SELECTION_TYPES = {
    "value",
    "label",
    "index",
}

DEFAULT_SELECT_BY = "value"


class BrowserSelectDropdownActivity(BaseActivity):
    """Select an option from a native HTML select element."""

    activity_key = "browser_select_dropdown"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:

        payload = {
            **config,
            **input_data,
        }

        try:
            # -------------------------------------------------
            # Session ID
            # -------------------------------------------------

            session_id = normalize_session_id(
                payload.get("session_id")
            )

            # -------------------------------------------------
            # Selector
            # -------------------------------------------------

            selector = normalize_selector(
                payload.get("selector")
            )

            # -------------------------------------------------
            # Select By
            # -------------------------------------------------

            select_by = normalize_required_string(
                payload.get("select_by"),
                field_name="select_by",
                default=DEFAULT_SELECT_BY,
            ).lower()

            if select_by not in VALID_SELECTION_TYPES:
                raise ValueError(
                    "select_by must be one of: "
                    "value, label, index"
                )

            # -------------------------------------------------
            # Timeout
            #
            # No activity-level default.
            # If omitted, use browser session default.
            # -------------------------------------------------

            timeout_ms = normalize_timeout(
                payload.get("timeout"),
                field_name="timeout",
                default=None,
            )

            # -------------------------------------------------
            # Execution Ownership
            # -------------------------------------------------

            execution_id = context.get(
                "__execution_id"
            )

            # -------------------------------------------------
            # Browser Session
            # -------------------------------------------------

            session = (
                browser_session_manager.get_session(
                    session_id,
                    execution_id=execution_id,
                )
            )

            # -------------------------------------------------
            # Locator
            # -------------------------------------------------

            locator = (
                session.page
                .locator(selector)
                .first
            )

            # -------------------------------------------------
            # Wait for Dropdown
            # -------------------------------------------------

            wait_kwargs: dict[str, Any] = {}

            if timeout_ms is not None:
                wait_kwargs["timeout"] = timeout_ms

            await locator.wait_for(
                state="attached",
                **wait_kwargs,
            )

            # -------------------------------------------------
            # Selection Arguments
            # -------------------------------------------------

            if select_by in {
                "value",
                "label",
            }:

                option = normalize_required_string(
                    payload.get("option"),
                    field_name="option",
                )

                if select_by == "value":
                    select_kwargs: dict[str, Any] = {
                        "value": option,
                    }

                else:
                    select_kwargs = {
                        "label": option,
                    }

            else:
                # ---------------------------------------------
                # Index
                # ---------------------------------------------

                index = normalize_int(
                    payload.get("index"),
                    field_name="index",
                    minimum=0,
                )

                select_kwargs = {
                    "index": index,
                }

            # -------------------------------------------------
            # Timeout
            # -------------------------------------------------

            if timeout_ms is not None:
                select_kwargs["timeout"] = timeout_ms

            # -------------------------------------------------
            # Select Option
            # -------------------------------------------------

            selected_values = (
                await locator.select_option(
                    **select_kwargs
                )
            )

            # -------------------------------------------------
            # Selected Labels
            # -------------------------------------------------

            selected_labels = (
                await locator
                .locator("option:checked")
                .all_text_contents()
            )

            # -------------------------------------------------
            # Result
            # -------------------------------------------------

            return build_result(
                True,
                data={
                    "session_id": session.session_id,
                    "selector": selector,
                    "select_by": select_by,
                    "option": payload.get("option"),
                    "index": payload.get("index"),
                    "selected_values": selected_values,
                    "selected_labels": [
                        label.strip()
                        for label in selected_labels
                    ],
                    "status": "DROPDOWN_SELECTED",
                    "url": session.page.url,
                    "title": await session.page.title(),
                },
                activity_key=self.activity_key,
            )

        except Exception as exc:

            return build_result(
                False,
                error=(
                    "Failed to select browser "
                    f"dropdown option: {exc}"
                ),
                activity_key=self.activity_key,
            )