"""Live schema, semantic identity, visibility and deterministic composition contracts."""

import asyncio
import re
from copy import deepcopy

import pytest

from app.mcp import catalog, runtime
from app.mcp.naming import IMPLEMENTATION_NAMES
from app.mcp.relationship_semantics import relationships
from app.mcp.tools import mcp
from tests.mcp.test_mcp_contract_audit import mcp_client as mcp_client
from tests.mcp.test_mcp_contract_audit import response_body

REGISTRY = asyncio.run(mcp.get_tools())
CATALOG = {item.name: item for item in catalog.build_catalog(REGISTRY)}


def test_server_instructions_describe_every_registered_mutation():
    # New mutations must not silently fall under the server's "other tools are read-only" promise.
    mentioned = set(re.findall(r"\b[a-z][a-z0-9_]*\b", mcp.instructions or ""))
    mutations = {
        name
        for name, tool in REGISTRY.items()
        if tool.annotations is not None and tool.annotations.read_only_hint is False
    }
    assert mutations
    assert not (mutations - mentioned), mutations - mentioned


@pytest.mark.parametrize("name", REGISTRY)
def test_every_catalog_entry_is_derived_from_registered_contract(name):
    # Registered names and schemas remain the sole source of structural tool facts.
    entry = CATALOG[name]
    tool = REGISTRY[name]
    assert tool.annotations is not None and tool.output_schema is not None
    assert entry.name == name and entry.primary_subject in catalog.SUBJECTS.values()
    assert entry.side_effect == (
        "read_only" if tool.annotations.read_only_hint else "mutating"
    )
    assert entry.authorization and entry.completeness
    for identifier in entry.returned_identifiers:
        assert identifier.path in catalog.fields(tool.output_schema)
    for identifier in entry.required_identifiers:
        assert identifier.required
        assert identifier.path in catalog.fields(
            REGISTRY[name].parameters["properties"]["input"]
        )


def test_all_directed_edges_have_matching_entity_and_value_types():
    # Matching integers alone never establishes composability or a business inference.
    for entry in CATALOG.values():
        for edge in entry.downstream:
            source = next(
                i
                for i in entry.returned_identifiers
                if i.path == edge.output_field and i.entity_type == edge.entity_type
            )
            target = next(
                i
                for i in catalog.identifiers(
                    REGISTRY[edge.consumer].parameters["properties"]["input"]
                )
                if i.path == edge.input_field and i.entity_type == edge.entity_type
            )
            assert source.value_type == target.value_type and source.navigation_verified
            assert CATALOG[edge.consumer].side_effect == "read_only"
            assert "authorize" in edge.preconditions[0]
            assert edge.transformation in {
                "identity",
                "fan_out",
                "wrap_list",
                "fan_out_wrap_list",
            }


def test_catalog_detects_removed_fields_and_wrong_semantic_annotations():
    # A generated document or amended edge cannot drift silently from its input/output contracts.
    entries = deepcopy(list(CATALOG.values()))
    catalog.validate_catalog(REGISTRY, entries)
    entry = next(e for e in entries if e.name == "data_product_get")
    entry.downstream[0].output_field = "invented_id"
    with pytest.raises(ValueError, match="drift"):
        catalog.validate_catalog(REGISTRY, entries)
    entry.downstream[0].output_field = CATALOG[entry.name].downstream[0].output_field
    entry.downstream[0].entity_type = "data_issue"
    with pytest.raises(ValueError, match="drift"):
        catalog.validate_catalog(REGISTRY, entries)


def test_schema_change_removes_edge_without_copying_signatures():
    # Removing an actual field removes its navigation opportunity on the next generation.
    registry = dict(REGISTRY)
    assert registry["data_product_get"].output_schema is not None
    schema = deepcopy(registry["data_product_get"].output_schema)
    assert schema is not None
    schema["properties"].pop("linked_data_assets")
    registry["data_product_get"] = registry["data_product_get"].model_copy(
        update={"output_schema": schema}
    )
    generated = next(
        e for e in catalog.build_catalog(registry) if e.name == "data_product_get"
    )
    assert not any(
        edge.output_field.startswith("linked_data_assets")
        for edge in generated.downstream
    )


def edge(producer, field, consumer):
    # Tests select the same validated edge object that discovery/documentation consumes.
    return next(
        e
        for e in CATALOG[producer].downstream
        if e.output_field == field and e.consumer == consumer
    )


