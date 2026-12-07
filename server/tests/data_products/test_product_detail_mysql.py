"""Product detail, immutable YAML and staged major workflows use isolated PostgreSQL."""

from copy import deepcopy

import pytest
import yaml
from fastapi import HTTPException
from sqlalchemy import event, func, select

from app.audit.service import set_audit_actor
from app.authorization.principal import AgentPrincipal
from app.data_products import detail_service as detail
from app.data_products import publication_service as publishing
from app.data_products import service
from app.data_products.model import (
    DataProduct,
    DataProductAsset,
    DataProductOwnershipTask,
    DataProductRelease,
)
from app.data_products.publication_schemas import PublishRequest, UiPublicationRequest
from app.data_products.schemas import (
    DataProductOwnershipAcknowledgement,
    DataProductUpdate,
)
from app.data_quality.service import read_product_assessments
from app.discovery.catalogue import PublicCatalogue
from app.discovery.router import product_assets
from app.domains.model import Domain
from tests.data_products.test_product_publications_mysql import (
    catalog,
    programmatic_catalog,
    publish,
)
from tests.data_products.test_product_publications_mysql import pytestmark as pytestmark
from tests.data_products.test_product_publications_mysql import world as world


def stage(world, product, assets):
    # Explicit confirmation stages only a reviewed next-major plan.
    data = UiPublicationRequest(
        version="2.0.0", new_major=True, exposed_asset_ids=assets
    )
    plan = publishing.validate_ui_publication(
        product.id, data, world.db, world.requester
    )
    return publishing.create_ui_major_proposal(
        product.id,
        data.model_copy(
            update={"confirmed": True, "expected_revision": plan.expected_revision}
        ),
        world.db,
        world.requester,
    )


def test_original_yaml_is_byte_faithful_after_later_metadata_and_catalog_changes(world):
    # Historical viewing uses original submission bytes, including CRLF, comments and Unicode.
    product, _table, column, doc = programmatic_catalog(world)
    raw = "# Déclaration originale\r\n" + yaml.safe_dump(
        doc, sort_keys=False, allow_unicode=True
    ).replace("\n", "\r\n")
    first = publishing.publish(
        PublishRequest(declaration=raw, data_product_id=product.id, confirmed=True),
        world.db,
        world.requester,
        channel="api",
    )
    later = deepcopy(doc)
    later["version"] = "1.0.1"
    later["description"]["purpose"] = "A later business purpose"
    publish(world, product, later, expected="1.0.0", channel="api")
    assert isinstance(column.metadata_json, dict)
    column.metadata_json = {**column.metadata_json, "precision": 11}
    world.db.commit()
    viewed = detail.release_yaml(product.id, first.version, world.db, world.requester)
    assert viewed.yaml_text is not None
    assert viewed.release.publisher is not None
    assert viewed.yaml_text.encode("utf-8") == raw.encode("utf-8")
    assert not viewed.generated and not viewed.is_current
    assert viewed.release.publisher.id == world.requester.id
    assert all(check.status == "passed" for check in viewed.checks[:-1])
    assert viewed.checks[-1].status == "initial"
    assert publishing.drift(
        product.id, first.version, world.db, world.requester
    ).changed_logical_elements


def test_generated_yaml_comes_only_from_selected_immutable_release(world):
    # A UI declaration is honestly labelled and cannot absorb later live Asset edits.
    product, table, _column, _doc = catalog(world)
    request = UiPublicationRequest(version="1.0.0")
    plan = publishing.validate_ui_publication(
        product.id, request, world.db, world.requester
    )
    result = publishing.publish_ui(
        product.id,
        request.model_copy(
            update={
                "confirmed": True,
                "expected_revision": plan.expected_revision,
            }
        ),
        world.db,
        world.requester,
    )
    before = detail.release_yaml(product.id, result.version, world.db, world.requester)
    table.name = "Current catalog name"
    world.db.commit()
    after = detail.release_yaml(product.id, result.version, world.db, world.requester)
    assert before.yaml_text == after.yaml_text
    assert (
        after.generated
        and after.source_label == "Generated from the published release."
    )
    assert after.yaml_text is not None
    assert yaml.safe_load(after.yaml_text) == result.declaration


