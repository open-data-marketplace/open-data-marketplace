"""Actual YAML publication treats mapped Asset descriptions as explicit atomic metadata commands."""

from copy import deepcopy
from typing import cast
from uuid import uuid4

import pytest
import yaml
from fastapi import HTTPException
from pydantic import JsonValue
from sqlalchemy import delete, func, select

from app.application_domains.model import ApplicationDomain
from app.application_domains.responsibility import UserApplicationDomainResponsibility
from app.assets.model import Asset
from app.audit.model import AuditRecord
from app.data_products import publication_service as publication
from app.data_products.model import DataProduct, DataProductAsset, DataProductRelease
from app.data_products.publication_schemas import (
    Channel,
    PublicationRequest,
    PublishRequest,
    UiPublicationRequest,
)
from app.data_products.schemas import DataProductOwnershipAcknowledgement
from app.data_products.service import acknowledge_ownership
from app.source_systems.model import SourceSystem
from app.users.domain_responsibility import UserDomainResponsibility
from tests.data_products.test_product_publications_mysql import (
    programmatic_catalog as catalog,
)
from tests.data_products.test_product_publications_mysql import pytestmark as pytestmark
from tests.data_products.test_product_publications_mysql import world as world
from tests.external_applications.test_external_applications_mysql import (
    transport as transport,
)
from tests.publication_fixture import (
    complete_fixture_output_inventory,
    reassign_fixture_output_source,
)

OMITTED = object()


def obj(value: object) -> dict[str, JsonValue]:
    # Assert JSON object evidence before inspecting its named business fields.
    assert isinstance(value, dict)
    return cast(dict[str, JsonValue], value)


def seq(value: object) -> list[JsonValue]:
    # Assertions keep missing or malformed release collections visible as test failures.
    assert isinstance(value, list)
    return cast(list[JsonValue], value)


def at(value: object, *parts: str | int) -> JsonValue:
    # Follow a known declaration/snapshot path without treating arbitrary JSON as an object.
    for part in parts:
        value = seq(value)[part] if isinstance(part, int) else obj(value)[part]
    return cast(JsonValue, value)


def elements(
    document: object, direction: str = "outputPorts"
) -> list[dict[str, JsonValue]]:
    # Use the actual Marketplace mapping location rather than logical names or ODPS port descriptions.
    return [
        obj(value)
        for value in seq(
            at(document, direction, 0, "customProperties", 0, "value", "elements")
        )
    ]


def snapshot_element(
    snapshot: object, asset: Asset, direction: str = "elements"
) -> dict[str, JsonValue]:
    # Programmatic identity keys derive from Qualified Names, not optional author-provided labels.
    matches = [
        obj(value)
        for value in obj(at(snapshot, direction)).values()
        if obj(value).get("asset_id") == asset.id
    ]
    assert len(matches) == 1
    return matches[0]


def multiple_output_catalog(world):
    # Atomic multi-Asset commands use two supported Tables, not an unsupported Column declaration.
    product, table, _, document = catalog(world)
    assert table.external_qualified_name is not None
    peer = Asset(
        name="Independent output",
        asset_type_id=table.asset_type_id,
        source_system_id=table.source_system_id,
        external_qualified_name=table.external_qualified_name + "/peer",
        metadata_json=deepcopy(table.metadata_json),
    )
    world.db.add(peer)
    world.db.flush()
    complete_fixture_output_inventory(world.db, peer)
    world.db.add(DataProductAsset(data_product_id=product.id, asset_id=peer.id))
    world.db.flush()
    document["outputPorts"][0]["customProperties"][0]["value"]["elements"].append(
        {
            "logical_name": "peer",
            "kind": "table",
            "qualified_name": peer.external_qualified_name,
        }
    )
    return product, table, peer, document


def submit(world, product, document, *, channel: Channel = "api", **fields):
    # Exercise safe YAML parsing and the complete locked publication service on every invocation.
    raw = (
        document
        if isinstance(document, str)
        else yaml.safe_dump(document, sort_keys=False)
    )
    return publication.publish(
        PublishRequest(
            declaration=raw, data_product_id=product.id, confirmed=True, **fields
        ),
        world.db,
        world.requester,
        channel=channel,
    )


