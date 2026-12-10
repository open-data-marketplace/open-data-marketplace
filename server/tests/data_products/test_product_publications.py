"""Publication declaration and compatibility rules are checked without a database."""

import asyncio
import json
from copy import deepcopy
from pathlib import Path

import pytest
from fastapi import HTTPException
from pydantic import JsonValue, TypeAdapter, ValidationError

from app.agent.tools import publication_instruction, tool_registry
from app.data_products.declaration_errors import (
    DeclarationIssue,
    declaration_error,
    public_declaration_issues,
)
from app.data_products.odps_validation import (
    MAX_DOCUMENT_BYTES,
    parse_declaration,
    profile_validator,
    validate_profile,
    validator,
)
from app.data_products.publication_schemas import (
    PortProfile,
    ProgrammaticPortProfile,
    ProgrammaticRootProfile,
    PublicationRequest,
    PublishRequest,
    RootProfile,
    semantic_version,
)
from app.data_products.publication_service import (
    compatible,
    extension,
    metadata_only_declaration,
    same_schema_value,
    set_asset_change_motivation,
)
from app.data_products.release_compatibility import document_changes
from app.mcp.tools import mcp


def test_catalog_declaration_validates_table_and_column_membership():
    # Keep catalog table/column coverage independent of retired design prose.
    yaml = """apiVersion: v1.1.0
kind: DataProduct
id: 8a4e7623-55dd-4c6d-a339-cda17f15aa75
name: Customer profile
version: 1.0.0
domain: Customer
type: subject-oriented
description:
  purpose: Customer identifiers for approved analytical use.
status: active
team:
  members:
    - username: customer.owner
      role: owner
customProperties:
  - property: marketplace
    vendor: marketplace
    value:
      profile: marketplace-publishing-v1
      domain_id: 7
      environment: catalog
      owner_reference_kind: username
      update_frequency: daily
outputPorts:
  - name: customers
    customProperties:
      - property: marketplace
        vendor: marketplace
        value:
          profile: marketplace-publishing-v1
          elements:
            - logical_name: customer
              kind: table
              qualified_name: mysql://warehouse/customer
            - logical_name: customer_id
              kind: column
              qualified_name: mysql://warehouse/customer/customer_id
              parent: customer
"""
    document = parse_declaration(yaml)
    root = extension(document["customProperties"])
    assert "data_format" not in root
    assert RootProfile.model_validate(root).data_format == "structured"
    explicit = deepcopy(document)
    explicit_root = extension(explicit["customProperties"])
    explicit_root["data_format"] = "structured"
    validate_profile(explicit_root, "root", "/customProperties")
    assert RootProfile.model_validate(explicit_root).data_format == "structured"
    assert all(
        change.category == "metadata" for change in document_changes(document, explicit)
    )
    ports = document["outputPorts"]
    assert isinstance(ports, list) and isinstance(ports[0], dict)
    port = PortProfile.model_validate(extension(ports[0]["customProperties"]))
    assert {element.kind for element in port.elements} == {"table", "column"}


@pytest.mark.parametrize(
    "value",
    ["0.1.0", "1.01.0", "1.0.0-dev", "1.0.0+build", "1.0", "1.0.0\n", "2147483648.0.0"],
)
def test_reject_non_normal_versions(value):
    with pytest.raises(ValueError):
        semantic_version(value)


def test_semantic_versions_are_numeric_not_lexicographic():
    assert semantic_version("1.10.2") > semantic_version("1.9.20")


@pytest.mark.parametrize(
    "raw",
    [
        "apiVersion: v1.1.0\nkind: DataProduct\nid: x\nid: y",
        "apiVersion: v1.1.0\nkind: DataProduct\nid: &a abc",
        "apiVersion: v1.1.0\nkind: DataProduct\nid: !!python/object:object {}",
        "apiVersion: v1.1.0\nkind: DataProduct\nid: 1",
        "apiVersion: v1.1.0\nkind: DataProduct\nid: x\nx-marketplace: {}",
        "apiVersion: v1.0.0\nkind: DataProduct\nid: x",
    ],
)
def test_safe_yaml_and_official_schema_fail_closed(raw):
    with pytest.raises(HTTPException) as error:
        parse_declaration(raw)
    assert isinstance(error.value.detail, dict)
    assert error.value.status_code == 422


