"""Application authors create public Glossaries and human-owned draft meaning without publication."""

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.audit.model import AuditRecord
from app.business_terms import repository as term_repository
from app.business_terms.models.revision import (
    BusinessTermRevision,
    BusinessTermRevisionProperty,
)
from app.business_terms.models.term import BusinessTerm
from app.domains.feature_scope import ApplicationFeatureScope, DomainFeatureScope
from app.external_applications import catalog_write_service as writes
from app.external_applications import service as applications
from app.external_applications.catalog_schemas import (
    ApplicationDraftTermCreate,
    ApplicationGlossaryCreate,
)
from app.glossaries import service as glossaries
from app.glossaries.model import Glossary
from tests.external_applications.test_catalog_reads_mysql import catalogue as catalogue
from tests.external_applications.test_catalog_reads_mysql import (
    pytestmark as pytestmark,
)
from tests.external_applications.test_catalog_reads_mysql import transport as transport
from tests.external_applications.test_catalog_reads_mysql import world as world
from tests.external_applications.test_external_applications_mysql import login


@pytest.fixture
def writer(world, catalogue):
    # Both new authoring capabilities require deliberate selection, independently of catalogue reads.
    application = catalogue[3]
    application.permissions = sorted(
        {*application.permissions, "glossary_write", "business_term_create_draft"}
    )
    world.db.commit()
    return catalogue


def glossary_body(world):
    # A human owner is accountable for the vocabulary while the application remains its audit author.
    return {
        "name": "Integration vocabulary",
        "description": "Business vocabulary",
        "glossary_owner_id": world.owner.id,
    }


def term_body(world, glossary):
    # The reviewed definition starts as an ordinary first draft with optional descriptive properties.
    return {
        "glossary_id": glossary.id,
        "name": "Account",
        "definition": "A business account.",
        "business_term_owner_id": world.owner.id,
        "properties": [{"name": "Source", "value": "Integration"}],
    }


