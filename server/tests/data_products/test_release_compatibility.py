"""Release policy compares explicit interfaces without inventing physical guarantees."""

import json
from copy import deepcopy

import pytest
from pydantic import JsonValue

from app.data_products.publication_schemas import ComparedRelease
from app.data_products.publication_service import content_hash
from app.data_products.release_compatibility import (
    compare_metadata_release,
    compare_release,
    connector_schema_facts,
)
from tests.data_products.test_product_publications import baseline


@pytest.mark.parametrize("kind", ["table", "view", "column"])
def test_unity_unsupported_key_populations_are_not_authoritative_absence(kind):
    metadata: dict[str, JsonValue] = {
        "_source_sync": {
            "connector_type": "unity_catalog",
            "properties": {
                "primary_key": None,
                "foreign_keys": [],
                "indexes": [],
                "constraints": [],
                "column_key": "",
            },
            "attributes": {"nullable": False, "native_type": "BIGINT"},
        }
    }
    assert connector_schema_facts(metadata, kind) == {
        "nullable": False,
        "native_type": "BIGINT",
    }


def test_connector_evidence_retains_explicit_absence_but_never_invents_missing_facts():
    assert (
        connector_schema_facts({"_source_sync": {"connector_type": "mysql"}}, "table")
        == {}
    )
    facts = connector_schema_facts(
        {
            "_source_sync": {
                "connector_type": "mysql",
                "properties": {
                    "primary_key": None,
                    "foreign_keys": [],
                    "indexes": [],
                    "column_default": None,
                    "generation_expression": "",
                },
            }
        },
        "table",
    )
    assert facts == {
        "primary_key": None,
        "foreign_keys": [],
        "indexes": [],
        "constraints": [],
        "column_default": None,
        "generation_expression": "",
    }


def test_legacy_unordered_constraint_populations_compare_without_rewriting_evidence():
    old, new = baseline(), baseline()
    keys = [{"name": "z", "columns": ["b", "a"]}, {"name": "a", "columns": ["a"]}]
    old["elements"]["out/table"]["metadata"]["foreign_keys"] = deepcopy(keys)
    new["elements"]["out/table"]["metadata"]["foreign_keys"] = list(reversed(keys))
    frozen = json.dumps(old, sort_keys=True)
    assert compare(new, old).permitted
    assert json.dumps(old, sort_keys=True) == frozen


def test_inferred_column_becoming_explicit_is_additive_not_a_physical_removal():
    old, new = baseline(), baseline()
    old["elements"]["out//1/2"] = old["elements"].pop("out/id")
    old["inferred_elements"] = ["out//1/2"]
    frozen = json.dumps(old, sort_keys=True)
    report = compare(new, old, version="1.1.0")
    assert report.permitted and report.minimum_version_category == "minor"
    assert not any(item.code == "COLUMN_REMOVED" for item in report.changes)
    assert json.dumps(old, sort_keys=True) == frozen


def compare(new, old=None, version="1.0.1"):
    return compare_release(
        baseline() if old is None else old,
        new,
        requested=version,
        compared=ComparedRelease(id=11, data_product_id=1, version="1.0.0"),
    )


@pytest.mark.parametrize("primary_key", [True, False])
@pytest.mark.parametrize("kind", ["table", "schema"])
def test_unchanged_column_key_flags_allow_independent_output_additions(
    primary_key, kind
):
    # Demo columns record key membership as a flag, not a table's complete key definition.
    old = baseline()
    old["elements"]["out/id"]["metadata"]["primary_key"] = primary_key
    frozen = deepcopy(old)
    new = deepcopy(old)
    new["elements"]["out/extra"] = {
        "asset_id": 3,
        "kind": kind,
        "parent": None,
        "qualified_name": f"mysql://s/db/extra_{kind}",
        "catalog_name": f"extra_{kind}",
        "metadata": {},
    }

    report = compare(new, old, version="1.1.0")

    assert report.permitted and report.minimum_version_category == "minor"
    assert any(item.code == f"{kind.upper()}_ADDED" for item in report.changes)
    assert not any(issue.code == "COMPATIBILITY_UNPROVEN" for issue in report.warnings)
    assert old == frozen


