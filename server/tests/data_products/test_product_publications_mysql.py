"""Versioned publication is exercised against real PostgreSQL, including database guards."""

import json
from copy import deepcopy
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import delete, insert, select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm.attributes import set_committed_value

from app.assets.model import (
    Asset,
    AssetAttributeType,
    AssetAttributeValue,
    AssetRelationship,
    AssetRelationshipType,
    AssetType,
)
from app.authorization.principal import AgentPrincipal
from app.core.database.session import get_db
from app.data_products import publication_service as publishing
from app.data_products import service
from app.data_products.model import DataProduct, DataProductAsset, DataProductRelease
from app.data_products.odps_validation import parse_declaration
from app.data_products.publication_schemas import (
    Channel,
    PublicationRequest,
    PublishRequest,
    ReleaseProvenance,
)
from app.data_products.schemas import (
    DataProductOwnershipAcknowledgement,
    DataProductUpdate,
    DataProductWrite,
)
from app.domains import service as domain_service
from app.external_agents import service as agents
from app.external_agents.schemas import ExternalAgentTokenCreate
from app.main import app
from app.source_systems.model import SourceSystem
from app.users.model import User
from tests.data_use_contracts import test_data_use_contracts_mysql as persistence
from tests.json_assertions import json_object
from tests.publication_fixture import (
    complete_fixture_output_inventory,
    validate_fixture_publication,
)

world = persistence.world
pytestmark = persistence.pytestmark


def catalog(world, *, expose_columns: bool = True, complete_inventory: bool = True):
    world.requester.role = "admin"
    product = world.products[0]
    product.ownership_acknowledged = True
    table_type = world.db.scalar(select(AssetType).where(AssetType.code == "table"))
    column_type = world.db.scalar(select(AssetType).where(AssetType.code == "column"))
    contains = world.db.scalar(
        select(AssetRelationshipType).where(AssetRelationshipType.code == "contains")
    )
    # Publication outputs carry explicit governance, including fixtures for schema compatibility.
    source = SourceSystem(
        code=uuid4().hex,
        name=uuid4().hex,
        source_type="mysql",
        data_domain_id=product.domain_id,
    )
    world.db.add(source)
    world.db.flush()
    qname = f"mysql://publication/{uuid4().hex}/table"
    table = Asset(
        source_system_id=source.id,
        asset_type_id=table_type.id,
        name="table",
        external_qualified_name=qname,
        metadata_json={
            "primary_key": None,
            "foreign_keys": [],
            "indexes": [],
            "constraints": [],
        },
    )
    column = Asset(
        source_system_id=source.id,
        asset_type_id=column_type.id,
        name="id",
        external_qualified_name=qname + "/id",
        metadata_json={
            "native_type": "decimal(10,2)",
            "nullable": False,
            "precision": 10,
            "scale": 2,
            "constraints": [],
        },
    )
    world.db.add_all([table, column])
    world.db.flush()
    world.db.add(
        AssetRelationship(
            relationship_type_id=contains.id,
            source_asset_id=table.id,
            target_asset_id=column.id,
        )
    )
    for asset in [table, column] if expose_columns else [table]:
        world.db.add(DataProductAsset(data_product_id=product.id, asset_id=asset.id))
    world.db.flush()
    world.db.expire_all()
    if complete_inventory:
        complete_fixture_output_inventory(world.db, table)
    doc = {
        "apiVersion": "v1.1.0",
        "kind": "DataProduct",
        "id": product.family.public_id,
        "name": product.name,
        "version": "1.0.0",
        "domain": world.db.get(persistence.Domain, product.domain_id).name,
        "type": product.type,
        "description": {"purpose": product.definition},
        "status": "active",
        "team": {"members": [{"username": world.owner.username, "role": "owner"}]},
        "customProperties": [
            {
                "property": "marketplace",
                "vendor": "marketplace",
                "value": {
                    "profile": "marketplace-publishing-v1",
                    "domain_id": product.domain_id,
                    "environment": "catalog",
                    "owner_reference_kind": "username",
                    "update_frequency": "daily",
                },
            }
        ],
        "outputPorts": [
            {
                "name": "out",
                "customProperties": [
                    {
                        "property": "marketplace",
                        "vendor": "marketplace",
                        "value": {
                            "profile": "marketplace-publishing-v1",
                            "elements": [
                                {
                                    "logical_name": "table",
                                    "kind": "table",
                                    "qualified_name": qname,
                                },
                                {
                                    "logical_name": "id",
                                    "kind": "column",
                                    "qualified_name": qname + "/id",
                                    "parent": "table",
                                },
                            ],
                        },
                    }
                ],
            }
        ],
    }
    if not expose_columns:
        doc["outputPorts"][0]["customProperties"][0]["value"]["elements"].pop()
    return product, table, column, doc


def programmatic_catalog(world):
    # API/MCP fixtures promise a Table; its complete typed Columns remain physical schema evidence.
    return catalog(world, expose_columns=False)


def test_repaired_standard_validates_and_stale_revision_requires_revalidation(world):
    # Correcting a diagnostic must reach the real checked publication plan, not just pass a parser helper.
    product, _table, _column, declaration = programmatic_catalog(world)
    world.db.commit()
    broken = deepcopy(declaration)
    broken["apiVersion"] = "v1.0.0"
    with pytest.raises(HTTPException) as rejected:
        publishing.validate_publication(
            PublicationRequest(declaration=broken, data_product_id=product.id),
            world.db,
            world.requester,
        )
    assert rejected.value.status_code == 422
    assert json_object(rejected.value.detail)["code"] == "STANDARD_VERSION"
    repaired = PublicationRequest(declaration=declaration, data_product_id=product.id)
    validation = publishing.validate_publication(repaired, world.db, world.requester)
    assert validation.valid and validation.ready_to_publish
    with pytest.raises(HTTPException) as stale:
        publishing.validate_publication(
            repaired.model_copy(update={"expected_revision": "0" * 64}),
            world.db,
            world.requester,
        )
    assert stale.value.status_code == 409
    detail = json_object(stale.value.detail)
    assert detail["code"] == "PUBLICATION_REVISION_CONFLICT"
    assert "validate again" in str(detail["message"])
    assert publishing.validate_publication(
        repaired.model_copy(update={"expected_revision": validation.expected_revision}),
        world.db,
        world.requester,
    ).valid