def test_pinned_standard_and_real_custom_property_extension():
    assert validator()
    document = {
        "apiVersion": "v1.1.0",
        "kind": "DataProduct",
        "id": "family",
        "customProperties": [
            {
                "property": "marketplace",
                "vendor": "marketplace",
                "value": {"profile": "marketplace-publishing-v1"},
            }
        ],
    }
    assert parse_declaration(document) == document


def test_public_diagnostics_keep_approved_profile_paths_without_rejected_values():
    # Schema diagnostics may name attacker-supplied keys; the public projection must never echo them.
    with pytest.raises(HTTPException) as rejected:
        validate_profile(
            {
                "profile": "SECRET-PROFILE",
                "domain_id": "SECRET-SQL",
                "SECRET-PASSWORD": "SECRET-PROVIDER",
            },
            "root",
            "/customProperties/0/value",
        )
    issues = public_declaration_issues(rejected.value)
    paths = {issue.path for issue in issues}
    assert "/customProperties/0/value/profile" in paths
    assert "/customProperties/0/value/domain_id" in paths
    assert "/" in paths
    assert "SECRET" not in json.dumps([issue.model_dump() for issue in issues])


@pytest.mark.parametrize(
    "path",
    [
        "/customProperties/0/value/profile/SECRET",
        "/customProperties/0/value/SECRET",
        "/outputPorts/0/customProperties/0/value/elements/0/schema/SECRET",
        "/team/members/0/SECRET",
        "/customProperties/٠/value/profile",
        "/customProperties/000/value/profile",
    ],
)
def test_unapproved_or_lookalike_diagnostic_locations_are_not_reflected(path):
    # Approved locations are a finite field vocabulary, not arbitrary JSON pointers with a trusted prefix.
    error = declaration_error(
        "SECRET",
        "PUBLICATION_PROFILE",
        issues=[
            DeclarationIssue(code="PUBLICATION_PROFILE", path=path, message="SECRET")
        ],
    )
    issues = public_declaration_issues(error)
    assert [issue.path for issue in issues] == ["/"]
    assert "SECRET" not in issues[0].model_dump_json()


def test_public_diagnostics_bound_and_deduplicate_locations():
    # A hostile issue list cannot create an unbounded protocol response or repeat one location indefinitely.
    error = declaration_error(
        "SECRET",
        "PUBLICATION_PROFILE",
        issues=[
            DeclarationIssue(
                code="PUBLICATION_PROFILE",
                path=f"/outputPorts/{index}/customProperties/0/value/elements/0/qualified_name",
                message="SECRET",
            )
            for index in range(100)
        ],
    )
    issues = public_declaration_issues(error)
    assert len(issues) == 20
    assert (
        issues[0].path
        == "/outputPorts/0/customProperties/0/value/elements/0/qualified_name"
    )
    assert "SECRET" not in json.dumps([issue.model_dump() for issue in issues])


@pytest.mark.parametrize(
    ("raw", "code", "path"),
    [
        ("kind: DataProduct\nkind: DataProduct", "DECLARATION_PARSE", "/kind"),
        ('{"kind":"DataProduct","kind":"DataProduct"}', "DECLARATION_PARSE", "/kind"),
        (
            "apiVersion: v1.0.0\nkind: DataProduct\nid: family",
            "STANDARD_VERSION",
            "/apiVersion",
        ),
        ("a: " + "[" * 65 + "0" + "]" * 65, "DECLARATION_COMPLEXITY", "/a"),
        (
            "a: [" + ",".join("0" for _ in range(10001)) + "]",
            "DECLARATION_COMPLEXITY",
            "/a",
        ),
        ("id: !!python/object:object {}", "DECLARATION_PARSE", "/id"),
    ],
)
def test_parser_has_bounded_stable_field_errors(raw, code, path):
    with pytest.raises(HTTPException) as error:
        parse_declaration(raw)
    detail = TypeAdapter(dict[str, JsonValue]).validate_python(error.value.detail)
    assert detail["code"] == code
    issues = detail["issues"]
    assert isinstance(issues, list) and isinstance(issues[0], dict)
    issue_path = issues[0]["path"]
    assert isinstance(issue_path, str) and issue_path.startswith(path)
    assert issues[0]["code"] == code