def asset_audits(db, asset, *, after=0):
    # Normal field-name audit receipts stay separate from content retained in the governed release.
    return list(
        db.scalars(
            select(AuditRecord).where(
                AuditRecord.object_type == "asset",
                AuditRecord.object_id == str(asset.id),
                AuditRecord.operation == "update",
                AuditRecord.id > after,
            )
        )
    )


@pytest.mark.parametrize(
    "initial,intent,expected",
    [
        ("Existing", OMITTED, "Existing"),
        ("", OMITTED, ""),
        ("", None, None),
        (None, OMITTED, None),
        ("Existing", "Replacement", "Replacement"),
        (None, "New description", "New description"),
        ("Existing", None, None),
        ("Existing", "", None),
        ("Existing", " \t\n ", None),
        ("Existing", " " * 70000, None),
        ("Existing", "null", "null"),
        ("Existing", "  Preserved spacing  ", "  Preserved spacing  "),
        ("Same", "Same", "Same"),
        (None, None, None),
    ],
)
def test_presence_set_clear_and_noop_survive_yaml_snapshot_and_audit(
    world, initial, intent, expected
):
    # Omission preserves values; explicit empty values clear only this exact mapped table.
    product, table, column, document = catalog(world)
    table.description, column.description = initial, "Independent column description"
    unrelated = Asset(
        asset_type_id=table.asset_type_id,
        name=table.name,
        external_qualified_name=f"unrelated://{uuid4().hex}",
        description="Unrelated",
    )
    world.db.add(unrelated)
    if intent is not OMITTED:
        elements(document)[0]["description"] = intent
    world.db.commit()
    raw = "# exact original declaration\r\n" + yaml.safe_dump(
        document, sort_keys=False
    ).replace("\n", "\r\n")
    # Catalogue setup is audited too; measure only receipts created by this publication.
    audit_start = world.db.scalar(select(func.max(AuditRecord.id))) or 0
    result = submit(world, product, raw)
    assert world.db.get(Asset, table.id).description == expected
    assert (
        world.db.get(Asset, column.id).description == "Independent column description"
    )
    assert result.original_submitted_yaml == raw
    assert snapshot_element(result.schema_snapshot, table)["description"] == expected
    assert (
        snapshot_element(result.schema_snapshot, column)["description"]
        == column.description
    )
    assert ("description" in elements(result.declaration)[0]) is (intent is not OMITTED)
    assert len(asset_audits(world.db, table, after=audit_start)) == int(
        initial != expected
    )
    assert not asset_audits(world.db, column, after=audit_start)
    changes = [
        obj(value)
        for value in seq(result.validation_report["asset_description_changes"])
    ]
    assert len(changes) == int(initial != expected)
    if changes:
        assert changes[0]["asset_id"] == table.id
        assert changes[0]["before"] == initial and changes[0]["after"] == expected
        assert result.actor_user_id == world.requester.id


def test_bare_yaml_null_and_independent_table_presence_are_independent(world):
    # A bare key is explicit null, while the mapped parent with no description remains untouched.
    product, table, other_table, document = multiple_output_catalog(world)
    table.description, other_table.description = "Table stays", "Other table clears"
    elements(document)[1]["description"] = None
    world.db.commit()
    raw = yaml.safe_dump(document, sort_keys=False).replace(
        "description: null", "description:"
    )
    result = submit(world, product, raw)
    assert world.db.get(Asset, table.id).description == "Table stays"
    assert world.db.get(Asset, other_table.id).description is None
    assert "description" not in elements(result.declaration)[0]
    assert elements(result.declaration)[1]["description"] is None
    assert result.original_submitted_yaml == raw