def publish(world, product, doc, expected=None, channel: Channel = "steward_ui"):
    # Human-curated fixtures may explicitly expose Columns; programmatic tests must opt in to their channel.
    return publishing.publish(
        PublishRequest(
            declaration=doc,
            data_product_id=product.id,
            expected_current_version=expected,
            confirmed=True,
        ),
        world.db,
        world.requester,
        channel=channel,
    )


def publish_programmatic(world, product, doc, expected=None, channel: Channel = "api"):
    # Machine-publication tests retain the selected channel and its stricter Table-only contract.
    return publish(world, product, doc, expected, channel)


@pytest.mark.parametrize("channel", ["api", "mcp", "native_assistant"])
def test_programmatic_fixture_contract_keeps_explicit_columns_for_human_releases(
    world, channel
):
    # A fixture default must never turn a programmatic Column declaration into a permitted release.
    product, table, column, doc = catalog(world)
    world.db.commit()
    with pytest.raises(HTTPException) as rejected:
        publish(world, product, doc, channel=channel)
    assert rejected.value.status_code == 422
    assert json_object(rejected.value.detail)["code"] == "ASSET_TYPE_UNSUPPORTED"
    assert (
        world.db.scalar(
            select(DataProductRelease.id).where(
                DataProductRelease.data_product_id == product.id
            )
        )
        is None
    )
    assert set(
        world.db.scalars(
            select(DataProductAsset.asset_id).where(
                DataProductAsset.data_product_id == product.id
            )
        )
    ) == {table.id, column.id}


@pytest.mark.parametrize("channel", ["api", "mcp", "native_assistant"])
def test_programmatic_fixture_declares_only_tables_with_complete_schema(world, channel):
    # Machine releases retain the real typed physical Column without declaring Column membership.
    product, table, column, doc = programmatic_catalog(world)
    release = publish(world, product, doc, channel=channel)
    assert release.channel == channel
    assert set(
        world.db.scalars(
            select(DataProductAsset.asset_id).where(
                DataProductAsset.data_product_id == product.id
            )
        )
    ) == {table.id}
    elements = release.schema_snapshot["elements"]
    assert isinstance(elements, dict)
    assert any(
        isinstance(item, dict) and item["asset_id"] == column.id
        for item in elements.values()
    )


def environment_entry(product, environment="production", **overrides):
    return DataProduct(
        name=product.name,
        definition=product.definition,
        type=product.type,
        update_frequency=product.update_frequency,
        data_product_owner_id=product.data_product_owner_id,
        domain_id=product.domain_id,
        family_id=product.family_id,
        environment=environment,
        certification_status=False,
        **overrides,
    )


def test_environment_identity_and_final_membership_release(world):
    product, table, _column, _doc = catalog(world)
    production = environment_entry(product)
    world.db.add(production)
    world.db.flush()
    world.db.add(DataProductAsset(data_product_id=production.id, asset_id=table.id))
    world.db.flush()
    for invalid_entry in (
        environment_entry(product),
        environment_entry(product, "PRODUCTION"),
        environment_entry(
            product, "production", major_version=2, predecessor_id=product.id
        ),
        environment_entry(
            world.products[1], "catalog", major_version=2, predecessor_id=product.id
        ),
    ):
        with pytest.raises(DBAPIError), world.db.begin_nested():
            world.db.add(invalid_entry)
            world.db.flush()
    with pytest.raises(DBAPIError), world.db.begin_nested():
        world.db.execute(
            update(DataProduct)
            .where(DataProduct.id == production.id)
            .values(environment="other")
        )
    world.db.execute(
        delete(DataProductAsset).where(
            DataProductAsset.data_product_id == product.id,
            DataProductAsset.asset_id == table.id,
        )
    )
    world.db.refresh(table)
    assert table.product_family_id == product.family_id
    world.db.execute(
        delete(DataProductAsset).where(
            DataProductAsset.data_product_id == production.id
        )
    )
    world.db.refresh(table)
    assert table.product_family_id is None
    world.db.add(
        DataProductAsset(data_product_id=world.products[1].id, asset_id=table.id)
    )
    world.db.flush()
    world.db.refresh(table)
    assert table.product_family_id == world.products[1].family_id


def test_complete_evidence_original_yaml_and_current_release_view(world):
    product, table, _column, doc = programmatic_catalog(world)
    cached_release = product.current_published_release
    assert cached_release is None
    original = (
        "# Submitted pipeline declaration\n# " + "x" * 70000 + "\n" + json.dumps(doc)
    )
    result = publishing.publish(
        PublishRequest(
            declaration=original, data_product_id=product.id, confirmed=True
        ),
        world.db,
        world.requester,
        channel="api",
        provenance=ReleaseProvenance(
            repository="https://example.test/catalog",
            commit="a" * 40,
            pipeline="publish-product",
            run="42",
        ),
    )
    release = world.db.get(DataProductRelease, result.id)
    assert release is not None
    assert product.current_published_release is not None
    assert product.current_published_release.id == result.id
    assert release.original_submitted_yaml == original
    assert release.declaration_source == "submitted_yaml"
    assert release.declaration_sha256 == publishing.content_hash(doc)
    assert release.schema_snapshot_sha256 == publishing.content_hash(
        release.schema_snapshot
    )
    assert release.standard_version == "v1.1.0"
    assert release.policy_version == "marketplace-publishing-policy-v1"
    assert release.family_id == product.family_id and release.environment == "catalog"
    assert release.source_repository == "https://example.test/catalog"
    assert (release.source_commit, release.source_pipeline, release.source_run) == (
        "a" * 40,
        "publish-product",
        "42",
    )
    assert release.actor_snapshot["id"] == world.requester.id
    assert world.owner.username in json.dumps(release.resolved_references)
    assert table.external_qualified_name is not None
    assert table.external_qualified_name in json.dumps(release.resolved_references)
    assert release.validation_report["provenance"] == "supplied_unverified"
    doc["version"] = "1.0.1"
    patch = publish(world, product, doc, "1.0.0", channel="api")
    next_release = world.db.get(DataProductRelease, patch.id)
    assert next_release.predecessor_release_id == release.id
    assert next_release.declaration_source == "submitted_json"
    assert next_release.original_submitted_yaml is None
    assert next_release.validation_report["provenance"] == "not_supplied"
    assert product.current_published_release is not None
    assert product.current_published_release.id == patch.id