def test_json_and_yaml_use_identical_business_values_without_yaml_coercion():
    value = {
        "apiVersion": "v1.1.0",
        "kind": "DataProduct",
        "id": "family",
        "customProperties": [
            {"property": "example", "value": {"enabled": "on", "date": "2026-10-31"}}
        ],
    }
    assert parse_declaration(json.dumps(value)) == parse_declaration(value) == value


def test_all_complete_examples_validate_against_both_pinned_local_schemas():
    folder = (
        Path(__file__).resolve().parents[3] / "docs/design/publishing-examples-odps"
    )
    examples = list(folder.glob("*.yaml"))
    assert len(examples) == 4
    for path in examples:
        doc = parse_declaration(path.read_text())
        validate_profile(
            extension(doc["customProperties"]), "root", "/customProperties"
        )
        ports = doc["outputPorts"]
        assert isinstance(ports, list)
        for port in ports:
            assert isinstance(port, dict)
            validate_profile(
                extension(port["customProperties"]), "port", "/outputPorts"
            )


def test_profile_missing_fields_have_distinct_document_paths():
    with pytest.raises(HTTPException) as error:
        validate_profile(
            {"profile": "marketplace-publishing-v1"},
            "root",
            "/customProperties/0/value",
        )
    detail = TypeAdapter(dict[str, JsonValue]).validate_python(error.value.detail)
    issues = detail["issues"]
    assert isinstance(issues, list)
    paths = {
        issue["path"]
        for issue in issues
        if isinstance(issue, dict) and isinstance(issue["path"], str)
    }
    assert paths == {
        "/customProperties/0/value/domain_id",
        "/customProperties/0/value/environment",
        "/customProperties/0/value/owner_reference_kind",
        "/customProperties/0/value/update_frequency",
    }


@pytest.mark.parametrize("raw", ["a: .nan", "a: .inf", "a: 2026-10-31", "a: \ud800"])
def test_non_json_yaml_values_are_structured_parse_failures(raw):
    with pytest.raises(HTTPException) as error:
        parse_declaration(raw)
    detail = TypeAdapter(dict[str, JsonValue]).validate_python(error.value.detail)
    assert detail["code"] == "DECLARATION_PARSE"


def test_parser_enforces_exact_256_kib_encoded_size_boundary():
    doc = {
        "apiVersion": "v1.1.0",
        "kind": "DataProduct",
        "id": "family",
        "customProperties": [{"property": "payload", "value": ""}],
    }
    raw = json.dumps(doc)
    padding = "x" * (MAX_DOCUMENT_BYTES - len(raw.encode("utf-8")))
    doc["customProperties"][0]["value"] = padding
    accepted = json.dumps(doc)
    assert len(accepted.encode("utf-8")) == MAX_DOCUMENT_BYTES
    assert parse_declaration(accepted) == doc
    with pytest.raises(HTTPException) as error:
        parse_declaration(accepted + " ")
    detail = TypeAdapter(dict[str, JsonValue]).validate_python(error.value.detail)
    assert detail["code"] == "DECLARATION_SIZE"


def test_schema_number_equivalence_does_not_confuse_booleans_with_numbers():
    assert same_schema_value({"precision": 10}, {"precision": 10.0})
    assert not same_schema_value({"nullable": False}, {"nullable": 0})
    assert not same_schema_value([True], [1])
    assert not same_schema_value({"precision": 10}, {"precision": "10"})


def test_local_profile_schema_matches_typed_models_and_preserves_vendor_extensions():
    schema = TypeAdapter(dict[str, JsonValue]).validate_python(
        profile_validator("root").schema
    )
    definitions = schema["$defs"]
    assert isinstance(definitions, dict)
    for kind, model in (("root", RootProfile), ("port", PortProfile)):
        generated = model.model_json_schema()
        generated.pop("$defs", None)
        assert definitions[kind] == generated
    value: list[JsonValue] = [
        {
            "property": "other",
            "vendor": "example",
            "value": {"sql": "DROP TABLE users"},
        },
        {
            "property": "marketplace",
            "vendor": "marketplace",
            "value": {"profile": "marketplace-publishing-v1"},
        },
    ]
    assert extension(value) == {"profile": "marketplace-publishing-v1"}
    with pytest.raises(HTTPException):
        extension([value[1], value[1]])