@pytest.mark.parametrize("primary_key", [True, False])
def test_changed_column_key_flag_requires_a_major_release(primary_key):
    # A real key-membership change still breaks the published column contract.
    old = baseline()
    old["elements"]["out/id"]["metadata"]["primary_key"] = primary_key
    new = deepcopy(old)
    new["elements"]["out/id"]["metadata"]["primary_key"] = not primary_key

    report = compare(new, old, version="1.1.0")

    assert not report.permitted and report.minimum_version_category == "major"
    assert any(
        item.code == "CONSTRAINT_CHANGED" and item.category == "breaking"
        for item in report.changes
    )


@pytest.mark.parametrize("primary_key", [True, False])
def test_table_key_definition_cannot_be_replaced_with_a_column_flag(primary_key):
    # A column flag cannot establish a table's ordered key definition.
    old = baseline()
    old["elements"]["out/table"]["metadata"]["primary_key"] = primary_key

    report = compare(deepcopy(old), old, version="1.1.0")

    assert not report.permitted and report.minimum_version_category == "unproven"


@pytest.mark.parametrize(
    "version, new_owner, permitted",
    [
        ("1.0.1", 1, True),
        ("1.1.0", 1, True),
        ("1.0.2", 1, False),
        ("1.0.0", 1, False),
        ("1.0.1", 2, False),
        ("1.1.0", 2, True),
    ],
)
def test_metadata_releases_keep_version_and_owner_progression_rules(
    version, new_owner, permitted
):
    report = compare_metadata_release(
        {"name": "Old name"},
        {"name": "New name"},
        requested=version,
        compared=ComparedRelease(id=11, data_product_id=1, version="1.0.0"),
        old_owner_id=1,
        new_owner_id=new_owner,
    )
    assert report.permitted is permitted
    assert report.interface_compatibility == "unproven"
    assert report.minimum_version_category == ("minor" if new_owner == 2 else "patch")


@pytest.mark.parametrize("operation", ["patch", "add_table", "rename"])
@pytest.mark.parametrize("null_populations", [False, True])
def test_unsupported_constraint_facts_do_not_block_supported_interface_changes(
    operation, null_populations
):
    # Connectors without key/constraint discovery can still revise metadata and add independent outputs.
    old = baseline()
    old["elements"]["out/table"]["metadata"] = {}
    old["elements"]["out/id"]["metadata"].pop("constraints")
    frozen = deepcopy(old)
    new = deepcopy(old)
    if null_populations:
        # Missing and null collections both mean unsupported discovery, without asserting known absence.
        new["elements"]["out/table"]["metadata"] = {
            "foreign_keys": None,
            "indexes": None,
            "constraints": None,
        }
        new["elements"]["out/id"]["metadata"]["constraints"] = None
    if operation == "add_table":
        # Independent table additions remain minor releases even when their required columns are new.
        new["elements"]["out/extra"] = {
            **deepcopy(old["elements"]["out/table"]),
            "asset_id": 3,
            "catalog_name": "extra",
            "qualified_name": "mysql://s/db/extra",
        }
        new["elements"]["out/extra_id"] = {
            **deepcopy(old["elements"]["out/id"]),
            "asset_id": 4,
            "parent": "extra",
            "qualified_name": "mysql://s/db/extra/id",
        }
        new["relationships"].append(
            {
                "type": "contains",
                "source_asset_id": 3,
                "target_asset_id": 4,
                "metadata": None,
            }
        )
    elif operation == "rename":
        # Optional constraints never hide a real change to a published physical mapping.
        new["elements"]["out/table"]["qualified_name"] = "mysql://s/db/renamed"
    report = compare(new, old, version="1.1.0" if operation == "add_table" else "1.0.1")
    assert report.permitted is (operation != "rename")
    assert (
        report.minimum_version_category
        == {
            "patch": "patch",
            "add_table": "minor",
            "rename": "major",
        }[operation]
    )
    assert not any(issue.code == "COMPATIBILITY_UNPROVEN" for issue in report.warnings)
    assert old == frozen


