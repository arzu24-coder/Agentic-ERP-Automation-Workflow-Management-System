"""Browser Check Checkbox Activity.

Checks a checkbox in an existing browser session.
"""

from __future__ import annotations

from typing import Any

from app.activities.base import BaseActivity, build_result
from app.services.browser import browser_session_manager


MIN_TIMEOUT_MS = 1_000
MAX_TIMEOUT_MS = 300_000


def _as_int(value: Any, *, field_name: str) -> int:
    if isinstance(value, bool):
        raise ValueError(f"{field_name} must be an integer")

    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field_name} must be an integer") from exc


def _as_bool(value: Any, *, field_name: str) -> bool:
    if isinstance(value, bool):
        return value

    if isinstance(value, int) and value in (0, 1):
        return bool(value)

    if isinstance(value, str):
        normalized = value.strip().lower()

        if normalized in {"true", "1", "yes", "y", "on"}:
            return True

        if normalized in {"false", "0", "no", "n", "off"}:
            return False

    raise ValueError(f"{field_name} must be a boolean")


def _validate_required_string(
    value: Any,
    *,
    field_name: str,
) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(
            f"{field_name} is required and must be a non-empty string"
        )

    return value.strip()


class BrowserCheckCheckboxActivity(BaseActivity):
    """Check a checkbox in the current browser session."""

    activity_key = "browser_check_checkbox"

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
            # ---------------------------------------------
            # Session ID
            # ---------------------------------------------

            session_id = _validate_required_string(
                payload.get("session_id"),
                field_name="session_id",
            )

            # ---------------------------------------------
            # Selector
            # ---------------------------------------------

            selector = _validate_required_string(
                payload.get("selector"),
                field_name="selector",
            )

            # ---------------------------------------------
            # Timeout
            # ---------------------------------------------

            timeout_value = payload.get("timeout")
            timeout_ms: int | None = None

            if timeout_value is not None:
                timeout_ms = _as_int(
                    timeout_value,
                    field_name="timeout",
                )

                if not MIN_TIMEOUT_MS <= timeout_ms <= MAX_TIMEOUT_MS:
                    raise ValueError(
                        "timeout must be between "
                        "1000 and 300000 milliseconds"
                    )

            # ---------------------------------------------
            # Force
            # ---------------------------------------------

            force = _as_bool(
                payload.get("force", False),
                field_name="force",
            )

            # ---------------------------------------------
            # Get browser session
            # ---------------------------------------------

            execution_id = context.get("__execution_id")

            session = browser_session_manager.get_session(
                session_id,
                execution_id=execution_id,
            )

            locator = session.page.locator(selector).first

            # ---------------------------------------------
            # Wait for checkbox
            # ---------------------------------------------

            if timeout_ms is None:
                await locator.wait_for(
                    state="attached"
                )
            else:
                await locator.wait_for(
                    state="attached",
                    timeout=timeout_ms,
                )

            # ---------------------------------------------
            # Check checkbox
            # ---------------------------------------------

            check_kwargs: dict[str, Any] = {
                "force": force,
            }

            if timeout_ms is not None:
                check_kwargs["timeout"] = timeout_ms

            await locator.check(**check_kwargs)

            # ---------------------------------------------
            # Verify
            # ---------------------------------------------

            checked = await locator.is_checked()

            if not checked:
                raise RuntimeError(
                    "Checkbox check operation completed, "
                    "but the checkbox is still not checked"
                )

            # ---------------------------------------------
            # Result
            # ---------------------------------------------

            return build_result(
                True,
                data={
                    "session_id": session.session_id,
                    "selector": selector,
                    "checked": checked,
                    "status": "CHECKED",
                    "url": session.page.url,
                    "title": await session.page.title(),
                    "force": force,
                },
                activity_key=self.activity_key,
            )

        except Exception as exc:
            return build_result(
                False,
                error=f"Failed to check checkbox: {exc}",
                activity_key=self.activity_key,
            )