@pytest.mark.parametrize("kind", ["database", "schema"])
def test_container_output_kinds_validate_in_both_profile_representations(kind):
    value = {
        "profile": "marketplace-publishing-v1",
        "elements": [
            {
                "logical_name": "reporting",
                "kind": kind,
                "qualified_name": "mysql://reporting",
            }
        ],
    }
    validate_profile(value, "port", "/outputPorts/0")
    parsed = PortProfile.model_validate(value)
    assert len(parsed.elements) == 1 and parsed.elements[0].kind == kind


def test_asset_change_reason_reuses_declaration_without_mutating_other_metadata():
    document: dict[str, JsonValue] = {
        "description": {"purpose": "Unchanged purpose"},
        "customProperties": [{"property": "other", "value": "Preserve"}],
    }
    set_asset_change_motivation(document, "Reporting extension")
    assert document["description"] == {"purpose": "Unchanged purpose"}
    assert document["customProperties"] == [
        {"property": "other", "value": "Preserve"},
        {
            "property": "assetChangeMotivation",
            "vendor": "marketplace",
            "value": "Reporting extension",
        },
    ]
    set_asset_change_motivation(document, None)
    assert document["customProperties"] == [{"property": "other", "value": "Preserve"}]


def test_publication_context_and_target_cannot_be_spoofed():
    for field in [
        "publication_method",
        "channel",
        "actor_user_id",
        "actor_agent_id",
        "major_version",
    ]:
        with pytest.raises(ValidationError):
            PublishRequest.model_validate(
                {"declaration": {}, "confirmed": True, field: "programmatic"}
            )
    with pytest.raises(ValidationError):
        PublicationRequest(declaration={}, family_id=1)
    with pytest.raises(ValidationError):
        PublicationRequest(
            declaration={}, family_id=1, predecessor_id=2, data_product_id=3
        )
    with pytest.raises(ValidationError):
        PublishRequest.model_validate({"declaration": {}, "confirmed": False})


@pytest.mark.parametrize(
    "edit, metadata_only",
    [
        ("descriptions", True),
        ("label", True),
        ("schema_assertion", False),
        ("output_binding", False),
        ("input_binding", False),
        ("port_added", False),
        ("port_renamed", False),
        ("port_contract", False),
        ("version_only", False),
    ],
)
def test_metadata_detection_never_hides_interface_edits(edit, metadata_only):
    profile = {
        "property": "marketplace",
        "vendor": "marketplace",
        "value": {
            "profile": "marketplace-publishing-v1",
            "elements": [
                {"kind": "table", "qualified_name": "mysql://warehouse/customers"}
            ],
        },
    }
    original = {
        "name": "Customer Product",
        "version": "1.0.0",
        "outputPorts": [{"name": "out", "customProperties": [deepcopy(profile)]}],
        "inputPorts": [{"name": "upstream", "customProperties": [deepcopy(profile)]}],
    }
    revised = deepcopy(original)
    revised["version"] = "1.0.1"
    output = revised["outputPorts"][0]
    element = output["customProperties"][0]["value"]["elements"][0]
    if edit == "descriptions":
        revised["name"] = "Clarified Product"
        output["description"] = "Clarified output"
        element["description"] = "Clarified Asset"
    elif edit == "label":
        element["logical_name"] = "Documented table label"
    elif edit == "schema_assertion":
        element["schema"] = {"constraints": []}
    elif edit == "output_binding":
        element["qualified_name"] = "mysql://warehouse/other"
    elif edit == "input_binding":
        revised["inputPorts"][0]["customProperties"][0]["value"]["elements"][0][
            "qualified_name"
        ] = "mysql://upstream/other"
    elif edit == "port_added":
        revised["outputPorts"].append({**deepcopy(output), "name": "other"})
    elif edit == "port_renamed":
        output["name"] = "renamed"
    elif edit == "port_contract":
        output["format"] = "parquet"
    assert (
        metadata_only_declaration(original, revised, programmatic=True) is metadata_only
    )


