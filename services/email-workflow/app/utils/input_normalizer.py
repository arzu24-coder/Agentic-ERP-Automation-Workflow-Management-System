from typing import Any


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