def test_creation_actor_is_only_real_create_audit_and_not_first_publisher(world):
    # A steward's existing creation receipt stays separate from the engineer's later publication.
    world.requester.firstname = "Erin"
    world.requester.lastname = "Publisher"
    world.owner.firstname = "Olivia"
    world.owner.lastname = "Creator"
    world.db.flush()
    # Create a fresh Product under the real creator instead of fabricating a second create receipt.
    template = world.products[0]
    set_audit_actor(world.db, world.owner)
    product = DataProduct(
        name="Creator-attributed Product",
        definition=template.definition,
        type=template.type,
        update_frequency=template.update_frequency,
        data_product_owner_id=world.owner.id,
        domain_id=template.domain_id,
        certification_status=False,
    )
    world.db.add(product)
    world.db.flush()
    world.products[0] = product
    product, _table, _column, doc = catalog(world)
    publish(world, product, doc)
    response = detail.publication_detail(product.id, world.db, world.requester)
    assert response.creation_actor is not None
    assert response.current_release is not None
    assert response.current_release.publisher is not None
    assert response.creation_actor.id == world.owner.id
    assert response.creation_actor.name == "Olivia Creator"
    assert response.current_release.publisher.id == world.requester.id
    assert response.current_release.publisher.name == "Erin Publisher"
    assert response.next_major.available and response.next_major.version == "2.0.0"


def test_legacy_detail_has_no_fabricated_actor_release_or_version(world):
    # Legacy classification is not evidence of a creation route or validated publication.
    original = world.products[0]
    product = DataProduct(
        name="Unadopted legacy entry",
        definition=original.definition,
        type=original.type,
        update_frequency=original.update_frequency,
        data_product_owner_id=original.data_product_owner_id,
        domain_id=original.domain_id,
        certification_status=False,
        creation_method_known=False,
        legacy_baseline=True,
    )
    world.db.add(product)
    world.db.commit()
    response = detail.publication_detail(product.id, world.db, world.requester)
    assert response.creation_actor is None and response.current_release is None
    assert not response.creation_method_known and not response.next_major.available


def test_staged_major_requires_fresh_acknowledgement_and_keeps_consumers(world):
    # Staging never publishes, copies certification, or moves the predecessor's contracts.
    product, table, column, doc = catalog(world)
    product.certification_status = True
    publish(world, product, doc)
    consumers = [link.id for link in product.contract_associations]
    staged = stage(world, product, [table.id])
    entry = world.db.get(DataProduct, staged.id)
    assert entry.predecessor_id == product.id and entry.family_id == product.family_id
    assert (
        entry.status == "build"
        and not entry.certification_status
        and not entry.ownership_acknowledged
    )
    assert entry.current_published_version is None and not entry.contract_associations
    # Anonymous Product readers must not learn the identity of an unpublished staged sibling.
    anonymous = product_assets(product.id, PublicCatalogue(world.db))
    assert all(not item.sibling_data_products for item in anonymous.items)
    assert [link.id for link in product.contract_associations] == consumers
    assert (
        world.db.scalar(
            select(DataProductOwnershipTask).where(
                DataProductOwnershipTask.data_product_id == entry.id
            )
        ).status
        == "pending"
    )
    assert {
        row.asset_id
        for row in world.db.scalars(
            select(DataProductAsset).where(
                DataProductAsset.data_product_id == product.id
            )
        )
    } == {table.id, column.id}
    with pytest.raises(HTTPException):
        publishing.publish_ui(
            entry.id,
            UiPublicationRequest(
                version="2.0.0",
                confirmed=True,
                expected_revision="0" * 64,
            ),
            world.db,
            world.requester,
        )
    service.acknowledge_ownership(
        entry.id,
        DataProductOwnershipAcknowledgement(
            motivation="I accept responsibility for this new major"
        ),
        world.db,
        world.owner,
    )
    proposal = UiPublicationRequest(version="2.0.0")
    plan = publishing.validate_ui_publication(
        entry.id, proposal, world.db, world.requester
    )
    result = publishing.publish_ui(
        entry.id,
        proposal.model_copy(
            update={
                "confirmed": True,
                "expected_revision": plan.expected_revision,
            }
        ),
        world.db,
        world.requester,
    )
    assert result.predecessor_release_id is not None
    published_memberships = product_assets(product.id, PublicCatalogue(world.db))
    shared = next(
        item for item in published_memberships.items if item.asset.id == table.id
    )
    assert [sibling.id for sibling in shared.sibling_data_products] == [entry.id]
    assert (
        detail.release_yaml(entry.id, result.version, world.db, world.requester)
        .checks[-1]
        .status
        == "new_major"
    )