@pytest.mark.parametrize("kind", ["database", "schema"])
def test_container_membership_is_explicit_additive_and_never_relaxes_table_evidence(
    kind,
):
    old, new = baseline(), baseline()
    container = {
        "asset_id": 100,
        "catalog_name": "reporting",
        "kind": kind,
        "qualified_name": f"mysql://reporting/{kind}",
        "parent": None,
        "metadata": {},
        "attributes": {},
    }
    new["elements"]["out/reporting"] = container
    report = compare(new, old, "1.1.0")
    assert report.permitted and report.minimum_version_category == "minor"
    assert any(change.code == f"{kind.upper()}_ADDED" for change in report.changes)
    assert not compare(new, old, "1.0.1").permitted
    incomplete = deepcopy(new)
    incomplete["elements"]["out/table"]["metadata"].pop("primary_key", None)
    incomplete["elements"]["out/table"].get("attributes", {}).pop("primary_key", None)
    assert not compare(incomplete, old, "1.1.0").permitted
    assert not compare(old, new, "1.1.0").permitted


@pytest.mark.parametrize(
    "version,permitted",
    [
        ("1.0.1", True),
        ("1.1.0", True),
        ("1.0.2", False),
        ("1.2.0", False),
        ("1.1.1", False),
        ("2.0.0", True),
        ("3.0.0", False),
        ("1.0.0", False),
    ],
)
def test_progression_has_no_skips_or_same_version_republication(version, permitted):
    report = compare(baseline(), version=version)
    assert report.permitted is permitted
    assert report.physical_runtime_compatibility == "not_established"
    assert any(issue.code == "PHYSICAL_RUNTIME_UNVERIFIED" for issue in report.warnings)
    if not permitted:
        assert any(issue.code == "VERSION_PROGRESSION" for issue in report.blockers)


@pytest.mark.parametrize(
    "element,key",
    [
        ("out/table", "primary_key"),
        ("out/table", "foreign_keys"),
        ("out/table", "indexes"),
        ("out/table", "constraints"),
        ("out/id", "native_type"),
        ("out/id", "precision"),
        ("out/id", "scale"),
        ("out/id", "nullable"),
        ("out/id", "constraints"),
    ],
)
@pytest.mark.parametrize("historical", [True, False])
def test_unknown_relevant_facts_never_prove_same_major_compatibility(
    element, key, historical
):
    old, new = baseline(), baseline()
    target = old if historical else new
    values = target["elements"][element]
    values.get("attributes", {}).pop(key, None)
    values.get("metadata", {}).pop(key, None)
    report = compare(new, old)
    assert not report.permitted
    assert report.interface_compatibility == "unproven"
    assert report.minimum_version_category in ("unproven", "major")
    assert any(issue.code == "COMPATIBILITY_UNPROVEN" for issue in report.blockers)


@pytest.mark.parametrize(
    "key,value,code",
    [
        ("native_type", "varchar(50)", "TYPE_CHANGED"),
        ("precision", 20, "PRECISION_CHANGED"),
        ("scale", 3, "SCALE_CHANGED"),
        ("nullable", True, "NULLABILITY_CHANGED"),
        (
            "constraints",
            [{"type": "check", "expression": "id > 0"}],
            "CONSTRAINT_CHANGED",
        ),
        ("column_default", "0", "CONSTRAINT_CHANGED"),
        ("column_key", "PRI", "CONSTRAINT_CHANGED"),
    ],
)
def test_structural_changes_are_breaking_even_when_widening(key, value, code):
    new = baseline()
    target = new["elements"]["out/id"]
    target["attributes" if key in target["attributes"] else "metadata"][key] = value
    report = compare(new, version="1.1.0")
    assert not report.permitted
    assert report.minimum_version_category == "major"
    assert any(
        item.code == code and item.category == "breaking" for item in report.changes
    )
    major = compare(new, version="2.0.0")
    assert major.permitted and major.interface_compatibility == "breaking"


@pytest.mark.parametrize(
    "field,value",
    [
        ("catalog_name", "renamed"),
        ("qualified_name", "mysql://other"),
        ("asset_id", 90),
    ],
)
def test_stable_internal_ids_do_not_hide_consumer_names_or_physical_mappings(
    field, value
):
    new = baseline()
    new["elements"]["out/id"][field] = value
    report = compare(new)
    assert not report.permitted and report.minimum_version_category == "major"
    assert any(
        item.code in ("CONSUMER_NAME_CHANGED", "PHYSICAL_MAPPING_CHANGED")
        for item in report.changes
    )