def test_generated_ui_declaration_is_not_original_submission(world):
    product, _table, _column, doc = catalog(world)
    result = publish(world, product, doc, channel="steward_ui")
    release = world.db.get(DataProductRelease, result.id)
    assert release.declaration_source == "generated_ui"
    assert release.original_submitted_yaml is None
    assert product.publication_method == "steward_ui"
    doc["version"] = "1.0.1"
    with pytest.raises(HTTPException):
        publishing.publish(
            PublishRequest(
                declaration=json.dumps(doc),
                data_product_id=product.id,
                expected_current_version="1.0.0",
                confirmed=True,
            ),
            world.db,
            world.requester,
            channel="steward_ui",
        )


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"predecessor_release_id": None}, "predecessor"),
        ({"environment": "production"}, "family and environment"),
        ({"declaration_source": "generated_ui"}, "origin"),
        ({"original_submitted_yaml": "submitted YAML"}, "origin"),
    ],
)
def test_database_release_identity_and_origin_guards(world, changes, message):
    product, _table, _column, doc = programmatic_catalog(world)
    first = publish(world, product, doc, channel="api")
    release = world.db.get(DataProductRelease, first.id)
    assert release is not None
    evidence = {
        column.name: getattr(release, column.name)
        for column in DataProductRelease.__table__.columns
        if column.name not in {"id", "created_at", "updated_at"}
    }
    evidence.update(version="1.0.1", predecessor_release_id=first.id)
    evidence.update(changes)
    with pytest.raises(DBAPIError, match=message), world.db.begin_nested():
        world.db.execute(insert(DataProductRelease).values(**evidence))


def test_cached_snapshot_cannot_hide_breaking_catalog_change(world):
    product, _table, column, doc = catalog(world)
    first = publish(world, product, doc)
    release = world.db.get(DataProductRelease, first.id)
    assert column.metadata_json is not None
    column.metadata_json = {**column.metadata_json, "scale": 3}
    world.db.flush()
    cached = deepcopy(release.schema_snapshot)
    cached["elements"]["out/id"]["metadata"]["scale"] = 3
    set_committed_value(release, "schema_snapshot", cached)
    doc["version"] = "1.1.0"
    with pytest.raises(HTTPException) as error:
        publish(world, product, doc, "1.0.0")
    assert error.value.status_code == 422


def test_complete_examples_publish_with_selected_shared_outputs_and_private_conflict(
    world,
):
    old, table, column, _doc = catalog(world)
    world.owner.role = "admin"
    domain = world.db.get(persistence.Domain, old.domain_id)
    domain.name = "Customer"
    qualified_name = "mysql://example/customer/customers"
    table.external_qualified_name = qualified_name
    column.external_qualified_name = qualified_name + "/customer_id"
    contact = Asset(
        source_system_id=table.source_system_id,
        asset_type_id=column.asset_type_id,
        name="contact",
        external_qualified_name=qualified_name + "/contact",
        metadata_json={
            "native_type": "varchar(100)",
            "nullable": True,
            "constraints": [],
        },
    )
    world.db.add(contact)
    world.db.flush()
    contains = world.db.scalar(
        select(AssetRelationshipType).where(AssetRelationshipType.code == "contains")
    )
    world.db.add(
        AssetRelationship(
            relationship_type_id=contains.id,
            source_asset_id=table.id,
            target_asset_id=contact.id,
        )
    )
    world.db.execute(
        delete(DataProductAsset).where(DataProductAsset.data_product_id == old.id)
    )
    world.db.flush()
    complete_fixture_output_inventory(world.db, table)
    folder = (
        Path(__file__).resolve().parents[3] / "docs/design/publishing-examples-odps"
    )

    def declaration(filename):
        doc = parse_declaration((folder / filename).read_text())
        publishing.extension(doc["customProperties"])["domain_id"] = domain.id
        team = doc["team"]
        assert isinstance(team, dict)
        members = team["members"]
        assert isinstance(members, list) and isinstance(members[0], dict)
        members[0]["username"] = world.owner.username
        return doc

    first_doc = declaration("independent-1.0.0.yaml")
    before = list(world.db.scalars(select(DataProduct.id)))
    preview = validate_fixture_publication(
        PublicationRequest(declaration=first_doc), world.db, world.owner
    )
    assert preview.advisory and preview.valid and not preview.evidence_issues
    assert list(world.db.scalars(select(DataProduct.id))) == before
    assert not list(
        world.db.scalars(
            select(DataProductAsset.id).where(DataProductAsset.asset_id == table.id)
        )
    )
    first = publishing.publish(
        PublishRequest(declaration=first_doc, confirmed=True),
        world.db,
        world.owner,
        channel="api",
    )
    product = world.db.get(DataProduct, first.data_product_id)
    release = world.db.get(DataProductRelease, first.id)
    assert release.source_pipeline == "publish-customer-reference"
    assert first.declaration == first_doc
    assert not release.validation_report["evidence_issues"]
    second_doc = declaration("compatible-1.1.0.yaml")
    minor = publishing.publish(
        PublishRequest(
            declaration=second_doc,
            data_product_id=product.id,
            expected_current_version="1.0.0",
            confirmed=True,
        ),
        world.db,
        world.owner,
        channel="mcp",
    )
    assert minor.data_product_id == product.id
    major_doc = declaration("major-2.0.0.yaml")
    publishing.extension(major_doc["customProperties"])["predecessor_id"] = product.id
    major = publishing.publish(
        PublishRequest(
            declaration=major_doc,
            family_id=product.family_id,
            predecessor_id=product.id,
            confirmed=True,
        ),
        world.db,
        world.owner,
        channel="api",
    )
    assert major.data_product_id != product.id
    assert world.db.get(DataProduct, major.data_product_id).predecessor_id == product.id
    memberships = list(
        world.db.execute(
            select(DataProductAsset.data_product_id, DataProductAsset.asset_id)
            .where(DataProductAsset.asset_id.in_([table.id, column.id, contact.id]))
            .order_by(DataProductAsset.id)
        )
    )
    assert set(memberships) == {
        (product.id, table.id),
        (major.data_product_id, table.id),
    }
    # Programmatic membership promises Tables; every release still freezes the complete physical Columns.
    for response in (first, minor, major):
        stored_elements = response.schema_snapshot["elements"]
        assert isinstance(stored_elements, dict)
        stored_ids: set[int] = set()
        for element in stored_elements.values():
            assert isinstance(element, dict)
            identity = element["asset_id"]
            assert isinstance(identity, int)
            stored_ids.add(identity)
        assert stored_ids == {table.id, column.id, contact.id}
    invalid_doc = declaration("invalid-unrelated-1.0.0.yaml")
    with pytest.raises(HTTPException) as error:
        publishing.publish(
            PublishRequest(declaration=invalid_doc, confirmed=True),
            world.db,
            world.owner,
            channel="api",
        )
    assert error.value.status_code == 409
    assert "ASSET_FAMILY_CONFLICT" in str(error.value.detail)
    assert product.name not in str(error.value.detail)
    assert "qualified_name" in str(error.value.detail)
    assert (
        list(
            world.db.execute(
                select(DataProductAsset.data_product_id, DataProductAsset.asset_id)
                .where(DataProductAsset.asset_id.in_([table.id, column.id, contact.id]))
                .order_by(DataProductAsset.id)
            )
        )
        == memberships
    )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("native_type", "varchar(1)"),
        ("precision", 11),
        ("scale", 3),
        ("nullable", True),
    ],
)
def test_schema_assertions_reject_physical_contradictions_with_exact_paths(
    world, field, value
):
    product, _table, _column, doc = catalog(world)
    doc["outputPorts"][0]["customProperties"][0]["value"]["elements"][1]["schema"] = {
        field: value
    }
    with pytest.raises(HTTPException) as error:
        validate_fixture_publication(
            PublicationRequest(declaration=doc, data_product_id=product.id),
            world.db,
            world.requester,
        )
    assert "SCHEMA_CONTRADICTION" in str(error.value.detail)
    assert f"/outputPorts/0/customProperties/0/value/elements/1/schema/{field}" in str(
        error.value.detail
    )