def test_direct_ui_major_publish_cannot_skip_staging(world):
    # Even the browser adapter cannot reuse predecessor approval to immediately publish a copy.
    product, table, _column, doc = catalog(world)
    publish(world, product, doc)
    data = UiPublicationRequest(
        version="2.0.0", new_major=True, exposed_asset_ids=[table.id]
    )
    plan = publishing.validate_ui_publication(
        product.id, data, world.db, world.requester
    )
    with pytest.raises(HTTPException):
        publishing.publish_ui(
            product.id,
            data.model_copy(
                update={
                    "confirmed": True,
                    "expected_revision": plan.expected_revision,
                }
            ),
            world.db,
            world.requester,
        )
    assert (
        world.db.scalar(
            select(func.count())
            .select_from(DataProductRelease)
            .where(DataProductRelease.data_product_id == product.id)
        )
        == 1
    )


def test_shared_memberships_are_authorized_and_distinct(world):
    # A viewer sees only readable sibling identities; direct per-major membership stays separate.
    product, table, column, doc = catalog(world)
    publish(world, product, doc)
    staged = stage(world, product, [table.id])
    response = detail.asset_memberships(product.id, world.db, world.requester)
    memberships = {item.asset_id: item.siblings for item in response.items}
    assert [item.id for item in memberships[table.id]] == [staged.id]
    assert memberships[column.id] == []
    # One physical Asset shared by major entries contributes once to each Product, not twice through joins.
    assessments = read_product_assessments(
        world.db, [product.id, staged.id], recalculate=False
    )
    assert assessments[product.id].total_assets == 2
    assert assessments[staged.id].total_assets == 1
    entry = world.db.get(DataProduct, staged.id)
    other_domain = Domain(
        name="Restricted sibling scope",
        description="",
        functional_owner_id=world.requester.id,
    )
    world.db.add(other_domain)
    world.db.flush()
    entry.domain_id = other_domain.id
    world.db.commit()
    actor = AgentPrincipal(
        agent_id=1,
        credential_id=1,
        name="Domain reader",
        domain_id=product.domain_id,
        domain_role="reader",
        permissions=frozenset({"data_product_get"}),
    )
    assert all(
        not item.siblings
        for item in detail.asset_memberships(product.id, world.db, actor).items
    )


def test_managed_link_unlink_and_metadata_cannot_bypass_publication(world):
    # Ordinary governance enrichment remains available while interface and purpose require a release.
    product, table, _column, doc = catalog(world)
    publish(world, product, doc)
    for operation in (service.link_asset, service.unlink_asset):
        with pytest.raises(HTTPException) as error:
            operation(product.id, table.id, world.db, world.requester)
        assert error.value.status_code == 409
    unchanged = DataProductUpdate.model_validate(
        {
            "name": product.name,
            "definition": product.definition,
            "type": product.type,
            "update_frequency": product.update_frequency,
            "data_product_owner_id": product.data_product_owner_id,
            "domain_id": product.domain_id,
            "certification_status": True,
            "icon": "star",
            "status": product.status,
        }
    )
    service.update_data_product(product.id, unchanged, world.db, world.requester)
    assert product.icon == "star" and product.certification_status
    # Steward saves now create a validated patch instead of rejecting every managed edit.
    original = detail.release_yaml(
        product.id, "1.0.0", world.db, world.requester
    ).yaml_text
    saved = service.update_data_product(
        product.id,
        unchanged.model_copy(update={"definition": "Versioned clarification"}),
        world.db,
        world.requester,
    )
    assert saved.current_published_version == "1.0.1"
    assert (
        detail.release_yaml(product.id, "1.0.0", world.db, world.requester).yaml_text
        == original
    )
    assert publishing.read_release(
        product.id, "1.0.1", world.db, world.requester
    ).declaration["description"] == {"purpose": "Versioned clarification"}


def test_staging_rolls_back_claims_entry_and_task_on_unexpected_failure(
    world, monkeypatch
):
    # Failed staging never leaves a partial major or an ownership task attached to nothing.
    product, table, _column, doc = catalog(world)
    publish(world, product, doc)
    world.db.commit()
    counts = {
        model: world.db.scalar(select(func.count()).select_from(model))
        for model in (
            DataProduct,
            DataProductAsset,
            DataProductOwnershipTask,
            DataProductRelease,
        )
    }

    def fail(*_args, **_kwargs):
        raise RuntimeError("Injected staging failure")

    monkeypatch.setattr(publishing.catalogue, "entities_changed", fail)
    with pytest.raises(RuntimeError, match="Injected"):
        stage(world, product, [table.id])
    assert not world.db.in_transaction()
    assert {
        model: world.db.scalar(select(func.count()).select_from(model))
        for model in counts
    } == counts


