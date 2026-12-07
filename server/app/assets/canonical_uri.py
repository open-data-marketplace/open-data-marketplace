"""Canonical technical identifiers; these never establish network connections."""

import re
from dataclasses import dataclass
from urllib.parse import quote, unquote, urlsplit


@dataclass(frozen=True)
class AssetUri:
    """Keep source identity separate from case-sensitive database identifiers."""

    canonical: str
    source_key: str
    schema: str
    table: str


def parse_mysql(value: str) -> AssetUri:
    # A canonical identifier has exactly two object segments and no connection secrets.
    try:
        if any(ord(char) < 32 or ord(char) == 127 for char in value):
            raise ValueError
        parts = urlsplit(value)
        if (
            parts.username is not None
            or parts.password is not None
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", parts.netloc)
            or parts.query
            or parts.fragment
            or "?" in value
            or "#" in value
        ):
            raise ValueError
        segments = parts.path.split("/")
        if len(segments) != 3 or segments[0] != "":
            raise ValueError
        decoded = []
        for segment in segments[1:]:
            if re.search(r"%(?![0-9a-fA-F]{2})", segment):
                raise ValueError
            identifier = unquote(segment, errors="strict")
            if (
                not identifier
                or identifier in {".", ".."}
                or any(ord(char) < 32 or char in "/\\" for char in identifier)
            ):
                raise ValueError
            decoded.append(identifier)
        schema, table = decoded
        canonical = f"mysql://{parts.netloc}/{quote(schema, safe='-._~')}/{quote(table, safe='-._~')}"
        return AssetUri(canonical, parts.netloc, schema, table)
    except (ValueError, UnicodeError):
        # Never echo a rejected URI: it may contain a connection password.
        raise ValueError(
            "Use mysql://source-system-code/database/table without credentials, query or fragment."
        ) from None


PARSERS = {"mysql": parse_mysql}


def parse_asset_uri(value: str) -> AssetUri:
    # Enable a technology only after its parsing and resolution rules are defined.
    scheme = value.partition(":")[0].lower()
    parser = PARSERS.get(scheme)
    if parser is None:
        raise ValueError("Unsupported asset URI scheme.")
    return parser(value)