def test_remove_plus_add_is_not_inferred_as_a_rename():
    new = baseline()
    new["elements"]["out/new_id"] = new["elements"].pop("out/id")
    report = compare(new, version="1.1.0")
    assert not report.permitted
    assert {item.code for item in report.changes} >= {"COLUMN_REMOVED", "COLUMN_ADDED"}
    assert any(item.category == "breaking" for item in report.changes)


def additive_column():
    new = baseline()
    new["elements"]["out/extra"] = {
        "asset_id": 3,
        "kind": "column",
        "parent": "table",
        "catalog_name": "extra",
        "qualified_name": "mysql://s/db/t/extra",
        "attributes": {},
        "metadata": {"native_type": "varchar(50)", "nullable": True, "constraints": []},
    }
    new["relationships"].append(
        {
            "type": "contains",
            "source_asset_id": 1,
            "target_asset_id": 3,
            "metadata": None,
        }
    )
    return new


@pytest.mark.parametrize("metadata", [None, {}])
def test_additive_column_reports_membership_and_requires_a_minor_bump(metadata):
    new = additive_column()
    new["relationships"][-1]["metadata"] = metadata
    report = compare(new, version="1.1.0")
    assert report.permitted and report.minimum_version_category == "minor"
    assert report.interface_compatibility == "catalog_proven"
    assert {item.code for item in report.changes} >= {
        "COLUMN_ADDED",
        "EXPOSED_MEMBERSHIP_CHANGED",
        "RELATIONSHIP_ADDED",
    }
    assert not compare(new).permitted


def scanner_relationship_metadata(properties: dict[str, JsonValue] | None = None):
    return {
        "_source_sync": {
            "source_system_id": 7,
            "connector_type": "mysql",
            "properties": properties if properties is not None else {},
        }
    }


@pytest.mark.parametrize("kind", ["table", "view"])
def test_scanner_nullable_column_containment_requires_only_a_minor_release(kind):
    old, new = baseline(), additive_column()
    for snapshot in (old, new):
        snapshot["elements"]["out/table"]["kind"] = kind
        columns = [
            name
            for name, element in snapshot["elements"].items()
            if element["kind"] == "column"
        ]
        snapshot["snapshot_version"] = 2
        snapshot["inferred_elements"] = columns
        snapshot["column_populations"] = {
            "out/table": {
                "state": "complete",
                "scope": "eligible_direct_catalogue_columns",
                "columns": columns,
            }
        }
        for edge in snapshot["relationships"]:
            edge["metadata"] = scanner_relationship_metadata()
    report = compare(new, old, "1.1.0")
    assert report.permitted and report.minimum_version_category == "minor"
    assert report.interface_compatibility == "catalog_proven"
    assert [(item.code, item.category) for item in report.changes] == [
        ("COLUMN_ADDED", "additive"),
        ("RELATIONSHIP_ADDED", "additive"),
    ]
    assert not compare(new, old, "1.0.1").permitted


@pytest.mark.parametrize("historical", [None, {}, scanner_relationship_metadata()])
def test_scanner_ownership_changes_leave_historical_evidence_and_hashes_untouched(
    historical,
):
    old, new = baseline(), baseline()
    old["relationships"][0]["metadata"] = historical
    new["relationships"][0]["metadata"] = {
        "_source_sync": {
            "source_system_id": 9,
            "connector_type": "unity_catalog",
            "properties": {},
        }
    }
    frozen = deepcopy((old, new))
    hashes = (content_hash(old), content_hash(new))
    report = compare(new, old)
    assert report.permitted and not report.changes
    assert (old, new) == frozen
    assert (content_hash(old), content_hash(new)) == hashes


@pytest.mark.parametrize(
    "contract",
    [
        {"binding": "consumer-contract"},
        {"origin": "source_lineage", "source_system_id": 7},
    ],
)
def test_contractual_relationship_metadata_is_not_erased_by_scanner_provenance(
    contract,
):
    old, new = baseline(), baseline()
    old["relationships"][0]["metadata"] = {
        **scanner_relationship_metadata(),
        **contract,
    }
    new["relationships"][0]["metadata"] = scanner_relationship_metadata()
    report = compare(new, old, "1.1.0")
    assert not report.permitted and report.minimum_version_category == "major"
    assert {item.code for item in report.changes} == {
        "RELATIONSHIP_REMOVED",
        "RELATIONSHIP_ADDED",
    }
    assert all(item.category == "breaking" for item in report.changes)