def scoped_publisher(world, product, assets, responsibility=None):
    # Publication stewardship is independent of downward-only Application Domain metadata authority.
    domain = ApplicationDomain(
        name=uuid4().hex,
        description="Application",
        application_domain_owner_id=world.owner.id,
    )
    world.db.add(domain)
    world.db.flush()
    source = SourceSystem(
        code=uuid4().hex,
        name=uuid4().hex,
        source_type="mysql",
        data_domain_id=product.domain_id,
        application_domain_id=domain.id,
    )
    world.db.add(source)
    world.db.flush()
    for asset in assets:
        asset.source_system_id = source.id
    for asset in assets:
        if asset.asset_type.code == "table":
            reassign_fixture_output_source(world.db, asset, source)
    world.requester.role = "guest"
    world.db.add(
        UserDomainResponsibility(
            user_id=world.requester.id,
            domain_id=product.domain_id,
            role="lead_data_steward",
        )
    )
    if responsibility:
        world.db.add(
            UserApplicationDomainResponsibility(
                user_id=world.requester.id,
                application_domain_id=domain.id,
                role=responsibility,
            )
        )
    world.db.commit()
    return domain


@pytest.mark.parametrize("intent", [OMITTED, "Requested", None, "Existing"])
def test_publication_authority_alone_never_grants_asset_writes(world, intent):
    # Even a requested no-op set needs metadata permission; omission requires only ordinary publication rights.
    product, table, column, document = catalog(world)
    table.description = "Existing"
    scoped_publisher(world, product, [table, column])
    if intent is not OMITTED:
        elements(document)[0]["description"] = intent
    if intent is OMITTED:
        result = submit(world, product, document)
        assert (
            snapshot_element(result.schema_snapshot, table)["description"] == "Existing"
        )
    else:
        with pytest.raises(HTTPException) as error:
            submit(world, product, document)
        assert error.value.status_code == 403
        assert obj(error.value.detail)["code"] == "ASSET_DESCRIPTION_AUTHORIZATION"
        assert str(at(error.value.detail, "issues", 0, "path")).endswith(
            "/elements/0/description"
        )
        assert (
            world.db.scalar(select(func.count()).select_from(DataProductRelease)) == 0
        )
    assert world.db.get(Asset, table.id).description == "Existing"


@pytest.mark.parametrize("responsibility", ["data_engineer", "data_custodian"])
@pytest.mark.parametrize("channel", ["api", "mcp", "native_assistant"])
def test_scoped_metadata_publishers_share_the_same_service(
    world, responsibility, channel
):
    # All existing programmatic adapters reuse the same independently authorized command.
    product, table, other_table, document = multiple_output_catalog(world)
    scoped_publisher(world, product, [table, other_table], responsibility)
    elements(document)[1]["description"] = "Scoped metadata update"
    result = submit(world, product, document, channel=channel)
    assert result.channel == channel
    assert world.db.get(Asset, other_table.id).description == "Scoped metadata update"


@pytest.mark.parametrize(
    "failure",
    ["qualified_name", "logical_only", "one_unauthorized", "commit", "indexing"],
)
def test_invalid_reference_authorization_and_late_failures_are_atomic(
    world, monkeypatch, failure
):
    # Failure on any mapped Asset or later publication step leaves no partial descriptions or release.
    product, table, other_table, document = multiple_output_catalog(world)
    table.description, other_table.description = "Before table", "Before other table"
    elements(document)[0]["description"] = "After table"
    elements(document)[1]["description"] = "After other table"
    if failure == "one_unauthorized":
        scoped_publisher(world, product, [table], "data_engineer")
    world.db.commit()
    if failure == "qualified_name":
        elements(document)[1]["qualified_name"] = "missing://not-a-catalog-asset"
    elif failure == "logical_only":
        del elements(document)[1]["qualified_name"]
    elif failure in ("commit", "indexing"):

        def fail(*_args, **_kwargs):
            # Simulate a failure after actual Asset writes and release evidence have been staged.
            world.db.flush()
            raise RuntimeError("Injected publication failure")

        if failure == "commit":
            monkeypatch.setattr(world.db, "commit", fail)
        else:
            monkeypatch.setattr(publication.catalogue, "entities_changed", fail)
    # Failed publication must preserve earlier setup receipts and add no mutation receipts.
    before_audits = [row.id for row in asset_audits(world.db, table)]
    with pytest.raises((HTTPException, RuntimeError)):
        submit(world, product, document)
    assert world.db.get(Asset, table.id).description == "Before table"
    assert world.db.get(Asset, other_table.id).description == "Before other table"
    assert world.db.get(DataProduct, product.id).current_published_version is None
    assert world.db.scalar(select(func.count()).select_from(DataProductRelease)) == 0
    assert [row.id for row in asset_audits(world.db, table)] == before_audits


