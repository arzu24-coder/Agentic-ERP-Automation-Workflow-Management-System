from __future__ import annotations

from typing import Any

from app.utils.constants import SUPPORTED_BROWSERS

# ============================================================
# Integer
# ============================================================

def normalize_int(
    value: Any,
    field_name: str,
    default: int | None = None,
    minimum: int | None = None,
    maximum: int | None = None,
) -> int | None:
    """
    Normalize a value that should be an integer.

    Handles:
        500      -> 500
        "500"    -> 500
        None     -> default
        ""       -> default

    Rejects:
        True / False
        "abc"
        invalid numeric values

    Also validates minimum and maximum when provided.
    """

    # Frontend sends null
    if value is None:
        value = default

    # No value and no default
    if value is None:
        return None

    # bool is technically a subclass of int in Python.
    # Therefore explicitly reject it.
    if isinstance(value, bool):
        raise ValueError(
            f"{field_name} must be an integer"
        )

    # Frontend number fields may arrive as strings.
    if isinstance(value, str):
        value = value.strip()

        # Empty number field from frontend
        if not value:
            value = default

            if value is None:
                return None

    try:
        value = int(value)

    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"{field_name} must be an integer"
        ) from exc

    if minimum is not None and value < minimum:
        raise ValueError(
            f"{field_name} must be >= {minimum}"
        )

    if maximum is not None and value > maximum:
        raise ValueError(
            f"{field_name} must be <= {maximum}"
        )

    return value

# ============================================================
# Float
# ============================================================

def normalize_float(
    value: Any,
    field_name: str,
    default: float | None = None,
    minimum: float | None = None,
    maximum: float | None = None,
) -> float | None:
    """
    Normalize a value that should be a float.

    Examples:

        10       -> 10.0
        "10.5"   -> 10.5
        None     -> default
        ""       -> default
    """

    if value is None:
        value = default

    if value is None:
        return None

    if isinstance(value, bool):
        raise ValueError(
            f"{field_name} must be a number"
        )

    if isinstance(value, str):

        value = value.strip()

        if not value:
            value = default

            if value is None:
                return None

    try:
        value = float(value)

    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"{field_name} must be a number"
        ) from exc

    if minimum is not None and value < minimum:
        raise ValueError(
            f"{field_name} must be >= {minimum}"
        )

    if maximum is not None and value > maximum:
        raise ValueError(
            f"{field_name} must be <= {maximum}"
        )

    return value


# ============================================================
# Boolean
# ============================================================

def normalize_bool(
    value: Any,
    field_name: str,
    default: bool | None = None,
) -> bool | None:
    """
    Normalize frontend boolean values.

    Supported:

        true
        false
        "true"
        "false"
        1
        0
        "1"
        "0"
        yes
        no
        on
        off

    None / empty string -> default
    """

    if value is None:
        return default

    if isinstance(value, bool):
        return value

    if isinstance(value, int):

        if value == 1:
            return True

        if value == 0:
            return False

    if isinstance(value, str):

        normalized = value.strip().lower()

        if not normalized:
            return default

        if normalized in {
            "true",
            "1",
            "yes",
            "y",
            "on",
        }:
            return True

        if normalized in {
            "false",
            "0",
            "no",
            "n",
            "off",
        }:
            return False

    raise ValueError(
        f"{field_name} must be a boolean"
    )

# ============================================================
# String
# ============================================================

def normalize_string(
    value: Any,
    field_name: str,
    default: str | None = None,
    required: bool = False,
) -> str | None:
    """
    Normalize string values.

    Handles:

        " abc " -> "abc"
        None    -> default
        ""      -> default

    If required=True, None/empty values raise an error.
    """

    if value is None:
        value = default

    if isinstance(value, str):
        value = value.strip()

        if not value:
            value = default

    if value is None:

        if required:
            raise ValueError(
                f"{field_name} is required and must be "
                "a non-empty string"
            )

        return None

    if not isinstance(value, str):
        raise ValueError(
            f"{field_name} must be a string"
        )

    return value


# ============================================================
# Required String
# ============================================================

def normalize_required_string(
    value: Any,
    field_name: str,
) -> str:
    """
    Normalize and validate a required string.
    """

    result = normalize_string(
        value,
        field_name=field_name,
        required=True,
    )

    # Required=True guarantees a string.
    return result  # type: ignore[return-value]