def test_provider_foreign_key_properties_remain_relationship_contract_evidence():
    old, new = baseline(), baseline()
    for snapshot, column in ((old, "id"), (new, "other_id")):
        properties: dict[str, JsonValue] = {
            "foreign_keys": [{"name": "fk_customer", "columns": [column]}]
        }
        snapshot["relationships"][0]["metadata"] = scanner_relationship_metadata(
            properties
        )
    report = compare(new, old, "1.1.0")
    assert not report.permitted and report.minimum_version_category == "major"
    assert {item.code for item in report.changes} == {
        "RELATIONSHIP_REMOVED",
        "RELATIONSHIP_ADDED",
    }


def test_scanner_ownership_changes_do_not_change_retained_provider_properties():
    old, new = baseline(), baseline()
    properties: dict[str, JsonValue] = {
        "foreign_keys": [{"name": "fk_customer", "columns": ["id"]}]
    }
    for snapshot, source_id in ((old, 7), (new, 9)):
        metadata = scanner_relationship_metadata(properties)
        metadata["_source_sync"]["source_system_id"] = source_id
        snapshot["relationships"][0]["metadata"] = metadata
    report = compare(new, old)
    assert report.permitted and not report.changes


@pytest.mark.parametrize(
    "metadata",
    [
        {**scanner_relationship_metadata(), "binding": "consumer-contract"},
        scanner_relationship_metadata({"binding": "provider-contract"}),
        [],
        "unknown",
    ],
)
def test_new_containment_with_structural_or_unknown_metadata_is_not_safely_additive(
    metadata,
):
    new = additive_column()
    new["relationships"][-1]["metadata"] = metadata
    report = compare(new, version="1.1.0")
    assert not report.permitted and report.minimum_version_category == "major"
    assert any(
        item.code == "RELATIONSHIP_ADDED" and item.category == "breaking"
        for item in report.changes
    )


def test_scanner_relationship_removal_remains_breaking():
    old, new = baseline(), baseline()
    old["relationships"][0]["metadata"] = scanner_relationship_metadata()
    new["relationships"] = []
    report = compare(new, old, "1.1.0")
    assert not report.permitted and report.minimum_version_category == "major"
    assert any(
        item.code == "RELATIONSHIP_REMOVED" and item.category == "breaking"
        for item in report.changes
    )


def test_scanner_containment_does_not_make_a_non_nullable_column_additive():
    new = additive_column()
    new["elements"]["out/extra"]["metadata"]["nullable"] = False
    new["relationships"][-1]["metadata"] = scanner_relationship_metadata()
    report = compare(new, version="1.1.0")
    assert not report.permitted and report.minimum_version_category == "major"
    assert any(
        item.code == "COLUMN_ADDED" and item.category == "breaking"
        for item in report.changes
    )


def test_scanner_provenance_does_not_make_unrelated_relationship_additions_additive():
    new = baseline()
    new["relationships"].append(
        {
            "type": "references",
            "source_asset_id": 1,
            "target_asset_id": 2,
            "metadata": scanner_relationship_metadata(),
        }
    )
    report = compare(new, version="1.1.0")
    assert not report.permitted and report.minimum_version_category == "major"
    assert any(
        item.code == "RELATIONSHIP_ADDED" and item.category == "breaking"
        for item in report.changes
    )


def test_scanner_relationship_normalization_is_deterministic():
    new = additive_column()
    new["relationships"][-1]["metadata"] = scanner_relationship_metadata()
    reordered = deepcopy(new)
    reordered["relationships"][-1]["metadata"]["_source_sync"] = dict(
        reversed(list(new["relationships"][-1]["metadata"]["_source_sync"].items()))
    )
    report = compare(new, version="1.1.0")
    assert report.permitted
    assert json.dumps(report.model_dump(), sort_keys=True) == json.dumps(
        compare(reordered, version="1.1.0").model_dump(), sort_keys=True
    )


