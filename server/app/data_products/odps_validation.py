"""Validate the exact official ODPS schema before interpreting the Marketplace profile."""

import hashlib
import json
from functools import lru_cache
from itertools import islice
from math import isfinite
from pathlib import Path
from typing import Literal, NoReturn

import yaml
from jsonschema import Draft201909Validator, Draft202012Validator, FormatChecker
from jsonschema.exceptions import ValidationError as SchemaValidationError
from pydantic import JsonValue, TypeAdapter, ValidationError
from referencing import Registry
from referencing.exceptions import NoSuchResource
from yaml.events import AliasEvent
from yaml.nodes import ScalarNode

from app.data_products.declaration_errors import (
    DeclarationIssue,
    declaration_error,
    pointer,
)

SCHEMA_SHA256 = "b7eae1af15b3c6b18e5dffaa2119212acb38ec73286933c76d16c8712e0d90d1"
# Steward and table-only programmatic profiles are pinned alongside their typed request validation.
PROFILE_SCHEMA_SHA256 = (
    "2203dba3669b2de4c85d6033477125176626b783a00f075e8fe061a421e2b4f3"
)
SCHEMA_REFERENCE = "https://github.com/bitol-io/open-data-product-standard/blob/5f54a17296c3f294ea40c949a2a5ef268c20eb6b/schema/odps-json-schema-v1.1.0.json"
MAX_DOCUMENT_BYTES = 262144
MAX_DOCUMENT_DEPTH = 64
MAX_DOCUMENT_NODES = 10000
DOCUMENT = TypeAdapter(dict[str, JsonValue])


def deny_remote(uri: str) -> NoReturn:
    raise NoSuchResource(ref=uri)


def schema_error_paths(error: SchemaValidationError) -> list[str]:
    parts = list(error.absolute_path)
    if (
        error.validator == "required"
        and isinstance(error.instance, dict)
        and isinstance(error.validator_value, list)
    ):
        missing = [key for key in error.validator_value if key not in error.instance]
        if missing:
            return [pointer([*parts, key]) for key in missing]
    elif (
        error.validator == "additionalProperties"
        and isinstance(error.instance, dict)
        and isinstance(error.schema, dict)
    ):
        extra = sorted(set(error.instance) - set(error.schema.get("properties", {})))
        if extra:
            return [pointer([*parts, key]) for key in extra]
    return [pointer(parts)]


def schema_issues(
    errors: list[SchemaValidationError], code: str, path: str = ""
) -> list[DeclarationIssue]:
    issues: dict[str, DeclarationIssue] = {}
    for error in errors:
        for field in schema_error_paths(error):
            location = path.rstrip("/") + field
            issues.setdefault(
                location,
                DeclarationIssue(
                    code=code,
                    path=location,
                    message=f"Schema constraint: {error.validator}",
                ),
            )
            if len(issues) == 50:
                return list(issues.values())
    return list(issues.values())


class DeclarationLoader(yaml.SafeLoader):
    def __init__(self, stream):
        super().__init__(stream)
        self.depth = 0
        self.node_count = 0
        self.path = []
        self.paths = {}

    def compose_node(self, parent, index):
        # Aliases and anchors are unnecessary for a declaration and permit expansion/cycles.
        part = index.value if isinstance(index, ScalarNode) else index
        if part is not None:
            self.path.append(part)
        self.depth += 1
        self.node_count += 1
        try:
            if self.depth > MAX_DOCUMENT_DEPTH or self.node_count > MAX_DOCUMENT_NODES:
                raise declaration_error(
                    "Declaration exceeds depth or node limits",
                    "DECLARATION_COMPLEXITY",
                    pointer(self.path),
                )
            if self.check_event(AliasEvent) or getattr(
                self.peek_event(), "anchor", None
            ):
                raise declaration_error(
                    "YAML aliases and anchors are not supported",
                    "DECLARATION_PARSE",
                    pointer(self.path),
                )
            node = super().compose_node(parent, index)
            if node is None:
                raise declaration_error(
                    "Declaration requires a YAML node",
                    "DECLARATION_PARSE",
                    pointer(self.path),
                )
            self.paths[node] = pointer(self.path)
            if node.tag not in {
                "tag:yaml.org,2002:map",
                "tag:yaml.org,2002:seq",
                "tag:yaml.org,2002:str",
                "tag:yaml.org,2002:null",
                "tag:yaml.org,2002:bool",
                "tag:yaml.org,2002:int",
                "tag:yaml.org,2002:float",
            }:
                raise declaration_error(
                    "Only JSON-compatible YAML tags are supported",
                    "DECLARATION_PARSE",
                    pointer(self.path),
                )
            if (
                isinstance(node, ScalarNode)
                and node.tag == "tag:yaml.org,2002:float"
                and not isfinite(self.construct_yaml_float(node))
            ):
                raise declaration_error(
                    "Declaration numbers must be finite",
                    "DECLARATION_PARSE",
                    pointer(self.path),
                )
            return node
        finally:
            self.depth -= 1
            if part is not None:
                self.path.pop()

    def construct_mapping(self, node, deep=False):
        keys = set()
        for key, _value in node.value:
            value = self.construct_object(key, deep=deep)
            if not isinstance(value, str) or value in keys:
                path = self.paths[node].rstrip("/") + pointer(
                    [value if isinstance(value, str) else ""]
                )
                raise declaration_error(
                    "YAML keys must be unique strings", "DECLARATION_PARSE", path
                )
            keys.add(value)
        return super().construct_mapping(node, deep=deep)