def test_schema_unknown_is_reported_and_not_treated_as_empty_constraints(world):
    product, table, _column, doc = catalog(world)
    assert table.metadata_json is not None
    incomplete_metadata = deepcopy(table.metadata_json)
    incomplete_metadata.pop("constraints")
    table.metadata_json = incomplete_metadata
    world.db.flush()
    doc["outputPorts"][0]["customProperties"][0]["value"]["elements"][0]["schema"] = {
        "constraints": []
    }
    preview = validate_fixture_publication(
        PublicationRequest(declaration=doc, data_product_id=product.id),
        world.db,
        world.requester,
    )
    assert any(
        issue.code == "SCHEMA_EVIDENCE_INCOMPLETE"
        and issue.path.endswith("/schema/constraints")
        for issue in preview.evidence_issues
    )
    complete_metadata = deepcopy(incomplete_metadata)
    complete_metadata["constraints"] = []
    table.metadata_json = complete_metadata
    world.db.flush()
    next_preview = validate_fixture_publication(
        PublicationRequest(declaration=doc, data_product_id=product.id),
        world.db,
        world.requester,
    )
    assert not any(
        issue.path.endswith("/elements/0/schema/constraints")
        for issue in next_preview.evidence_issues
    )


def test_conflicting_predecessor_assertion_and_family_id_cannot_grant_sharing(world):
    product, _table, _column, doc = catalog(world)
    publish(world, product, doc)
    doc["version"] = "2.0.0"
    doc["customProperties"][0]["value"]["predecessor_id"] = product.id + 1
    with pytest.raises(HTTPException) as conflict:
        validate_fixture_publication(
            PublicationRequest(
                declaration=doc, family_id=product.family_id, predecessor_id=product.id
            ),
            world.db,
            world.requester,
        )
    assert "TARGET_IDENTITY" in str(conflict.value.detail)
    doc["customProperties"][0]["value"]["predecessor_id"] = product.id
    with pytest.raises(HTTPException):
        validate_fixture_publication(
            PublicationRequest(
                declaration=doc,
                family_id=world.products[1].family_id,
                predecessor_id=product.id,
            ),
            world.db,
            world.requester,
        )


@pytest.mark.parametrize(
    "failure", ["missing", "archived", "wrong_type", "inactive_type"]
)
def test_unavailable_output_has_stable_qualified_name_path(world, failure):
    product, _table, column, doc = catalog(world)
    if failure == "missing":
        doc["outputPorts"][0]["customProperties"][0]["value"]["elements"][1][
            "qualified_name"
        ] += "/missing"
    elif failure == "archived":
        column.status = "archived"
    elif failure == "wrong_type":
        doc["outputPorts"][0]["customProperties"][0]["value"]["elements"][1]["kind"] = (
            "view"
        )
    else:
        column.asset_type.is_active = False
    world.db.flush()
    with pytest.raises(HTTPException) as error:
        validate_fixture_publication(
            PublicationRequest(declaration=doc, data_product_id=product.id),
            world.db,
            world.requester,
        )
    assert error.value.status_code == 422
    assert "/outputPorts/0/customProperties/0/value/elements/1/qualified_name" in str(
        error.value.detail
    )


def test_declaration_content_never_updates_shared_user_or_physical_schema(world):
    product, table, column, doc = catalog(world)
    before_metadata = deepcopy(column.metadata_json)
    before_owner_name = world.owner.firstname
    doc["team"]["members"][0]["name"] = "Not an update to the shared person"
    doc["description"]["customProperties"] = [
        {
            "property": "monitoring",
            "vendor": "example",
            "value": {"sql": "DELETE FROM users", "code": "raise RuntimeError()"},
        }
    ]
    doc["outputPorts"][0]["customProperties"].append(
        {
            "property": "passive-content",
            "vendor": "example",
            "value": {"sql": "DROP TABLE asset"},
        }
    )
    first = publish(world, product, doc)
    assert first.declaration == doc
    assert world.owner.firstname == before_owner_name
    assert column.metadata_json == before_metadata
    assert world.db.get(Asset, table.id) is not None


def test_family_identifier_without_publication_authority_grants_nothing(world):
    product, _table, _column, doc = catalog(world)
    publish(world, product, doc)
    world.requester.role = "guest"
    world.db.flush()
    doc["version"] = "2.0.0"
    with pytest.raises(HTTPException) as denied:
        validate_fixture_publication(
            PublicationRequest(
                declaration=doc, family_id=product.family_id, predecessor_id=product.id
            ),
            world.db,
            world.requester,
        )
    assert denied.value.status_code == 403
    assert "PUBLICATION_AUTHORIZATION" in str(denied.value.detail)