def test_product_asset_and_cde_edges_are_real_and_guarded():
    # Stable entity meaning survives duplicate names and typed selection.
    value = edge(
        "data_product_get", "linked_data_assets[].id", "data_quality_list_checks"
    )
    payload = {
        "linked_data_assets": [
            {"id": 3, "entity_type": "data_asset"},
            {"id": 3, "entity_type": "data_asset"},
            {"id": 4, "entity_type": "business_term"},
        ]
    }
    assert catalog.argument_fragments(value, payload) == [{"data_asset_id": 3}]
    cde = edge("cde_search", "items[].business_term_id", "business_term_get")
    assert catalog.argument_fragments(
        cde, {"items": [{"business_term_id": 101}, {"business_term_id": None}]}
    ) == [{"business_term_id": 101}]
    issue = edge("data_issue_get", "subjects[].entity_id", "data_asset_get")
    assert catalog.argument_fragments(
        issue,
        {
            "subjects": [
                {"entity_type": "asset", "entity_id": 9},
                {"entity_type": "data_product", "entity_id": 9},
            ]
        },
    ) == [{"asset_id": 9}]


def test_list_wrapping_and_required_context_are_explicit():
    # A field fragment never pretends to supply an entire call with missing search intent.
    value = edge("data_product_get", "id", "use_case_search")
    assert value.transformation == "wrap_list"
    assert catalog.argument_fragments(
        value, {"id": 2, "entity_type": "data_product"}
    ) == [{"linked_data_product_ids": [2]}]
    assert "query" in value.additional_required_inputs
    assert not any(
        e.consumer == "data_asset_get" and e.output_field == "domain_id"
        for e in CATALOG["data_product_get"].downstream
    )


def test_unverified_schema_branches_and_mutations_are_not_advertised():
    # Shared output models can declare arrays a given service never populates.
    entry = CATALOG["data_product_list_low_quality"]
    assert not any(
        e.output_field.startswith("items[].associated_business_terms")
        for e in entry.downstream
    )
    assert not any(
        CATALOG[e.consumer].side_effect == "mutating"
        for entry in CATALOG.values()
        for e in entry.downstream
    )


def test_grants_filter_both_sides_without_modifying_registry():
    # A granted Product reader must not learn an ungranted quality/issue tool relationship.
    original_names = frozenset(REGISTRY)
    selected = {"data_product_get", "data_asset_get"}
    entries = catalog.build_catalog(REGISTRY, selected)
    assert {e.name for e in entries} == selected
    assert all(edge.consumer in selected for e in entries for edge in e.downstream)
    assert "data_quality_list_checks" not in " ".join(
        catalog.relationship_guidance(e) for e in entries
    )
    assert frozenset(REGISTRY) == original_names


def test_http_discovery_metadata_is_grant_scoped_and_not_cached_cross_caller(
    mcp_client, monkeypatch
):
    # Discovery filters use copies: one caller cannot poison the shared tool definitions.
    monkeypatch.setattr(
        runtime.service,
        "agent_tool_grants",
        lambda *_: frozenset({"data_product_get", "data_asset_get"}),
    )
    response = response_body(
        mcp_client.post("/", json={"jsonrpc": "2.0", "id": 44, "method": "tools/list"})
    )
    tools = response["result"]["tools"]
    assert {t["name"] for t in tools} == {"data_product_get", "data_asset_get"}
    for tool in tools:
        metadata = tool["_meta"]["marketplace"]
        assert "data_quality_list_checks" not in metadata["relationship_guidance"]
    # Original hand-authored descriptions retain their documented cross-subject examples.
    assert REGISTRY["data_product_get"].description is not None
    assert "Returned linked_data_assets" in REGISTRY["data_product_get"].description


def test_native_metadata_uses_same_business_semantics_but_no_false_native_signatures():
    # Scope adapters can differ while subject and capability remain shared implementation facts.
    value = catalog.native_guidance(
        "data_management_get_metric", {"data_management_get_metric"}, REGISTRY
    )
    assert CATALOG["data_management_get_metric"].primary_subject in value
    assert "business_term_get" not in value
    assert (
        catalog.native_guidance(
            "unregistered_native_tool", {"unregistered_native_tool"}, REGISTRY
        )
        == ""
    )
    assert (
        CATALOG["data_management_get_metric"].subject_variants[
            "cde.configured_quality_coverage_pct"
        ]
        == "Critical Data Elements"
    )
    assert (
        CATALOG["data_management_get_metric"].subject_variants[
            "data_product.registered_reuse_pct"
        ]
        == "Data Products"
    )