def baseline():
    return {
        "elements": {
            "out/table": {
                "asset_id": 1,
                "kind": "table",
                "parent": None,
                "qualified_name": "mysql://s/db/t",
                "catalog_name": "table",
                "metadata": {
                    "primary_key": ["id"],
                    "foreign_keys": [],
                    "indexes": [],
                    "constraints": [],
                },
            },
            "out/id": {
                "asset_id": 2,
                "kind": "column",
                "parent": "table",
                "qualified_name": "mysql://s/db/t/id",
                "catalog_name": "id",
                "attributes": {
                    "native_type": "decimal(10,2)",
                    "precision": 10,
                    "scale": 2,
                    "nullable": False,
                },
                "metadata": {
                    "constraints": [],
                    "column_key": "",
                    "column_default": None,
                },
            },
        },
        "inputs": {},
        "relationships": [
            {
                "type": "contains",
                "source_asset_id": 1,
                "target_asset_id": 2,
                "metadata": None,
            }
        ],
    }


@pytest.mark.parametrize(
    "field,value",
    [
        ("native_type", "varchar(100)"),
        ("precision", 11),
        ("scale", 3),
        ("nullable", True),
    ],
)
def test_existing_column_changes_require_major_even_if_apparently_widening(
    field, value
):
    old = baseline()
    changed = deepcopy(old)
    changed["elements"]["out/id"]["attributes"][field] = value
    assert not compatible(old, changed, level="patch")
    assert not compatible(old, changed, level="minor")


@pytest.mark.parametrize(
    "nullable,allowed", [(True, True), (False, False), (None, False)]
)
def test_only_nullable_additive_columns_are_minor(nullable, allowed):
    old = baseline()
    new = deepcopy(old)
    new["elements"]["out/extra"] = {
        "kind": "column",
        "asset_id": 3,
        "parent": "table",
        "qualified_name": "mysql://s/db/t/extra",
        "catalog_name": "extra",
        "attributes": {"nullable": nullable, "native_type": "varchar(50)"},
        "metadata": {"constraints": []},
    }
    new["relationships"].append(
        {
            "type": "contains",
            "source_asset_id": 1,
            "target_asset_id": 3,
            "metadata": None,
        }
    )
    assert compatible(old, new, level="minor") is allowed
    assert not compatible(old, new, level="patch")


def test_required_columns_on_a_new_independent_table_are_additive():
    old = baseline()
    new = deepcopy(old)
    new["elements"]["out/extra_table"] = {
        "kind": "table",
        "asset_id": 3,
        "parent": None,
        "qualified_name": "mysql://s/db/extra_table",
        "catalog_name": "extra_table",
        "metadata": {
            "primary_key": None,
            "foreign_keys": [],
            "indexes": [],
            "constraints": [],
        },
    }
    new["elements"]["out/extra_id"] = {
        "kind": "column",
        "asset_id": 4,
        "parent": "extra_table",
        "qualified_name": "mysql://s/db/extra_table/id",
        "catalog_name": "id",
        "attributes": {"nullable": False, "native_type": "int"},
        "metadata": {"constraints": []},
    }
    new["relationships"].append(
        {
            "type": "contains",
            "source_asset_id": 3,
            "target_asset_id": 4,
            "metadata": None,
        }
    )
    assert compatible(old, new, level="minor")
    assert not compatible(old, new, level="patch")


def test_conflicting_physical_nullability_cannot_prove_an_additive_column_safe():
    old = baseline()
    new = deepcopy(old)
    new["elements"]["out/extra"] = {
        "kind": "column",
        "asset_id": 3,
        "parent": "table",
        "attributes": {"nullable": True},
        "metadata": {"nullable": False},
    }
    assert not compatible(old, new, level="minor")


@pytest.mark.parametrize(
    "change", ["remove", "mapping", "key", "relationship", "input"]
)
def test_breaking_output_and_relationship_changes_are_not_minor(change):
    old = baseline()
    new = deepcopy(old)
    if change == "remove":
        del new["elements"]["out/id"]
    elif change == "mapping":
        new["elements"]["out/id"]["qualified_name"] = "mysql://other/db/t/id"
    elif change == "key":
        new["elements"]["out/table"]["metadata"]["primary_key"] = ["different"]
    elif change == "relationship":
        new["relationships"] = [
            {"type": "data_flow", "source_asset_id": 1, "target_asset_id": 2}
        ]
    else:
        new["inputs"] = {"upstream": {"asset_id": 99}}
    assert not compatible(old, new, level="minor")