def test_publication_rechecks_claim_after_successful_advisory_preview(world):
    product, table, column, doc = catalog(world)
    publish(world, product, doc)
    extra = Asset(
        source_system_id=table.source_system_id,
        name="optional",
        asset_type_id=column.asset_type_id,
        external_qualified_name=f"mysql://publication/{uuid4().hex}/optional",
        metadata_json={
            "native_type": "varchar(100)",
            "nullable": True,
            "constraints": [],
        },
    )
    world.db.add(extra)
    world.db.flush()
    contains = world.db.scalar(
        select(AssetRelationshipType).where(AssetRelationshipType.code == "contains")
    )
    world.db.add(
        AssetRelationship(
            relationship_type_id=contains.id,
            source_asset_id=table.id,
            target_asset_id=extra.id,
        )
    )
    world.db.flush()
    doc["version"] = "1.1.0"
    doc["outputPorts"][0]["customProperties"][0]["value"]["elements"].append(
        {
            "logical_name": "optional",
            "kind": "column",
            "qualified_name": extra.external_qualified_name,
            "parent": "table",
        }
    )
    preview = validate_fixture_publication(
        PublicationRequest(
            declaration=doc,
            data_product_id=product.id,
            expected_current_version="1.0.0",
        ),
        world.db,
        world.requester,
    )
    assert preview.valid and preview.advisory
    other = world.products[1]
    world.db.add(DataProductAsset(data_product_id=other.id, asset_id=extra.id))
    world.db.commit()
    with pytest.raises(HTTPException) as conflict:
        publish(world, product, doc, "1.0.0")
    assert conflict.value.status_code == 409
    assert "ASSET_FAMILY_CONFLICT" in str(conflict.value.detail)
    assert product.current_published_version == "1.0.0"
    assert (
        world.db.scalar(
            select(DataProductAsset.data_product_id).where(
                DataProductAsset.asset_id == extra.id
            )
        )
        == other.id
    )


@pytest.mark.parametrize("precision", [10, 11])
def test_catalog_attribute_and_metadata_disagreement_is_not_silently_overridden(
    world, precision
):
    product, _table, column, doc = catalog(world)
    definition = world.db.scalar(
        select(AssetAttributeType).where(
            AssetAttributeType.asset_type_id == column.asset_type_id,
            AssetAttributeType.code == "precision",
        )
    )
    if definition is None:
        definition = AssetAttributeType(
            asset_type_id=column.asset_type_id,
            code="precision",
            name="Precision",
            data_type="integer",
        )
        world.db.add(definition)
        world.db.flush()
    assert definition.data_type == "integer"
    world.db.add(
        AssetAttributeValue(
            asset_id=column.id,
            attribute_type_id=definition.id,
            asset_type_id=column.asset_type_id,
            data_type="integer",
            value_integer=precision,
            position=0,
        )
    )
    world.db.flush()
    doc["outputPorts"][0]["customProperties"][0]["value"]["elements"][1]["schema"] = {
        "precision": 10.0
    }
    request = PublicationRequest(declaration=doc, data_product_id=product.id)
    if precision == 10:
        assert validate_fixture_publication(request, world.db, world.requester).valid
    else:
        with pytest.raises(HTTPException) as contradictory:
            validate_fixture_publication(request, world.db, world.requester)
        assert "CATALOG_EVIDENCE_CONFLICT" in str(contradictory.value.detail)


def test_adoption_patch_minor_major_keep_contracts_and_immutable_evidence(world):
    product, table, column, doc = programmatic_catalog(world)
    first = publish(world, product, doc, channel="api")
    assert first.version == "1.0.0"
    assert product.publication_method == "steward_ui"
    assert first.actor_user_id == world.requester.id and first.channel == "api"
    assert product.family_public_id == doc["id"]
    doc["version"] = "1.0.1"
    doc["description"]["purpose"] = "Revised descriptive purpose"
    patch = publish(world, product, doc, "1.0.0", "mcp")
    assert patch.channel == "mcp" and product.current_published_version == "1.0.1"
    first_description = first.declaration["description"]
    patch_description = patch.declaration["description"]
    assert isinstance(first_description, dict) and isinstance(patch_description, dict)
    assert first_description["purpose"] != patch_description["purpose"]
    assert column.metadata_json is not None
    column.metadata_json = {**column.metadata_json, "scale": 3}
    world.db.flush()
    doc["version"] = "1.1.0"
    with pytest.raises(HTTPException) as breaking:
        publish(world, product, doc, "1.0.1")
    assert breaking.value.status_code == 422
    # Rollback preserves the previous release and live catalog state.
    world.db.expire_all()
    assert product.current_published_version == "1.0.1"
    doc["version"] = "2.0.0"
    major = publishing.publish(
        PublishRequest(
            declaration=doc,
            family_id=product.family_id,
            predecessor_id=product.id,
            confirmed=True,
        ),
        world.db,
        world.requester,
        channel="api",
    )
    second = world.db.get(DataProduct, major.data_product_id)
    assert second.id != product.id and second.family_id == product.family_id
    assert second.predecessor_id == product.id and second.major_version == 2
    assert second.publication_method == "programmatic"
    assert (
        len(
            world.db.scalars(
                select(DataProductAsset).where(DataProductAsset.asset_id == table.id)
            ).all()
        )
        == 2
    )
    assert {link.data_product_id for link in world.contract.data_products} == {
        p.id for p in world.products
    }
    assert (
        publishing.read_release(
            product.id, "1.0.0", world.db, world.requester
        ).schema_snapshot
        == first.schema_snapshot
    )