@lru_cache(maxsize=1)
def validator() -> Draft201909Validator:
    raw = Path(__file__).with_name("odps").joinpath("odps-v1.1.0.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != SCHEMA_SHA256:
        raise RuntimeError("Pinned ODPS schema integrity check failed")
    schema = json.loads(raw)
    Draft201909Validator.check_schema(schema)
    return Draft201909Validator(
        schema, format_checker=FormatChecker(), registry=Registry(retrieve=deny_remote)
    )


@lru_cache(maxsize=4)
def profile_validator(
    kind: Literal["root", "port", "programmatic_root", "programmatic_port"],
) -> Draft202012Validator:
    raw = (
        Path(__file__)
        .with_name("odps")
        .joinpath("marketplace-profile-v1.json")
        .read_bytes()
    )
    if hashlib.sha256(raw).hexdigest() != PROFILE_SCHEMA_SHA256:
        raise RuntimeError("Pinned Marketplace profile schema integrity check failed")
    schema = {**json.loads(raw), "$ref": f"#/$defs/{kind}"}
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema, registry=Registry(retrieve=deny_remote))


def validate_profile(
    value: dict[str, JsonValue],
    kind: Literal["root", "port", "programmatic_root", "programmatic_port"],
    path: str,
) -> None:
    errors = list(islice(profile_validator(kind).iter_errors(value), 50))
    if errors:
        raise declaration_error(
            "Declaration does not satisfy Marketplace profile v1",
            "PUBLICATION_PROFILE",
            issues=schema_issues(errors, "PUBLICATION_PROFILE", path),
        )


def parse_declaration(
    value: dict[str, JsonValue] | str, *, family_public_id: str | None = None
) -> dict[str, JsonValue]:
    # Parse into JSON-only values, rejecting duplicate keys and unsafe YAML tags before any lookup.
    try:
        raw = (
            value
            if isinstance(value, str)
            else json.dumps(value, allow_nan=False, ensure_ascii=False)
        )
        encoded_size = len(raw.encode("utf-8"))
    except (ValueError, TypeError, RecursionError):
        raise declaration_error(
            "Publication declarations require finite acyclic JSON values",
            "DECLARATION_PARSE",
        ) from None
    if encoded_size > MAX_DOCUMENT_BYTES:
        raise declaration_error(
            "Publication declaration exceeds 256 KiB", "DECLARATION_SIZE"
        )
    try:
        # JSON objects retain their original JSON values; text is parsed safely under the same limits.
        loader = DeclarationLoader(raw)
        try:
            node = loader.get_single_node()
            result = loader.construct_document(node) if node is not None else None
        finally:
            loader.dispose()
        if not isinstance(value, str):
            result = value
        document = DOCUMENT.validate_python(result, strict=True)
        json.dumps(document, allow_nan=False)
    except (yaml.YAMLError, ValidationError, RecursionError, ValueError):
        raise declaration_error(
            "Declaration must be a safe JSON/YAML object with unique keys and JSON values",
            "DECLARATION_PARSE",
        ) from None
    if family_public_id is not None:
        # Application adapters supply trusted family identity before validating the complete official declaration.
        if "id" in document:
            raise declaration_error(
                "Omit id from this declaration. The application API assigns family identity on creation and resolves it from the Product path on updates.",
                "SERVER_MANAGED_ID",
                "/id",
            )
        document = {**document, "id": family_public_id}
    if document.get("apiVersion") != "v1.1.0":
        raise declaration_error(
            "Publication requires ODPS apiVersion v1.1.0",
            "STANDARD_VERSION",
            "/apiVersion",
        )
    errors = list(islice(validator().iter_errors(document), 50))
    if errors:
        raise declaration_error(
            "Declaration does not satisfy pinned ODPS 1.1.0",
            "ODPS_SCHEMA",
            issues=schema_issues(errors, "ODPS_SCHEMA"),
        )
    return document