def test_patch_and_identical_retry_preserve_later_edits_and_release_history(world):
    # Metadata is patch-compatible, and a receipt replay never reapplies its old explicit description.
    product, table, column, document = catalog(world)
    table.description = "First"
    world.db.commit()
    first = submit(world, product, document)
    document["version"] = "1.0.1"
    elements(document)[0]["description"] = "Second"
    second = submit(world, product, document, expected_current_version="1.0.0")
    assert second.comparison is not None
    assert second.comparison.minimum_version_category == "patch"
    assert snapshot_element(second.schema_snapshot, table)["description"] == "Second"
    table.description = "Later authorized catalog edit"
    world.db.commit()
    before = len(asset_audits(world.db, table))
    retry = submit(world, product, document, expected_current_version="1.0.0")
    assert retry.id == second.id
    assert table.description == "Later authorized catalog edit"
    assert len(asset_audits(world.db, table)) == before
    assert (
        snapshot_element(
            world.db.get(DataProductRelease, first.id).schema_snapshot, table
        )["description"]
        == "First"
    )
    assert world.db.scalar(select(func.count()).select_from(DataProductRelease)) == 2
    # A genuinely new release may intentionally reapply the same submitted description.
    document["version"] = "1.0.2"
    submit(world, product, document, expected_current_version="1.0.1")
    assert table.description == "Second"


def test_stale_validation_binds_the_before_description(world):
    # A planned override must not mask a catalog edit that happened after validation.
    product, table, column, document = catalog(world)
    table.description = "Before"
    elements(document)[0]["description"] = "Requested"
    world.db.commit()
    preview = publication.validate_publication(
        PublicationRequest(
            declaration=yaml.safe_dump(document), data_product_id=product.id
        ),
        world.db,
        world.requester,
    )
    assert table.description == "Before"
    assert (
        snapshot_element(preview.proposed_schema_snapshot, table)["description"]
        == "Requested"
    )
    assert any(
        change.code == "ASSET_DESCRIPTION_CHANGED"
        for change in preview.metadata_changes
    )
    table.description = "Changed after validation"
    world.db.commit()
    with pytest.raises(HTTPException) as error:
        submit(world, product, document, expected_revision=preview.expected_revision)
    assert obj(error.value.detail)["code"] == "PUBLICATION_REVISION_CONFLICT"
    assert world.db.get(Asset, table.id).description == "Changed after validation"


def test_programmatic_proposal_retains_original_intents_until_acknowledgement(world):
    # Ownership staging preserves the command but never edits catalog metadata before a release succeeds.
    product, table, column, document = catalog(world)
    table.description = "Before approval"
    world.db.execute(
        delete(DataProductAsset).where(DataProductAsset.data_product_id == product.id)
    )
    document["id"] = str(uuid4())
    elements(document)[0]["description"] = "After approval"
    raw = "# retained input\n" + yaml.safe_dump(document, sort_keys=False)
    world.db.commit()
    staged = publication.create_draft(
        PublishRequest(declaration=raw, confirmed=True), world.db, world.requester
    )
    draft = world.db.get(DataProduct, staged.id)
    assert draft is not None and draft.publication_proposal is not None
    assert draft.publication_proposal["original_submitted_yaml"] == raw
    assert (
        elements(draft.publication_proposal["declaration"])[0]["description"]
        == "After approval"
    )
    assert table.description == "Before approval"
    assert world.db.scalar(select(func.count()).select_from(DataProductRelease)) == 0
    with pytest.raises(HTTPException) as error:
        publication.ui_declaration(
            draft.id, UiPublicationRequest(version="1.0.0"), world.db, world.requester
        )
    assert obj(error.value.detail)["code"] == "PUBLICATION_PROPOSAL_REQUIRES_API"
    acknowledge_ownership(
        draft.id,
        DataProductOwnershipAcknowledgement(motivation="I accept accountability"),
        world.db,
        world.owner,
    )
    result = submit(world, draft, raw)
    assert table.description == "After approval" and draft.publication_proposal is None
    assert result.original_submitted_yaml == raw