def test_glossary_create_edit_and_read_share_domain_and_application_audit(
    world, transport, writer
):
    # The creation receipt and normal reads agree; editing changes only name and description.
    product, _asset, _doc, application, _credential, headers, _foreign, _existing = (
        writer
    )
    created = transport.post(
        "/application/glossaries", headers=headers, json=glossary_body(world)
    )
    assert created.status_code == 201, created.text
    value = created.json()
    assert created.headers["cache-control"] == "no-store"
    assert value["domain_id"] == product.domain_id and value["status"] == "public"
    assert (
        value["glossary_owner_id"] == world.owner.id
        and value["glossary_parent_id"] is None
    )
    identifier = value["id"]
    edited = transport.put(
        f"/application/glossaries/{identifier}",
        headers=headers,
        json={"name": "Updated vocabulary", "description": "Updated definition"},
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["glossary_owner_id"] == world.owner.id
    assert (
        transport.get(f"/application/glossaries/{identifier}", headers=headers).json()
        == edited.json()
    )
    audits = list(
        world.db.scalars(
            select(AuditRecord).where(
                AuditRecord.subject_id == str(identifier),
                AuditRecord.actor_kind == "application",
                AuditRecord.actor_id == str(application.id),
            )
        )
    )
    assert {row.operation for row in audits} >= {"create", "update"}


def test_term_creation_uses_first_draft_revision_with_application_creator(
    world, transport, writer
):
    # The owner is not impersonated as the revision creator and no published content is synthesized.
    product, _asset, _doc, application, _credential, headers, _foreign, containers = (
        writer
    )
    response = transport.post(
        "/application/business-terms",
        headers=headers,
        json=term_body(world, containers[0]),
    )
    assert response.status_code == 201, response.text
    receipt = response.json()
    assert receipt["status"] == "draft" and receipt["version"] == 1
    assert (
        receipt["domain_id"] == product.domain_id
        and receipt["creator_application_id"] == application.id
    )
    assert response.headers["cache-control"] == "no-store"
    term = world.db.get_one(BusinessTerm, receipt["id"])
    revision = world.db.get_one(BusinessTermRevision, receipt["working_revision_id"])
    assert (
        term.working_revision_id == revision.id and term.published_revision_id is None
    )
    assert term.current and not term.archived and term.kind == "business_term"
    assert revision.state == "draft" and revision.created_by_id is None
    assert revision.creator_application_id == application.id
    assert (
        revision.published_by_id is None
        and revision.publisher_application_id is None
        and revision.published_at is None
    )
    properties = list(
        world.db.scalars(
            select(BusinessTermRevisionProperty).where(
                BusinessTermRevisionProperty.revision_id == revision.id
            )
        )
    )
    assert [(prop.name, prop.value) for prop in properties] == [
        ("Source", "Integration")
    ]
    assert (
        transport.get(
            f"/application/business-terms/{term.id}", headers=headers
        ).status_code
        == 404
    )
    assert all(
        item["id"] != term.id
        for item in transport.get(
            "/application/business-terms", headers=headers
        ).json()["items"]
    )


def test_writes_require_independent_live_grants_and_never_cookie_authority(
    world, transport, catalogue
):
    # A reader, publisher or human browser session cannot substitute for either application write grant.
    application, headers, glossary = catalogue[3], catalogue[5], catalogue[7][0]
    login(transport, world.requester)
    cases = [
        ("glossary_write", "/application/glossaries", glossary_body(world)),
        (
            "business_term_create_draft",
            "/application/business-terms",
            term_body(world, glossary),
        ),
    ]
    for grant, path, body in cases:
        assert transport.post(path, json=body).status_code == 401
        assert transport.post(path, headers=headers, json=body).status_code == 403
        application.permissions = sorted({*application.permissions, grant})
        world.db.commit()
        assert transport.post(path, headers=headers, json=body).status_code == 201
        application.permissions = [
            permission for permission in application.permissions if permission != grant
        ]
        world.db.commit()
        assert transport.post(path, headers=headers, json=body).status_code == 403
    assert (
        transport.put(
            f"/application/glossaries/{glossary.id}",
            headers=headers,
            json={"name": "Denied", "description": "Denied"},
        ).status_code
        == 403
    )


def test_private_foreign_collections_and_missing_glossaries_remain_hidden(
    world, transport, writer
):
    # Mutation scope uses the same public exact-domain Glossary boundary as application reads.
    headers, containers = writer[5], writer[7]
    for identifier in [containers[2].id, containers[3].id, containers[4].id, 2**31 - 1]:
        edited = transport.put(
            f"/application/glossaries/{identifier}",
            headers=headers,
            json={"name": "No change", "description": "No change"},
        )
        assert edited.status_code == 404
        body = term_body(world, containers[0]) | {"glossary_id": identifier}
        assert (
            transport.post(
                "/application/business-terms", headers=headers, json=body
            ).status_code
            == 404
        )


@pytest.mark.parametrize("kind", ["glossary", "term"])
def test_nonexistent_human_owner_is_rejected_without_partial_records(
    world, transport, writer, kind
):
    # Referenced humans are validated by the domain services before allocating catalogue identities.
    before = world.db.scalar(
        select(func.count()).select_from(
            Glossary if kind == "glossary" else BusinessTerm
        )
    )
    if kind == "glossary":
        body, path, owner_field = (
            glossary_body(world),
            "/application/glossaries",
            "glossary_owner_id",
        )
    else:
        body, path, owner_field = (
            term_body(world, writer[7][0]),
            "/application/business-terms",
            "business_term_owner_id",
        )
    body[owner_field] = 2**31 - 1
    result = transport.post(path, headers=writer[5], json=body)
    assert result.status_code == 422, result.text
    assert (
        world.db.scalar(
            select(func.count()).select_from(
                Glossary if kind == "glossary" else BusinessTerm
            )
        )
        == before
    )


@pytest.mark.parametrize(
    "kind,extra",
    [
        ("glossary", {"domain_id": 1}),
        ("glossary", {"status": "private"}),
        ("glossary", {"glossary_parent_id": 1}),
        ("glossary", {"is_collection": True}),
        ("glossary", {"name": ""}),
        ("term", {"status": "published"}),
        ("term", {"kind": "business_object"}),
        ("term", {"archived": True}),
        ("term", {"parent_id": 1}),
        ("term", {"definition": "é" * 32768}),
        ("term", {"properties": [{"name": " ", "value": "Invalid"}]}),
    ],
)
def test_narrow_creation_contracts_forbid_escalation_and_share_validation(
    world, transport, writer, kind, extra
):
    # API clients cannot turn a draft operation into publication, privacy edits or cross-domain movement.
    body = (
        glossary_body(world) if kind == "glossary" else term_body(world, writer[7][0])
    )
    path = (
        "/application/glossaries"
        if kind == "glossary"
        else "/application/business-terms"
    )
    result = transport.post(path, headers=writer[5], json=body | extra)
    assert result.status_code == 422, result.text


def test_edit_contract_preserves_privacy_ownership_hierarchy_and_required_fields(
    world, transport, writer
):
    # PUT replaces only the editable name/description projection, never other Glossary settings.
    glossary, headers = writer[7][0], writer[5]
    for body in [
        {},
        {"name": "Only name"},
        {"name": None, "description": "No"},
        {"name": "No", "description": "No", "glossary_owner_id": world.owner.id},
        {"name": "No", "description": "No", "status": "private"},
    ]:
        assert (
            transport.put(
                f"/application/glossaries/{glossary.id}", headers=headers, json=body
            ).status_code
            == 422
        )


def test_partial_revision_failure_rolls_back_term_and_audit(world, writer, monkeypatch):
    # An immutable revision failure must not leave an orphaned stable Term or audit receipt.
    actor = applications.authenticate_application(world.db, writer[5]["Authorization"])
    count = world.db.scalar(select(func.count()).select_from(BusinessTerm))

    def fail(*_args, **_kwargs):
        # Reject the revision after the identity has already been flushed.
        raise IntegrityError("revision failure", None, Exception("test"))

    monkeypatch.setattr(term_repository, "insert_revision", fail)
    with pytest.raises(HTTPException) as error:
        writes.create_draft_term(
            ApplicationDraftTermCreate.model_validate(term_body(world, writer[7][0])),
            world.db,
            actor,
        )
    assert error.value.status_code == 409
    assert world.db.scalar(select(func.count()).select_from(BusinessTerm)) == count


def test_indexing_failure_rolls_back_glossary_and_audit(world, writer, monkeypatch):
    # The shared Glossary commit path cannot publish metadata if indexing orchestration fails.
    actor = applications.authenticate_application(world.db, writer[5]["Authorization"])
    count = world.db.scalar(select(func.count()).select_from(Glossary))

    def fail(_glossary, _db):
        # Simulate failure after a newly allocated Glossary was flushed.
        raise RuntimeError("indexing unavailable")

    monkeypatch.setattr(glossaries, "commit_glossary", fail)
    with pytest.raises(RuntimeError, match="indexing unavailable"):
        writes.create_glossary(
            ApplicationGlossaryCreate.model_validate(glossary_body(world)),
            world.db,
            actor,
        )
    assert world.db.scalar(select(func.count()).select_from(Glossary)) == count


@pytest.mark.parametrize("scope", ["application", "domain"])
def test_application_grants_do_not_override_paused_glossary_contributions(
    world, transport, writer, scope
):
    # Reads remain available, but all three authoring operations honor administrator contribution pauses.
    domain_id, headers, glossary = writer[0].domain_id, writer[5], writer[7][0]
    if scope == "application":
        setting = world.db.get(ApplicationFeatureScope, 1)
        if setting is None:
            setting = ApplicationFeatureScope(id=1)
            world.db.add(setting)
            world.db.flush()
    else:
        setting = DomainFeatureScope(domain_id=domain_id)
        world.db.add(setting)
        world.db.flush()
    original = setting.glossary_business_terms_enabled
    setting.glossary_business_terms_enabled = False
    world.db.commit()
    try:
        responses = [
            transport.post(
                "/application/glossaries", headers=headers, json=glossary_body(world)
            ),
            transport.put(
                f"/application/glossaries/{glossary.id}",
                headers=headers,
                json={"name": "Paused", "description": "Paused"},
            ),
            transport.post(
                "/application/business-terms",
                headers=headers,
                json=term_body(world, glossary),
            ),
        ]
        for response in responses:
            assert response.status_code == 403, response.text
            assert response.json()["detail"]["code"] == "DOMAIN_CONTRIBUTION_DISABLED"
        assert (
            transport.get(
                f"/application/glossaries/{glossary.id}", headers=headers
            ).status_code
            == 200
        )
    finally:
        # A global pause must never leak into another test's isolated catalogue setup.
        world.db.rollback()
        setting.glossary_business_terms_enabled = original
        world.db.commit()