@pytest.mark.parametrize("failure", ["missing", "wrong_parent", "opaque_constraint"])
def test_additive_containment_is_a_narrow_proven_rule(failure):
    new = additive_column()
    if failure == "missing":
        new["relationships"].pop()
    elif failure == "wrong_parent":
        new["relationships"][-1]["source_asset_id"] = 2
    else:
        new["relationships"][-1]["metadata"] = {"binding": "unsupported"}
    assert not compare(new, version="1.1.0").permitted


def test_descriptions_and_passive_provenance_are_metadata_but_port_identity_is_structural():
    document = {
        "name": "Product",
        "description": {"purpose": "Original"},
        "outputPorts": [
            {"name": "out", "id": "port", "version": "1", "description": "Original"}
        ],
        "customProperties": [],
    }
    changed = deepcopy(document)
    changed["description"] = {"purpose": "Updated"}
    changed["outputPorts"][0]["description"] = "Updated"
    changed["customProperties"] = [{"property": "pipeline", "value": "next"}]
    report = compare_release(
        baseline(),
        baseline(),
        requested="1.0.1",
        compared=ComparedRelease(id=11, data_product_id=1, version="1.0.0"),
        old_document=document,
        new_document=changed,
    )
    assert report.permitted and all(
        item.category == "metadata" for item in report.changes
    )
    changed["outputPorts"][0]["id"] = "other"
    report = compare_release(
        baseline(),
        baseline(),
        requested="1.1.0",
        compared=ComparedRelease(id=11, data_product_id=1, version="1.0.0"),
        old_document=document,
        new_document=changed,
    )
    assert not report.permitted and any(
        item.code == "PORT_CONTRACT_CHANGED" for item in report.changes
    )


def test_operational_quality_observations_are_not_schema_changes():
    old, new = baseline(), baseline()
    old["elements"]["out/table"]["metadata"]["data_quality"] = {"score": 95}
    new["elements"]["out/table"]["metadata"]["data_quality"] = {"score": 20}
    report = compare(new, old)
    assert report.permitted and not report.changes


def test_relationships_are_order_insensitive_but_unknown_is_not_known_absence():
    old = baseline()
    old["relationships"].append(
        {"type": "references", "source_asset_id": 2, "target_asset_id": 1}
    )
    new = deepcopy(old)
    new["relationships"].reverse()
    assert compare(new, old).permitted
    new["relationships"] = None
    report = compare(new, old)
    assert not report.permitted and report.interface_compatibility == "unproven"


def test_reports_are_deterministic_and_identify_the_compared_immutable_release():
    new = additive_column()
    report = compare(new, version="1.1.0")
    reversed_snapshot = dict(reversed(list(new.items())))
    reversed_snapshot["elements"] = dict(reversed(list(new["elements"].items())))
    again = compare(reversed_snapshot, version="1.1.0")
    assert json.dumps(report.model_dump(), sort_keys=True) == json.dumps(
        again.model_dump(), sort_keys=True
    )
    assert report.compared_release is not None and report.compared_release.id == 11
    assert report.requested_release == "1.1.0"


@pytest.mark.parametrize(
    "version,permitted",
    [("1.0.0", True), ("1.0.1", False), ("1.1.0", False), ("2.0.0", False)],
)
def test_an_independent_managed_baseline_starts_at_one_zero_zero(version, permitted):
    report = compare_release(None, baseline(), requested=version, compared=None)
    assert report.permitted is permitted


@pytest.mark.parametrize(
    "key,value",
    [("native_type", []), ("nullable", 1), ("precision", None), ("constraints", {})],
)
def test_malformed_catalog_facts_cannot_prove_an_unchanged_interface(key, value):
    snapshot = baseline()
    column = snapshot["elements"]["out/id"]
    column["attributes" if key in column["attributes"] else "metadata"][key] = value
    report = compare(snapshot, snapshot)
    assert not report.permitted and report.interface_compatibility == "unproven"


@pytest.mark.parametrize("key", ["catalog_name", "qualified_name", "parent"])
def test_missing_historical_mapping_is_unproven_not_a_known_physical_break(key):
    old, new = baseline(), baseline()
    old["elements"]["out/id"].pop(key)
    patch = compare(new, old)
    assert not patch.permitted and patch.interface_compatibility == "unproven"
    major = compare(new, old, version="2.0.0")
    assert major.permitted and major.interface_compatibility == "unproven"