def test_generated_ui_revision_never_reapplies_copied_programmatic_intent(world):
    # Descriptive snapshots and a previous API declaration are not a fresh UI metadata command.
    product, table, column, document = catalog(world)
    elements(document)[0]["description"] = "Original API intent"
    submit(world, product, document)
    table.description = "Later catalog edit"
    world.db.commit()
    scoped_publisher(world, product, [table, column])
    request = publication.ui_declaration(
        product.id,
        UiPublicationRequest(version="1.0.1", expected_current_version="1.0.0"),
        world.db,
        world.requester,
    )
    assert "description" not in elements(request.declaration)[0]
    result = publication.publish(
        request, world.db, world.requester, channel="steward_ui"
    )
    assert table.description == "Later catalog edit"
    assert (
        snapshot_element(result.schema_snapshot, table)["description"]
        == "Later catalog edit"
    )


def test_shared_asset_metadata_does_not_republish_sibling_or_rewrite_its_evidence(
    world,
):
    # Family sharing changes live catalog metadata, while each previously stored release stays immutable.
    product, table, column, document = catalog(world)
    table.description = "Historical shared metadata"
    world.db.commit()
    first = submit(world, product, document)
    major = deepcopy(document)
    major["version"] = "2.0.0"
    sibling = publication.publish(
        PublishRequest(
            declaration=yaml.safe_dump(major),
            confirmed=True,
            family_id=product.family_id,
            predecessor_id=product.id,
        ),
        world.db,
        world.requester,
        channel="api",
    )
    frozen = deepcopy(sibling.schema_snapshot)
    major["version"] = "2.0.1"
    elements(major)[0]["description"] = "Updated shared description"
    submit(
        world,
        world.db.get(DataProduct, sibling.data_product_id),
        major,
        expected_current_version="2.0.0",
    )
    assert product.current_published_version == "1.0.0"
    assert (
        world.db.get(DataProduct, sibling.data_product_id).current_published_version
        == "2.0.1"
    )
    assert world.db.get(DataProductRelease, sibling.id).schema_snapshot == frozen
    assert (
        snapshot_element(
            world.db.get(DataProductRelease, first.id).schema_snapshot, table
        )["description"]
        == "Historical shared metadata"
    )
    assert world.db.scalar(select(func.count()).select_from(DataProductRelease)) == 3


def test_standard_port_and_product_descriptions_are_not_asset_commands(world):
    # Only mapped extension intent writes Assets; the pinned standard's non-nullable description is unchanged.
    product, table, column, document = catalog(world)
    table.description = "Catalog"
    document["outputPorts"][0]["description"] = "Port documentation"
    scoped_publisher(world, product, [table, column])
    submit(world, product, document)
    assert table.description == "Catalog"
    document["version"] = "1.0.1"
    document["outputPorts"][0]["description"] = None
    with pytest.raises(HTTPException) as error:
        submit(world, product, document, expected_current_version="1.0.0")
    assert obj(error.value.detail)["code"] == "ODPS_SCHEMA"