def test_orm_fk_paths_are_verified_but_do_not_prove_business_impact():
    # Structural and governed relationships remain separate from an authorized analytical conclusion.
    actual = relationships(REGISTRY)
    assert len(actual) == 13
    product_case = next(
        r
        for r in actual
        if r.source_entity == "data_product" and r.target_entity == "use_case"
    )
    assert (
        product_case.cardinality == "many-to-many"
        and product_case.governed_business_relationship
    )
    assert all(" -> " in path for r in actual for path in r.join_path)
    assert "no verified business consequence" in product_case.analytical_inference
    assert all(set(r.mcp_navigation) <= set(REGISTRY) for r in actual)


def test_recursive_or_external_refs_are_rejected_without_network():
    # Schema inspection is bounded local metadata parsing, never graph/network execution.
    for schema in (
        {"$ref": "https://invalid.example/schema"},
        {"$ref": "#/$defs/A", "$defs": {"A": {"$ref": "#/$defs/A"}}},
    ):
        with pytest.raises(ValueError):
            catalog.fields(schema)


def test_catalogue_export_matches_live_registration_and_semantics(
    tmp_path, monkeypatch
):
    # Reports are generated on demand from the live catalogue for the requested directory.
    import sys

    from app.mcp.catalog_export import main, render, render_handbook

    monkeypatch.setattr(sys, "argv", ["catalog_export", "--directory", str(tmp_path)])
    main()
    # Guide authors to each real authentication path and the pooled replay tests.
    handbook = render_handbook(REGISTRY)
    assert "runtime.run_authenticated" not in handbook
    assert "service.run_authenticated" in handbook
    assert "service.authenticate_independent_read" in handbook
    creation = handbook.split("### `use_case_create`", 1)[1].split("### `", 1)[0]
    assert "tests/mcp/test_mcp_logging_pool_mysql.py" in creation
    expected = render(REGISTRY)
    assert {file.name for file in tmp_path.iterdir()} == set(expected)
    for name, content in expected.items():
        assert (tmp_path / name).read_text() == content


def test_semantic_producer_role_annotations_reference_actual_schema_and_service_fields():
    # Shared-schema role declarations must remain present in the producer's checked projection.
    import ast
    import inspect

    from app.mcp import data_quality_insights

    for name, roles in catalog.ACTIVE_REFERENCE_ROLES.items():
        syntax = ast.parse(
            inspect.getsource(
                getattr(data_quality_insights, IMPLEMENTATION_NAMES.get(name, name))
            )
        )
        projected = {
            node.arg for node in ast.walk(syntax) if isinstance(node, ast.keyword)
        }
        flattened = catalog.fields(REGISTRY[name].output_schema or {})
        assert set(roles) <= projected
        assert all(f"items[].{role}[].entity_id" in flattened for role in roles)


def test_relationship_authority_uses_existing_backend_policy(monkeypatch):
    # Metadata permissions are derived from the current principal, not a second role implementation.
    from unittest.mock import MagicMock

    from app.users.model import User

    db = MagicMock()
    manager = MagicMock()
    manager.__enter__.return_value = db
    monkeypatch.setattr(runtime.service, "SessionLocal", lambda: manager)
    monkeypatch.setattr(
        runtime.service,
        "resolve_principal",
        lambda *_: User(id=7, role="guest", is_disabled=False),
    )
    allowed = runtime.service.catalog_relationship_grants(
        "session",
        None,
        {"data_asset_get", "data_management_get_metric"},
        {"data_management_get_metric"},
    )
    assert allowed == frozenset({"data_asset_get"})
    assert (
        runtime.service.catalog_relationship_grants(
            None, None, {"data_asset_get"}, set()
        )
        == frozenset()
    )


def test_compact_wire_schema_recovers_model_identity_without_copying_contracts():
    # FastMCP removes titles; model-aware identity hints still provide primary navigation IDs.
    for producer, field, consumer, parameter in (
        (
            "data_quality_list_checks",
            "items[].id",
            "data_quality_get_check_history",
            "data_quality_check_id",
        ),
        ("data_issue_search", "items[].id", "data_issue_get", "data_issue_id"),
    ):
        assert any(
            e.output_field == field
            and e.consumer == consumer
            and e.input_field == parameter
            for e in CATALOG[producer].downstream
        )
        schema = REGISTRY[producer].output_schema
        assert schema is not None
        assert field in catalog.fields(schema)