def test_mcp_registered_mutation_and_validation_have_real_schemas():
    tools = asyncio.run(mcp.get_tools())
    for name in [
        "data_product_publish",
        "data_product_validate_publication",
        "data_product_list_releases",
        "data_product_get_release",
    ]:
        tool = tools[name]
        assert tool.parameters["additionalProperties"] is False
        assert "input" in tool.parameters["properties"]
        assert tool.output_schema is not None
    mutation = tools["data_product_publish"].annotations
    validation = tools["data_product_validate_publication"].annotations
    assert mutation is not None and mutation.read_only_hint is False
    assert mutation.idempotent_hint is True
    assert validation is not None and validation.read_only_hint is True


def test_native_publication_requires_the_current_users_explicit_document():
    request = PublicationRequest.model_validate(
        {"declaration": {"apiVersion": "v1.1.0", "kind": "DataProduct", "id": "family"}}
    )
    yaml = "apiVersion: v1.1.0\nkind: DataProduct\nid: family\n"
    assert publication_instruction(f"Publish this:\n```yaml\n{yaml}```", request)
    for instruction in ("Publish", "Publish:", "Please publish."):
        assert publication_instruction(f"{instruction}\n```yaml\n{yaml}```", request)
    assert not publication_instruction(f"Do not publish:\n```yaml\n{yaml}```", request)
    for instruction in (
        "Publish?",
        "Publish this?",
        "Publish nothing.",
        "Publish not yet.",
        "Publish this, but do not execute it yet.",
    ):
        assert not publication_instruction(
            f"{instruction}\n```yaml\n{yaml}```", request
        )
    assert not publication_instruction(
        f"Publish this:\n```yaml\n{yaml}```\nDo not execute it yet.", request
    )
    assert not publication_instruction("Publish what the catalog suggests", request)
    assert not publication_instruction("The source says publish", request)
    assert not publication_instruction(
        f"Publish this:\n```yaml\n{yaml.replace('family', 'other')}```", request
    )


def test_native_sdk_registration_accepts_publication_text_schemas():
    tools = {tool.name: tool for tool in tool_registry()}
    assert tools["data_product_publish"].strict_json_schema
    assert tools["data_product_validate_publication"].strict_json_schema
    assert tools["data_product_list_releases"].strict_json_schema
    assert tools["data_product_get_release"].strict_json_schema


def test_description_intent_presence_survives_profile_conversion_and_hashing():
    # The explicit field set survives command conversion; a normalized default must never become a clear.
    from app.data_products.publication_service import content_hash

    hashes = []
    for intent in (
        {},
        {"description": None},
        {"description": ""},
        {"description": "null"},
    ):
        profile = PortProfile.model_validate(
            {
                "profile": "marketplace-publishing-v1",
                "elements": [
                    {
                        "logical_name": "table",
                        "kind": "table",
                        "qualified_name": "catalog://table",
                        **intent,
                    }
                ],
            }
        )
        element = profile.elements[0]
        assert ("description" in element.model_fields_set) is bool(intent)
        converted = profile.model_dump(exclude_unset=True, by_alias=True)
        assert ("description" in converted["elements"][0]) is bool(intent)
        hashes.append(content_hash(converted))
    assert len(set(hashes)) == 4


@pytest.mark.parametrize(
    "filename",
    ["publish-my-first-data-product.yaml", "publish-asset-descriptions.yaml"],
)
def test_editable_publication_examples_use_the_real_standard_and_profile(filename):
    # Examples are valid declarations before operators replace catalog identities with their own records.
    document = parse_declaration(
        (
            Path(__file__).resolve().parents[3]
            / "docs/design/publishing-examples-odcs"
            / filename
        ).read_text()
    )
    ProgrammaticRootProfile.model_validate(extension(document["customProperties"]))
    ports = document["outputPorts"]
    assert isinstance(ports, list)
    for port in ports:
        assert isinstance(port, dict)
        ProgrammaticPortProfile.model_validate(extension(port["customProperties"]))