@pytest.mark.parametrize("kind", ["application", "agent", "human"])
@pytest.mark.parametrize("intent", [OMITTED, "Requested set", None])
def test_real_rest_principals_cannot_borrow_an_admin_session_for_asset_writes(
    world, transport, kind, intent
):
    # Explicit machine tokens never inherit the credential issuer's or browser cookie's metadata authority.
    from app.external_agents import service as agents
    from app.external_agents.schemas import ExternalAgentTokenCreate
    from tests.external_applications.test_external_applications_mysql import (
        login,
        setup,
    )

    product, table, document, application, record, secret = setup(world)
    table.description = "Catalog description"
    world.db.commit()
    login(transport, world.requester)
    headers = {}
    if kind == "agent":
        record, secret = agents.create_token(
            world.db,
            world.requester,
            ExternalAgentTokenCreate(
                name="Description publication",
                description="Publication-only agent",
                domain_id=product.domain_id,
                domain_role="lead_data_steward",
                permissions=[
                    "data_product_publish",
                    "data_product_validate_publication",
                ],
            ),
        )
    if kind != "human":
        headers["Authorization"] = f"Bearer {secret}"
    if intent is not OMITTED:
        elements(document)[0]["description"] = intent
    payload = {
        "declaration": yaml.safe_dump(document, sort_keys=False),
        "data_product_id": product.id,
    }
    expected = 200 if kind == "human" or intent is OMITTED else 403
    preview = transport.post(
        "/data-product-publications/validate", headers=headers, json=payload
    )
    assert preview.status_code == expected, preview.text
    assert world.db.get(Asset, table.id).description == "Catalog description"
    response = transport.post(
        "/data-product-publications",
        headers=headers,
        json={**payload, "confirmed": True},
    )
    assert response.status_code == (201 if expected == 200 else 403), response.text
    if expected == 403:
        assert response.json()["detail"]["code"] == "ASSET_DESCRIPTION_AUTHORIZATION"
        assert (
            world.db.scalar(select(func.count()).select_from(DataProductRelease)) == 0
        )
        assert table.description == "Catalog description"
    elif kind == "human" and intent is not OMITTED:
        assert world.db.get(Asset, table.id).description == intent
    else:
        assert world.db.get(Asset, table.id).description == "Catalog description"
    # Ordinary catalog search reads the committed field; Assets have no separate semantic-index representation.
    if kind == "human" and intent == "Requested set":
        result = transport.get("/assets", params={"search": "Requested set"})
        assert result.status_code == 200
        assert table.id in {row["id"] for row in result.json()["items"]}


@pytest.mark.parametrize(
    "intent", [True, 123, [], {"text": "Not a description"}, "x" * 65536, "é" * 40000]
)
def test_invalid_description_values_are_profile_errors(world, intent):
    # Extending the vendor field does not weaken strict strings or the surrounding standard schema.
    product, table, column, document = catalog(world)
    elements(document)[0]["description"] = intent
    world.db.commit()
    with pytest.raises(HTTPException) as error:
        submit(world, product, document)
    assert obj(error.value.detail)["code"] == "PUBLICATION_PROFILE"
    assert world.db.scalar(select(func.count()).select_from(DataProductRelease)) == 0


def test_upstream_description_is_metadata_and_its_mapping_remains_contractual(world):
    # Explicit input mappings require the same metadata permission and retain all non-description compatibility rules.
    product, table, column, document = catalog(world)
    upstream = Asset(
        asset_type_id=table.asset_type_id,
        source_system_id=table.source_system_id,
        name="Upstream",
        origin="manual",
        status="active",
        external_qualified_name=f"upstream://{uuid4().hex}",
        description="Historical upstream",
        metadata_json=deepcopy(table.metadata_json),
    )
    world.db.add(upstream)
    world.db.flush()
    complete_fixture_output_inventory(world.db, upstream)
    world.db.commit()
    port = deepcopy(document["outputPorts"][0])
    port["name"] = "in"
    port["customProperties"][0]["value"]["elements"] = [
        {
            "logical_name": "upstream",
            "kind": "table",
            "qualified_name": upstream.external_qualified_name,
        }
    ]
    document["inputPorts"] = [port]
    first = submit(world, product, document)
    document["version"] = "1.0.1"
    port["customProperties"][0]["value"]["elements"][0]["description"] = None
    second = submit(world, product, document, expected_current_version="1.0.0")
    assert second.comparison is not None
    assert second.comparison.minimum_version_category == "patch"
    assert upstream.description is None
    assert (
        snapshot_element(first.schema_snapshot, upstream, "inputs")["description"]
        == "Historical upstream"
    )
    assert (
        snapshot_element(second.schema_snapshot, upstream, "inputs")["description"]
        is None
    )
    # Changing physical identity still conflicts at patch, even alongside a metadata intent.
    document["version"] = "1.0.2"
    port["customProperties"][0]["value"]["elements"][0]["qualified_name"] = (
        "invalid://identity"
    )
    with pytest.raises(HTTPException):
        submit(world, product, document, expected_current_version="1.0.1")
    assert world.db.get(DataProduct, product.id).current_published_version == "1.0.1"


