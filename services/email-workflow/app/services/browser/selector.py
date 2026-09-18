"""Reusable selector resolution for browser activities.

This module converts a serializable target definition into a Playwright
Locator. Playwright objects never leave the browser worker/activity process.
"""

from __future__ import annotations

from typing import Any

from playwright.async_api import Locator, Page


SUPPORTED_STRATEGIES = {
    "css",
    "xpath",
    "text",
    "label",
    "placeholder",
    "role",
    "test_id",
    "attribute",
}


def _required_string(
    value: Any,
    field_name: str,
) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(
            f"{field_name} is required and must be a non-empty string"
        )

    return value.strip()


def validate_target(
    target: Any,
) -> dict[str, Any]:
    """Validate and normalize a selector target.

    Supported forms:

    {
        "strategy": "css",
        "value": "#username"
    }

    {
        "strategy": "xpath",
        "value": "//button[text()='Login']"
    }

    {
        "strategy": "text",
        "value": "Login"
    }

    {
        "strategy": "label",
        "value": "Email or phone"
    }

    {
        "strategy": "placeholder",
        "value": "Email or phone"
    }

    {
        "strategy": "role",
        "role": "button",
        "name": "Next"
    }

    {
        "strategy": "test_id",
        "value": "login-button"
    }

    {
        "strategy": "attribute",
        "name": "data-testid",
        "value": "login-button"
    }
    """

    if isinstance(target, str):
        return {
            "strategy": "css",
            "value": target.strip(),
        }

    if not isinstance(target, dict):
        raise ValueError(
            "target must be a selector string or an object"
        )

    strategy = target.get("strategy", "css")

    if not isinstance(strategy, str):
        raise ValueError(
            "target.strategy must be a string"
        )

    strategy = strategy.strip().lower()

    if strategy not in SUPPORTED_STRATEGIES:
        raise ValueError(
            "Unsupported selector strategy "
            f"'{strategy}'. Supported strategies: "
            f"{', '.join(sorted(SUPPORTED_STRATEGIES))}"
        )

    normalized = dict(target)
    normalized["strategy"] = strategy

    if strategy in {
        "css",
        "xpath",
        "text",
        "label",
        "placeholder",
        "test_id",
    }:
        normalized["value"] = _required_string(
            target.get("value"),
            "target.value",
        )

    elif strategy == "role":
        normalized["role"] = _required_string(
            target.get("role"),
            "target.role",
        )

        name = target.get("name")

        if name is not None:
            normalized["name"] = _required_string(
                name,
                "target.name",
            )

    elif strategy == "attribute":
        normalized["name"] = _required_string(
            target.get("name"),
            "target.name",
        )

        normalized["value"] = _required_string(
            target.get("value"),
            "target.value",
        )

    return normalized


def resolve_locator(
    page: Page,
    target: Any,
) -> Locator:
    """Convert a serializable target into a Playwright Locator."""

    target = validate_target(target)

    strategy = target["strategy"]

    if strategy == "css":
        return page.locator(
            target["value"]
        )

    if strategy == "xpath":
        return page.locator(
            f"xpath={target['value']}"
        )

    if strategy == "text":
        return page.get_by_text(
            target["value"]
        )

    if strategy == "label":
        return page.get_by_label(
            target["value"]
        )

    if strategy == "placeholder":
        return page.get_by_placeholder(
            target["value"]
        )

    if strategy == "role":
        if "name" in target:
            return page.get_by_role(
                target["role"],
                name=target["name"],
            )

        return page.get_by_role(
            target["role"]
        )

    if strategy == "test_id":
        return page.get_by_test_id(
            target["value"]
        )

    if strategy == "attribute":
        name = target["name"]
        value = target["value"]

        return page.locator(
            f'[{name}="{value}"]'
        )

    raise ValueError(
        f"Unsupported selector strategy: {strategy}"
    )


async def get_locator_metadata(
    locator: Locator,
) -> dict[str, Any]:
    """Return useful serializable information about one element."""

    return await locator.evaluate(
        """
        (element) => {
            const attributes = {};

            for (const attr of element.attributes) {
                attributes[attr.name] = attr.value;
            }

            return {
                tag: element.tagName.toLowerCase(),
                id: element.id || null,
                name: element.getAttribute("name"),
                type: element.getAttribute("type"),
                role: element.getAttribute("role"),
                aria_label: element.getAttribute("aria-label"),
                placeholder: element.getAttribute("placeholder"),
                text: (element.innerText || element.textContent || "")
                    .trim()
                    .slice(0, 500),
                value: element.value !== undefined
                    ? element.value
                    : null,
                attributes: attributes
            };
        }
        """
    )


async def is_visible(
    locator: Locator,
) -> bool:
    try:
        return await locator.is_visible()
    except Exception:
        return False


async def is_enabled(
    locator: Locator,
) -> bool:
    try:
        return await locator.is_enabled()
    except Exception:
        return False