def test_history_is_numeric_before_pagination_not_lexical_order(world):
    # Two-digit versions must sort numerically before pagination.
    product, _table, _column, doc = catalog(world)
    publish(world, product, doc)
    original = world.db.scalar(
        select(DataProductRelease).where(
            DataProductRelease.data_product_id == product.id
        )
    )
    fields = {
        column.name: getattr(original, column.name)
        for column in DataProductRelease.__table__.columns
        if column.name not in {"id", "created_at", "updated_at"}
    }
    previous = original
    versions = [f"1.{minor}.0" for minor in range(1, 11)] + ["1.10.1", "1.10.2"]
    for version in versions:
        stored = deepcopy(doc)
        stored["version"] = version
        release = DataProductRelease(
            **{
                **fields,
                "version": version,
                "declaration": stored,
                "declaration_sha256": publishing.content_hash(stored),
                "predecessor_release_id": previous.id,
            }
        )
        world.db.add(release)
        world.db.flush()
        product.current_published_version = version
        world.db.flush()
        previous = release
    world.db.commit()
    page = publishing.list_releases(
        product.id, world.db, world.requester, offset=0, limit=2
    )
    assert [item.version for item in page.items] == ["1.10.2", "1.10.1"]
    assert page.total == 13
    assert [
        item.version
        for item in publishing.list_releases(
            product.id, world.db, world.requester, offset=2, limit=2
        ).items
    ] == ["1.10.0", "1.9.0"]
    compact = detail.list_release_summaries(
        product.id, world.db, world.requester, offset=0, limit=2
    )
    assert [item.version for item in compact.items] == ["1.10.2", "1.10.1"]
    assert compact.total == 13 and compact.offset == 0 and compact.limit == 2
    assert [
        item.version
        for item in detail.list_release_summaries(
            product.id, world.db, world.requester, offset=2, limit=2
        ).items
    ] == ["1.10.0", "1.9.0"]


def test_compact_summary_matches_full_mapper_without_selecting_large_evidence(world):
    # Compatibility and publisher fields remain identical while large immutable evidence stays in the database.
    product, _table, _column, doc = catalog(world)
    published = publish(world, product, doc)
    stored = publishing.read_release(
        product.id, published.version, world.db, world.requester
    )
    expected = detail.release_summary(stored, world.db)
    statements = []
    connection = world.db.connection()

    def record(_connection, _cursor, statement, _parameters, _context, _executemany):
        statements.append(statement)

    event.listen(connection, "before_cursor_execute", record)
    try:
        compact = detail.list_release_summaries(
            product.id, world.db, world.requester, offset=0, limit=20
        )
    finally:
        event.remove(connection, "before_cursor_execute", record)
    assert compact.items == [expected]
    release_select = next(
        statement for statement in statements if "source_repository" in statement
    )
    assert "original_submitted_yaml" not in release_select
    assert "schema_snapshot" not in release_select
    assert "data_product_release.declaration" not in release_select
    assert "data_product_release.validation_report AS" not in release_select
    assert "jsonb_path_query_array" in release_select.lower()
    assert "yaml_text" not in compact.model_dump()["items"][0]


@pytest.mark.parametrize("denied", ["grant", "domain", None])
def test_compact_release_summary_requires_history_grant_and_exact_domain(world, denied):
    # The new projection cannot bypass the existing release-history authorization boundary.
    product, _table, _column, doc = catalog(world)
    publish(world, product, doc)
    actor = AgentPrincipal(
        agent_id=1,
        credential_id=1,
        name="Summary reader",
        domain_id=product.domain_id + 1 if denied == "domain" else product.domain_id,
        domain_role="reader",
        permissions=frozenset(
            {"data_product_get"}
            if denied == "grant"
            else {"data_product_list_releases"}
        ),
    )
    if denied:
        with pytest.raises(HTTPException) as error:
            detail.list_release_summaries(
                product.id, world.db, actor, offset=0, limit=20
            )
        assert error.value.status_code == (404 if denied == "domain" else 403)
    else:
        assert (
            detail.list_release_summaries(
                product.id, world.db, actor, offset=0, limit=20
            ).total
            == 1
        )