def test_pending_proposal_rechecks_revoked_metadata_permissions(world):
    # An earlier authorized nomination is not a lasting permission to edit Assets when ownership is later accepted.
    product, table, column, document = catalog(world)
    domain = scoped_publisher(world, product, [table, column], "data_engineer")
    world.requester.role = "admin"
    world.db.execute(
        delete(DataProductAsset).where(DataProductAsset.data_product_id == product.id)
    )
    table.description = "Before"
    document["id"] = str(uuid4())
    elements(document)[0]["description"] = "Requested"
    world.db.commit()
    staged = publication.create_draft(
        PublishRequest(declaration=yaml.safe_dump(document), confirmed=True),
        world.db,
        world.requester,
    )
    draft = world.db.get(DataProduct, staged.id)
    acknowledge_ownership(
        draft.id,
        DataProductOwnershipAcknowledgement(motivation="I accept accountability"),
        world.db,
        world.owner,
    )
    world.requester.role = "guest"
    world.db.execute(
        delete(UserApplicationDomainResponsibility).where(
            UserApplicationDomainResponsibility.application_domain_id == domain.id
        )
    )
    world.db.commit()
    with pytest.raises(HTTPException) as error:
        submit(world, draft, document)
    assert obj(error.value.detail)["code"] == "ASSET_DESCRIPTION_AUTHORIZATION"
    assert world.db.get(Asset, table.id).description == "Before"
    assert world.db.get(DataProduct, draft.id).publication_proposal is not None
    assert world.db.scalar(select(func.count()).select_from(DataProductRelease)) == 0


def test_failed_patch_preserves_current_release_and_both_asset_descriptions(
    world, monkeypatch
):
    # A late failure during revision must restore the previous complete published state, not just an empty product.
    product, table, other_table, document = multiple_output_catalog(world)
    table.description, other_table.description = "Before table", "Before other table"
    world.db.commit()
    first = submit(world, product, document)
    document["version"] = "1.0.1"
    elements(document)[0]["description"] = "After table"
    elements(document)[1]["description"] = None

    def fail(*_args, **_kwargs):
        # Confirm the writes really reached the transaction before the downstream queue operation fails.
        world.db.flush()
        assert table.description == "After table" and other_table.description is None
        raise RuntimeError("Injected post-staging failure")

    monkeypatch.setattr(publication.catalogue, "entities_changed", fail)
    with pytest.raises(RuntimeError, match="Injected"):
        submit(world, product, document, expected_current_version="1.0.0")
    assert world.db.get(DataProduct, product.id).current_published_version == "1.0.0"
    assert world.db.get(Asset, table.id).description == "Before table"
    assert world.db.get(Asset, other_table.id).description == "Before other table"
    assert (
        world.db.get(DataProductRelease, first.id).schema_snapshot
        == first.schema_snapshot
    )
    assert world.db.scalar(select(func.count()).select_from(DataProductRelease)) == 1


def test_programmatic_view_descriptions_are_rejected_but_human_releases_retain_views(
    world,
):
    # Views remain human-curated outputs, never a bypass of the Table-only machine metadata contract.
    from app.assets.model import AssetType

    product, table, column, document = catalog(world)
    view_type = world.db.scalar(select(AssetType).where(AssetType.code == "view"))
    assert view_type is not None
    table.asset_type = view_type
    table.description = "Old view description"
    elements(document)[0]["kind"] = "view"
    elements(document)[0]["description"] = "Updated view description"
    complete_fixture_output_inventory(world.db, table)
    world.db.commit()
    with pytest.raises(HTTPException) as error:
        submit(world, product, document)
    assert obj(error.value.detail)["code"] == "ASSET_TYPE_UNSUPPORTED"
    assert table.description == "Old view description"
    assert world.db.scalar(select(func.count()).select_from(DataProductRelease)) == 0
    result = publication.publish(
        PublishRequest(
            declaration=document, data_product_id=product.id, confirmed=True
        ),
        world.db,
        world.requester,
        channel="steward_ui",
    )
    assert table.description == "Old view description"
    assert at(result.schema_snapshot, "elements", "out/table", "kind") == "view"