# ============================================================
# Enum / Choice
# ============================================================

def normalize_choice(
    value: Any,
    field_name: str,
    choices: set[str] | list[str] | tuple[str, ...],
    default: str | None = None,
    lowercase: bool = True,
) -> str | None:
    """
    Normalize and validate a string choice.

    Example:

        normalize_choice(
            "LEFT",
            "button",
            {"left", "middle", "right"},
            default="left",
        )

        -> "left"
    """

    if value is None:
        value = default

    if isinstance(value, str):

        value = value.strip()

        if not value:
            value = default

    if value is None:
        return None

    if not isinstance(value, str):
        raise ValueError(
            f"{field_name} must be a string"
        )

    if lowercase:
        value = value.lower()

    allowed = set(choices)

    if value not in allowed:
        choices_text = ", ".join(
            sorted(allowed)
        )

        raise ValueError(
            f"{field_name} must be one of: "
            f"{choices_text}"
        )

    return value


# ============================================================
# Timeout
# ============================================================

def normalize_timeout(
    value: Any,
    field_name: str = "timeout",
    default: int | None = 30_000,
    minimum: int = 1_000,
    maximum: int = 300_000,
) -> int | None :
    """
    Normalize a browser timeout in milliseconds.
    """

    result = normalize_int(
        value,
        field_name=field_name,
        default=default,
        minimum=minimum,
        maximum=maximum,
    )

    # Default is guaranteed to produce an int.
    return result  # type: ignore[return-value]


# ============================================================
# Browser Session ID
# ============================================================

def normalize_session_id(
    value: Any,
) -> str:
    """
    Validate a browser session ID.
    """

    return normalize_required_string(
        value,
        field_name="session_id",
    )


# ============================================================
# Selector
# ============================================================

def normalize_selector(
    value: Any,
) -> str:
    """
    Validate a Playwright selector.
    """

    return normalize_required_string(
        value,
        field_name="selector",
    )


# ============================================================
# Mouse Button
# ============================================================

SUPPORTED_MOUSE_BUTTONS = {
    "left",
    "middle",
    "right",
}


def normalize_button(
    value: Any,
    default: str = "left",
) -> str:
    """
    Normalize and validate Playwright mouse button.
    """

    result = normalize_choice(
        value,
        field_name="button",
        choices=SUPPORTED_MOUSE_BUTTONS,
        default=default,
        lowercase=True,
    )

    return result  # type: ignore[return-value]


# ============================================================
# Browser
# ============================================================

def normalize_browser(
    value: Any,
    field_name: str = "browser",
    default: str = "chromium",
) -> str:
    """
    Normalize and validate browser name.

    Supported browsers:
        chromium
        firefox
        webkit
    """

    return normalize_choice(
        value,
        field_name=field_name,
        choices=SUPPORTED_BROWSERS,
        default=default,
        lowercase=True,
    )


# ============================================================
# Viewport
# ============================================================

def normalize_viewport_width(
    value: Any,
    field_name: str = "viewport_width",
    default: int = 1280,
) -> int:
    """
    Normalize browser viewport width.
    """

    result = normalize_int(
        value,
        field_name=field_name,
        default=default,
        minimum=320,
        maximum=7680,
    )

    return result  # type: ignore[return-value]


def normalize_viewport_height(
    value: Any,
    field_name: str = "viewport_height",
    default: int = 720,
) -> int:
    """
    Normalize browser viewport height.
    """

    result = normalize_int(
        value,
        field_name=field_name,
        default=default,
        minimum=240,
        maximum=4320,
    )

    return result  # type: ignore[return-value]


# ============================================================
# Headless
# ============================================================

def normalize_headless(
    value: Any,
    default: bool = True,
) -> bool:
    """
    Normalize browser headless option.
    """

    result = normalize_bool(
        value,
        field_name="headless",
        default=default,
    )

    return result  # type: ignore[return-value]

SUPPORTED_WAIT_UNTIL = {
    "load",
    "domcontentloaded",
    "networkidle",
    "commit",
}


def normalize_wait_until(
    value: Any,
    field_name: str = "wait_until",
    default: str = "load",
) -> str:
    """
    Normalize and validate Playwright wait_until value.
    """

    return normalize_choice(
        value,
        field_name=field_name,
        choices=SUPPORTED_WAIT_UNTIL,
        default=default,
        lowercase=True,
    )