def test_agent_draft_nomination_acknowledgement_and_bearer_publication(world):
    original, table, column, doc = programmatic_catalog(world)
    world.db.execute(
        delete(DataProductAsset).where(DataProductAsset.data_product_id == original.id)
    )
    source = SourceSystem(
        code=uuid4().hex,
        name=uuid4().hex,
        source_type="mysql",
        data_domain_id=original.domain_id,
        is_active=True,
    )
    world.db.add(source)
    world.db.flush()
    table.source_system_id = source.id
    column.source_system_id = source.id
    world.db.flush()
    complete_fixture_output_inventory(world.db, table)
    world.db.expire_all()
    doc["id"] = str(uuid4())
    doc["name"] = "Independent agent publication"
    token_record, token = agents.create_token(
        world.db,
        world.requester,
        ExternalAgentTokenCreate(
            name="Publication automation",
            description="Isolated publication fixture",
            domain_id=original.domain_id,
            domain_role="lead_data_steward",
            permissions=[
                "data_product_create_publication_draft",
                "data_product_validate_publication",
                "data_product_publish",
                "data_product_publish.nominate_owner",
                "data_product_get",
                "data_product_list_releases",
                "data_product_get_release",
            ],
        ),
    )
    app.dependency_overrides[get_db] = lambda: world.db
    try:
        with TestClient(app) as client:
            headers = {"Authorization": f"Bearer {token}"}
            response = client.post(
                "/data-product-publication-drafts",
                headers=headers,
                json={"declaration": doc, "confirmed": True},
            )
            assert response.status_code == 201, response.text
            draft = response.json()
            assert draft["publication_method"] == "programmatic"
            assert draft["ownership_acknowledged"] is False
            bypass = DataProductUpdate.model_validate(
                {
                    **{field: draft[field] for field in DataProductWrite.model_fields},
                    "status": "published",
                }
            )
            with pytest.raises(HTTPException) as ordinary_publication:
                service.update_data_product(
                    draft["id"], bypass, world.db, world.requester
                )
            assert ordinary_publication.value.status_code == 409
            request = {
                "declaration": doc,
                "data_product_id": draft["id"],
                "confirmed": True,
            }
            denied = client.post(
                "/data-product-publications", headers=headers, json=request
            )
            assert denied.status_code == 422
            service.acknowledge_ownership(
                draft["id"],
                DataProductOwnershipAcknowledgement(
                    motivation="I accept this programmatic Product."
                ),
                world.db,
                world.owner,
            )
            published = client.post(
                "/data-product-publications", headers=headers, json=request
            )
            assert published.status_code == 201, published.text
            assert published.json()["actor_user_id"] is None
            assert published.json()["actor_agent_id"] == token_record.agent_id
            assert published.json()["channel"] == "api"
            assert (
                client.get(
                    f"/data-products/{draft['id']}/releases", headers=headers
                ).json()["total"]
                == 1
            )
            assert (
                client.post(
                    "/data-product-publications",
                    headers={"Authorization": "Bearer invalid"},
                    json=request,
                ).status_code
                == 401
            )
    finally:
        app.dependency_overrides.clear()


def test_published_membership_cannot_be_unlinked_by_administrative_bulk_writes(world):
    # New majors publish Table memberships; their Columns remain inferred schema evidence.
    product, table, column, doc = catalog(world, expose_columns=False)
    publish(world, product, doc)
    doc["version"] = "2.0.0"
    release = publishing.publish(
        PublishRequest(
            declaration=doc,
            family_id=product.family_id,
            predecessor_id=product.id,
            confirmed=True,
        ),
        world.db,
        world.requester,
        channel="steward_ui",
    )
    second = world.db.get(DataProduct, release.data_product_id)
    with pytest.raises(HTTPException) as managed:
        service.link_asset(second.id, table.id, world.db, world.requester)
    assert managed.value.status_code == 409
    with pytest.raises(HTTPException) as conflict:
        service.link_asset(world.products[1].id, table.id, world.db, world.requester)
    assert conflict.value.status_code == 409
    # Every published major keeps exactly its declared outputs, including direct administrative writes.
    for target in (product, second):
        with (
            pytest.raises(
                DBAPIError, match="published_product_asset_removal_forbidden"
            ),
            world.db.begin_nested(),
        ):
            world.db.execute(
                delete(DataProductAsset).where(
                    DataProductAsset.data_product_id == target.id,
                    DataProductAsset.asset_id == table.id,
                )
            )
    world.db.expire_all()
    assert table.product_family_id == product.family_id
    assert publishing.drift(
        product.id, "1.0.0", world.db, world.requester
    ).membership_matches


@pytest.mark.parametrize("change", ["family", "predecessor", "method", "major"])
def test_database_prevents_identity_reassignment_including_bulk_writes(world, change):
    product, _table, _column, _doc = catalog(world)
    values = {
        "family": {"family_id": world.products[1].family_id},
        "predecessor": {"predecessor_id": world.products[1].id},
        "method": {"publication_method": "programmatic"},
        "major": {"major_version": 2},
    }[change]
    with pytest.raises(DBAPIError), world.db.begin_nested():
        world.db.execute(
            update(DataProduct).where(DataProduct.id == product.id).values(**values)
        )


def test_release_and_versioned_metadata_reject_bulk_bypasses_and_version_ui_edits(
    world,
):
    product, _table, _column, doc = catalog(world)
    release = publish(world, product, doc)
    for statement in [
        update(DataProductRelease)
        .where(DataProductRelease.id == release.id)
        .values(version="1.0.9"),
        delete(DataProductRelease).where(DataProductRelease.id == release.id),
        update(DataProduct)
        .where(DataProduct.id == product.id)
        .values(definition="bypass"),
        update(DataProduct)
        .where(DataProduct.id == product.id)
        .values(definition=product.definition.upper()),
    ]:
        with pytest.raises(DBAPIError), world.db.begin_nested():
            world.db.connection().execute(statement)
    data = DataProductUpdate.model_validate(
        {
            **{
                field: getattr(product, field)
                for field in DataProductWrite.model_fields
            },
            "definition": "bypass",
        }
    )
    saved = service.update_data_product(product.id, data, world.db, world.requester)
    assert saved.definition == "bypass"
    assert saved.current_published_version == "1.0.1"
    assert (
        world.db.get(DataProductRelease, release.id).declaration == release.declaration
    )


