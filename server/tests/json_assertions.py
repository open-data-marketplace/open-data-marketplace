from pydantic import JsonValue


def json_object(value: JsonValue | None) -> dict[str, JsonValue]:
    assert isinstance(value, dict)
    return value


def json_list(value: JsonValue | None) -> list[JsonValue]:
    assert isinstance(value, list)
    return value


def json_string(value: JsonValue | None) -> str:
    assert isinstance(value, str)
    return value


def json_number(value: JsonValue | None) -> int | float:
    assert isinstance(value, (int, float)) and not isinstance(value, bool)
    return value


def json_bool(value: JsonValue | None) -> bool:
    assert isinstance(value, bool)
    return value
