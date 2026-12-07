"""Pinned official ODCS validation behind the interface used by revision services."""

import hashlib
import json
import re
from functools import lru_cache
from pathlib import Path
from typing import NoReturn, Protocol

from jsonschema import Draft201909Validator, FormatChecker
from pydantic import AnyUrl, AwareDatetime, JsonValue, TypeAdapter, ValidationError
from referencing import Registry
from referencing.exceptions import NoSuchResource

from app.data_use_contracts.revision_schemas import ValidationIssue

SCHEMA_SHA256 = "edb41f33ec46e84780e99872ab2bd67f074959d2bf3e9c9fc54e61f8982b0d93"
SCHEMA_REFERENCE = "https://github.com/bitol-io/open-data-contract-standard/blob/f0bdad95346905d500be5ef4b2c2d9b1d95223b7/schema/odcs-json-schema-v3.2.0.json"
SUPPORTED_VERSION = "v3.2.0"
URI_ADAPTER = TypeAdapter(AnyUrl)
DATETIME_ADAPTER = TypeAdapter(AwareDatetime)


def _uri_format(value: object) -> bool:
    # Pydantic validates absolute URLs; guards prevent its whitespace/percent normalization from hiding malformed URI text.
    if not isinstance(value, str):
        return True
    if re.fullmatch(
        r"[A-Za-z0-9:/?#\[\]@!$&'()*+,;=%._~-]+", value
    ) is None or re.search(r"%(?![0-9a-fA-F]{2})", value):
        return False
    URI_ADAPTER.validate_python(value)
    return True


def _datetime_format(value: object) -> bool:
    # Contract timestamps require a complete date/time and explicit timezone, never coercion from a numeric value.
    if not isinstance(value, str):
        return True
    if (
        re.fullmatch(
            r"\d{4}-\d{2}-\d{2}[Tt]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:[Zz]|[+-]\d{2}:\d{2})",
            value,
            re.ASCII,
        )
        is None
    ):
        return False
    DATETIME_ADAPTER.validate_python(value.upper())
    return True


class ODCSValidationService(Protocol):
    # Task 3 can extend the adapter without weakening the checked API boundary.
    schema_reference: str
    schema_sha256: str

    def pin_for(self, api_version: str) -> tuple[str, str]:
        """Identify the exact schema used for this historical or current document."""
        ...

    def validate(
        self, document: dict[str, JsonValue], api_version: str
    ) -> list[ValidationIssue]:
        """Return official-schema errors without exposing instance values."""
        ...


def _deny_remote_schema(uri: str) -> NoReturn:
    # A proposed document must never cause network or filesystem schema retrieval.
    raise NoSuchResource(ref=uri)


class PinnedODCSValidator:
    schema_reference = SCHEMA_REFERENCE
    schema_sha256 = SCHEMA_SHA256

    def __init__(self) -> None:
        # Validate the exact vendored release, rather than following a moving upstream schema.
        self.pins = {
            SUPPORTED_VERSION: (SCHEMA_REFERENCE, SCHEMA_SHA256),
            "v3.1.0": (
                "https://github.com/bitol-io/open-data-contract-standard/blob/b9d3ffc5aabe9e058afe4469cabe5a218fe9946d/schema/odcs-json-schema-v3.1.0.json",
                "2cb7dd6fe43344d2233e0406438622681dc3ebadcf8f0d606a15b40c8f6752c0",
            ),
        }
        # Optional jsonschema format extras are absent; existing Pydantic validators provide the required checks.
        formats = FormatChecker()
        formats.checks("uri", raises=(ValueError, ValidationError))(_uri_format)
        formats.checks("date-time", raises=(ValueError, ValidationError))(
            _datetime_format
        )
        self.validators: dict[str, Draft201909Validator] = {}
        for version, (_reference, digest) in self.pins.items():
            # Retain the previous pin so immutable v3.1 history is never rewritten during an upgrade.
            content = (
                Path(__file__)
                .with_name("odcs")
                .joinpath(f"odcs-{version}.json")
                .read_bytes()
            )
            if hashlib.sha256(content).hexdigest() != digest:
                raise RuntimeError("Pinned ODCS schema integrity check failed")
            schema = json.loads(content)
            Draft201909Validator.check_schema(schema)
            self.validators[version] = Draft201909Validator(
                schema,
                format_checker=formats,
                registry=Registry(retrieve=_deny_remote_schema),
            )

    def pin_for(self, api_version: str) -> tuple[str, str]:
        # Validation receipts must describe the selected schema, including retained historical versions.
        return self.pins[api_version]

    def validate(
        self, document: dict[str, JsonValue], api_version: str
    ) -> list[ValidationIssue]:
        # Version pinning is stricter than the standard's backward-compatible apiVersion enum.
        if (
            api_version not in self.validators
            or document.get("apiVersion") != api_version
        ):
            return [
                ValidationIssue(
                    layer="official",
                    code="ODCS_VERSION",
                    path="odcs_document.apiVersion",
                    message="Use supported apiVersion v3.2.0 (or retained v3.1.0)",
                )
            ]
        errors = sorted(
            self.validators[api_version].iter_errors(document),
            key=lambda error: tuple(str(part) for part in error.absolute_path),
        )
        return [
            ValidationIssue(
                layer="official",
                code="ODCS_SCHEMA",
                path="odcs_document"
                + "".join(f"/{part}" for part in error.absolute_path),
                message=f"Does not satisfy the official {error.validator} constraint",
            )
            for error in errors[:100]
        ]


@lru_cache(maxsize=1)
def get_odcs_validator() -> ODCSValidationService:
    # The active provider is a real integrity-checked official schema, never an accepting placeholder.
    return PinnedODCSValidator()