def test_exact_qname_resolution_rejects_case_substitution_and_duplicates(world):
    product, table, _column, doc = catalog(world)
    changed = deepcopy(doc)
    assert table.external_qualified_name is not None
    changed["outputPorts"][0]["customProperties"][0]["value"]["elements"][0][
        "qualified_name"
    ] = table.external_qualified_name.upper()
    with pytest.raises(HTTPException) as wrong_case:
        validate_fixture_publication(
            PublicationRequest(declaration=changed, data_product_id=product.id),
            world.db,
            world.requester,
        )
    assert wrong_case.value.status_code == 422
    duplicate = Asset(
        asset_type_id=table.asset_type_id,
        name="duplicate",
        external_qualified_name=table.external_qualified_name,
    )
    world.db.add(duplicate)
    world.db.flush()
    with pytest.raises(HTTPException) as ambiguous:
        validate_fixture_publication(
            PublicationRequest(declaration=doc, data_product_id=product.id),
            world.db,
            world.requester,
        )
    assert ambiguous.value.status_code == 422


def test_database_blocks_cross_family_direct_membership_without_service(world):
    _product, table, _column, _doc = catalog(world)
    with pytest.raises(DBAPIError), world.db.begin_nested():
        world.db.connection().execute(
            text(
                "INSERT INTO data_product_asset (data_product_id,asset_id) VALUES (:p,:a)"
            ),
            {"p": world.products[1].id, "a": table.id},
        )


def test_domain_deletion_preserves_published_evidence_and_memberships(world):
    product, table, _column, doc = catalog(world)
    release = publish(world, product, doc)
    product_id, family_id, domain_id = (
        product.id,
        product.family_id,
        product.domain_id,
    )
    release_id, asset_id = release.id, table.id
    contract_product_ids = {
        link.data_product_id for link in world.contract.data_products
    }
    with pytest.raises(HTTPException) as error:
        domain_service.delete_domain(domain_id, world.db, world.requester)
    assert error.value.status_code == 409
    assert world.db.get(persistence.Domain, domain_id) is not None
    assert world.db.get(DataProductRelease, release_id) is not None
    assert world.db.get(Asset, asset_id).product_family_id == family_id
    assert (
        world.db.scalar(
            select(DataProductAsset.id).where(
                DataProductAsset.data_product_id == product_id,
                DataProductAsset.asset_id == asset_id,
            )
        )
        is not None
    )
    world.db.expire(world.contract, ["data_products"])
    assert {
        link.data_product_id for link in world.contract.data_products
    } == contract_product_ids


def test_drift_reports_archived_assets_while_published_memberships_are_retained(
    world,
):
    product, table, column, doc = catalog(world)
    first = publish(world, product, doc)
    assert column.metadata_json is not None
    assert (
        publishing.drift(
            product.id, "1.0.0", world.db, world.requester
        ).changed_logical_elements
        == []
    )
    column.metadata_json = {**column.metadata_json, "precision": 20}
    world.db.flush()
    assert (
        "out/id"
        in publishing.drift(
            product.id, "1.0.0", world.db, world.requester
        ).changed_logical_elements
    )
    # Physical deletion is forbidden; archival preserves membership and reports catalog drift.
    with (
        pytest.raises(DBAPIError, match="published_product_asset_removal_forbidden"),
        world.db.begin_nested(),
    ):
        world.db.execute(delete(Asset).where(Asset.id == column.id))
    column.status = "archived"
    world.db.flush()
    result = publishing.drift(product.id, "1.0.0", world.db, world.requester)
    assert not result.missing_asset_ids
    assert "out/id" in result.changed_logical_elements
    assert (
        publishing.read_release(
            product.id, "1.0.0", world.db, world.requester
        ).schema_snapshot
        == first.schema_snapshot
    )


@pytest.mark.parametrize("independent_table", [False, True])
def test_additive_minor_and_breaking_major_compare_immutable_snapshots(
    world, independent_table
):
    # Supported Table outputs capture newly observed Columns without adding Column memberships.
    product, table, column, doc = catalog(world, expose_columns=False)
    assert table.external_qualified_name is not None
    first = publish(world, product, doc)
    parent = table
    parent_name = "table"
    elements = doc["outputPorts"][0]["customProperties"][0]["value"]["elements"]
    if independent_table:
        parent = Asset(
            source_system_id=table.source_system_id,
            asset_type_id=table.asset_type_id,
            name="independent_table",
            external_qualified_name=table.external_qualified_name + "/independent",
            metadata_json={
                "primary_key": None,
                "foreign_keys": [],
                "indexes": [],
                "constraints": [],
            },
        )
        world.db.add(parent)
        world.db.flush()
        parent_name = "independent_table"
        elements.append(
            {
                "logical_name": parent_name,
                "kind": "table",
                "qualified_name": parent.external_qualified_name,
            }
        )
    assert parent.external_qualified_name is not None
    addition = Asset(
        source_system_id=table.source_system_id,
        asset_type_id=column.asset_type_id,
        name="optional_name",
        external_qualified_name=parent.external_qualified_name + "/optional_name",
        metadata_json={
            "native_type": "varchar(255)",
            "nullable": not independent_table,
            "constraints": [],
        },
    )
    world.db.add(addition)
    world.db.flush()
    containment = world.db.scalar(
        select(AssetRelationshipType).where(AssetRelationshipType.code == "contains")
    )
    assert containment is not None
    world.db.add(
        AssetRelationship(
            relationship_type_id=containment.id,
            source_asset_id=parent.id,
            target_asset_id=addition.id,
        )
    )
    world.db.flush()
    complete_fixture_output_inventory(world.db, parent)
    doc["version"] = "1.1.0"
    minor = publish(world, product, doc, "1.0.0")
    assert minor.schema_snapshot != first.schema_snapshot
    assert column.metadata_json is not None
    column.metadata_json = {**column.metadata_json, "native_type": "varchar(64)"}
    world.db.flush()
    doc["version"] = "2.0.0"
    with pytest.raises(HTTPException) as shared_drift:
        publishing.publish(
            PublishRequest(
                declaration=doc,
                family_id=product.family_id,
                predecessor_id=product.id,
                confirmed=True,
            ),
            world.db,
            world.requester,
            channel="steward_ui",
        )
    assert shared_drift.value.status_code == 422
    # A breaking major can replace its Table interface while the predecessor retains its physical promises.
    if not independent_table:
        replacement = Asset(
            source_system_id=table.source_system_id,
            asset_type_id=table.asset_type_id,
            name="replacement_table",
            external_qualified_name=table.external_qualified_name + "/replacement",
            metadata_json=dict(table.metadata_json or {}),
        )
        world.db.add(replacement)
        world.db.flush()
        assert replacement.external_qualified_name is not None
        replacement_column = Asset(
            source_system_id=table.source_system_id,
            asset_type_id=column.asset_type_id,
            name="optional_name",
            external_qualified_name=replacement.external_qualified_name
            + "/optional_name",
            metadata_json=dict(addition.metadata_json or {}),
        )
        world.db.add(replacement_column)
        world.db.flush()
        world.db.add(
            AssetRelationship(
                relationship_type_id=containment.id,
                source_asset_id=replacement.id,
                target_asset_id=replacement_column.id,
            )
        )
        world.db.flush()
        complete_fixture_output_inventory(world.db, replacement)
        elements.append(
            {
                "logical_name": "replacement_table",
                "kind": "table",
                "qualified_name": replacement.external_qualified_name,
            }
        )
    elements[:] = [
        element for element in elements if element["logical_name"] != "table"
    ]
    major = publishing.publish(
        PublishRequest(
            declaration=doc,
            family_id=product.family_id,
            predecessor_id=product.id,
            confirmed=True,
        ),
        world.db,
        world.requester,
        channel="steward_ui",
    )
    assert major.schema_snapshot != minor.schema_snapshot
    assert (
        publishing.read_release(
            product.id, "1.1.0", world.db, world.requester
        ).schema_snapshot
        == minor.schema_snapshot
    )


