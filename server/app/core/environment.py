"""Shared rules for deployment values, without loading files or requiring credentials."""

import os


def environment_value(name: str, default: str = "") -> str:
    # Empty deployment slots use defaults; preserve supplied credentials exactly.
    value = os.environ.get(name, "")
    return value if value.strip() else default


def required_environment_value(name: str) -> str:
    # Connection identities and persistent secrets must come from the operator.
    value = environment_value(name)
    if not value:
        raise RuntimeError(f"{name} is required; configure a nonblank value")
    return value


def normalize_boolean_value(value: str) -> str:
    """Normalize deployment boolean text without accepting malformed quoting."""
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
        value = value[1:-1].strip()
    return value.lower()