@pytest.mark.parametrize("version", [None, "1.0.0"])
def test_database_rejects_clearing_or_rewinding_current_release(world, version):
    product, _table, _column, doc = catalog(world)
    publish(world, product, doc)
    doc["version"] = "1.0.1"
    publish(world, product, doc, "1.0.0")
    with pytest.raises(DBAPIError), world.db.begin_nested():
        world.db.execute(
            update(DataProduct)
            .where(DataProduct.id == product.id)
            .values(current_published_version=version)
        )
    assert product.current_published_version == "1.0.1"


@pytest.mark.parametrize("failure", ["disabled", "ambiguous_email", "missing"])
def test_owner_resolution_requires_one_enabled_explicit_reference(world, failure):
    product, _table, _column, doc = catalog(world)
    if failure == "disabled":
        world.owner.is_disabled = True
    elif failure == "ambiguous_email":
        doc["team"]["members"][0]["username"] = world.owner.email
        doc["customProperties"][0]["value"]["owner_reference_kind"] = "email"
        world.db.add(
            User(
                username=uuid4().hex,
                email=world.owner.email,
                password="unused",
            )
        )
    else:
        doc["team"]["members"][0]["username"] = uuid4().hex
    world.db.flush()
    with pytest.raises(HTTPException) as rejected:
        validate_fixture_publication(
            PublicationRequest(declaration=doc, data_product_id=product.id),
            world.db,
            world.requester,
        )
    assert rejected.value.status_code == 422


def test_exact_qname_never_ignores_trailing_spaces(world):
    product, table, _column, doc = programmatic_catalog(world)
    assert table.external_qualified_name is not None
    doc["outputPorts"][0]["customProperties"][0]["value"]["elements"][0][
        "qualified_name"
    ] = table.external_qualified_name + " "
    with pytest.raises(HTTPException) as rejected:
        validate_fixture_publication(
            PublicationRequest(declaration=doc, data_product_id=product.id),
            world.db,
            world.requester,
        )
    assert rejected.value.status_code == 422


def test_stale_release_and_cross_family_predecessor_are_rejected(world):
    product, _table, _column, doc = catalog(world)
    publish(world, product, doc)
    doc["version"] = "1.0.1"
    with pytest.raises(HTTPException) as stale:
        publish(world, product, doc, "1.0.1")
    assert stale.value.status_code == 409
    doc["version"] = "2.0.0"
    with pytest.raises(HTTPException) as cross_family:
        publishing.publish(
            PublishRequest(
                declaration=doc,
                family_id=world.products[1].family_id,
                predecessor_id=product.id,
                confirmed=True,
            ),
            world.db,
            world.requester,
            channel="api",
        )
    assert cross_family.value.status_code in {409, 422}


def test_validation_refreshes_a_previously_loaded_current_version(world):
    product, _table, _column, doc = catalog(world)
    publish(world, product, doc)
    doc["version"] = "1.0.1"
    publish(world, product, doc, "1.0.0")
    doc["version"] = "1.0.2"
    set_committed_value(product, "current_published_version", "1.0.0")
    with pytest.raises(HTTPException) as stale:
        validate_fixture_publication(
            PublicationRequest(
                declaration=doc,
                data_product_id=product.id,
                expected_current_version="1.0.0",
            ),
            world.db,
            world.requester,
        )
    assert stale.value.status_code == 409


def test_validation_reads_locked_database_schema_not_cached_asset_metadata(world):
    product, _table, column, doc = catalog(world)
    publish(world, product, doc)
    assert column.metadata_json is not None
    world.db.execute(
        update(Asset)
        .where(Asset.id == column.id)
        .values(metadata_json={**column.metadata_json, "native_type": "varchar(64)"})
        .execution_options(synchronize_session=False)
    )
    doc["version"] = "1.0.1"
    with pytest.raises(HTTPException) as incompatible:
        validate_fixture_publication(
            PublicationRequest(
                declaration=doc,
                data_product_id=product.id,
                expected_current_version="1.0.0",
            ),
            world.db,
            world.requester,
        )
    assert incompatible.value.status_code == 422


@pytest.mark.parametrize("failure", ["role", "nomination", "publication", "domain"])
def test_agent_draft_authority_is_explicit_and_exact_domain(world, failure):
    product, _table, _column, doc = catalog(world)
    permissions = {
        "data_product_create_publication_draft",
        "data_product_publish",
        "data_product_publish.nominate_owner",
    }
    if failure == "nomination":
        permissions.remove("data_product_publish.nominate_owner")
    elif failure == "publication":
        permissions.remove("data_product_publish")
    actor = AgentPrincipal(
        agent_id=1,
        credential_id=1,
        name="Denied publisher",
        domain_id=product.domain_id + 1 if failure == "domain" else product.domain_id,
        domain_role="reader" if failure == "role" else "lead_data_steward",
        permissions=frozenset(permissions),
    )
    with pytest.raises(HTTPException) as rejected:
        publishing.create_draft(
            PublishRequest(declaration=doc, confirmed=True), world.db, actor
        )
    assert rejected.value.status_code == 403
