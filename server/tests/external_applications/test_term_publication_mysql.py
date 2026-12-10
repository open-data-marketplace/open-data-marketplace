"""Application authoring and publication preserve exact-domain content and immutable history."""

import pytest

from app.audit.service import set_audit_actor
from app.business_terms import service as terms
from app.business_terms.models.revision import BusinessTermRevision
from app.business_terms.models.term import BusinessTerm
from app.business_terms.schemas import BusinessTermCreate
from app.data_products.model import DataProductBusinessTerm
from app.domains.feature_scope import DomainFeatureScope
from app.relationships.models.relationship import BusinessTermRelationship
from app.relationships.models.relationship_type import RelationshipType
from tests.external_applications.test_catalog_reads_mysql import catalogue as catalogue
from tests.external_applications.test_catalog_reads_mysql import (
    pytestmark as pytestmark,
)
from tests.external_applications.test_catalog_writes_mysql import (
    term_body,
)
from tests.external_applications.test_catalog_writes_mysql import (
    transport as transport,
)
from tests.external_applications.test_catalog_writes_mysql import (
    world as world,
)
from tests.external_applications.test_catalog_writes_mysql import (
    writer as writer,
)


@pytest.fixture
def author(world, writer):
    # Each new operation starts disabled and must be explicitly granted with its read prerequisites.
    application = writer[3]
    application.permissions = sorted(
        {
            *application.permissions,
            "business_term_read_draft",
            "business_term_write",
            "glossary_publish",
        }
    )
    world.db.commit()
    return writer


def workspace(world, transport, author):
    # Keep the existing draft-creation receipt compatible; authoring reads provide concurrency state.
    headers = author[5]
    created = transport.post(
        "/application/business-terms",
        headers=headers,
        json=term_body(world, author[7][0]),
    )
    assert created.status_code == 201, created.text
    path = f"/application/business-terms/{created.json()['id']}/working"
    read = transport.get(path, headers=headers)
    assert read.status_code == 200, read.text
    return path, read


def test_content_edit_publish_and_revise_preserve_immutable_served_history(
    world, transport, author
):
    # Draft creation and edits never publish; the explicit publish operation switches the served revision.
    path, initial = workspace(world, transport, author)
    headers = author[5]
    body = {
        "name": "Account",
        "definition": "Integration definition",
        "properties": [{"name": "Source", "value": "Reviewed pipeline"}],
    }
    edit = transport.put(
        path, headers={**headers, "If-Match": initial.headers["etag"]}, json=body
    )
    assert edit.status_code == 200, edit.text
    assert edit.headers["cache-control"] == "no-store"
    assert edit.json()["working_revision_id"] != initial.json()["revision_id"]
    assert edit.json()["published_revision_id"] is None
    published = transport.post(
        path + "/publish",
        headers={**headers, "If-Match": edit.headers["etag"]},
        json={"revision_id": edit.json()["revision_id"]},
    )
    assert published.status_code == 200, published.text
    assert (
        published.json()["status"] == "published"
        and published.json()["working_revision_id"] is None
    )
    revision = world.db.get_one(BusinessTermRevision, published.json()["revision_id"])
    world.db.refresh(revision)
    assert revision.publisher_application_id == author[3].id
    assert revision.published_by_id is None and revision.published_at is not None
    assert (
        revision.creator_application_id == author[3].id
        and revision.created_by_id is None
    )
    revised = transport.put(
        path,
        headers={**headers, "If-Match": published.headers["etag"]},
        json={**body, "definition": "Next draft"},
    )
    assert revised.status_code == 200, revised.text
    served = transport.get(path.removesuffix("/working"), headers=headers)
    assert served.json()["definition"] == "Integration definition"
    assert revised.json()["definition"] == "Next draft"
    assert (
        world.db.get_one(BusinessTermRevision, initial.json()["revision_id"]).definition
        != "Next draft"
    )


@pytest.mark.parametrize(
    "permission,method,suffix",
    [
        ("business_term_read_draft", "get", ""),
        ("business_term_write", "put", ""),
        ("glossary_publish", "post", "/publish"),
    ],
)
def test_current_grants_are_rechecked_before_term_workflows(
    world, transport, author, permission, method, suffix
):
    # Revocation applies immediately to existing tokens, independently of other authoring grants.
    path, initial = workspace(world, transport, author)
    application = author[3]
    application.permissions = [
        code for code in application.permissions if code != permission
    ]
    world.db.commit()
    body = (
        {"revision_id": initial.json()["revision_id"]}
        if suffix
        else {"name": "Account", "definition": "Changed"}
    )
    response = transport.request(
        method,
        path + suffix,
        headers={**author[5], "If-Match": initial.headers["etag"]},
        **({} if method == "get" else {"json": body}),
    )
    assert response.status_code == 403, response.text


@pytest.mark.parametrize("etag,status", [(None, 428), ("bad", 400), ('"999999"', 412)])
def test_content_writes_require_current_etag(world, transport, author, etag, status):
    # A missing or stale integration snapshot cannot supersede a human or application revision.
    path, initial = workspace(world, transport, author)
    headers = {**author[5], **({"If-Match": etag} if etag else {})}
    response = transport.put(
        path, headers=headers, json={"name": "Account", "definition": "Changed"}
    )
    assert response.status_code == status, response.text
    assert transport.get(path, headers=author[5]).json() == initial.json()


def test_publication_requires_exact_current_revision_and_no_edit_grant(
    world, transport, author
):
    # A publish-only integration can publish content, but cannot select a historical or foreign revision.
    path, initial = workspace(world, transport, author)
    application = author[3]
    application.permissions = [
        code for code in application.permissions if code != "business_term_write"
    ]
    world.db.commit()
    headers = {**author[5], "If-Match": initial.headers["etag"]}
    denied = transport.post(
        path + "/publish", headers=headers, json={"revision_id": 999999}
    )
    assert denied.status_code == 409
    published = transport.post(
        path + "/publish",
        headers=headers,
        json={"revision_id": initial.json()["revision_id"]},
    )
    assert published.status_code == 200, published.text
    repeated = transport.post(
        path + "/publish",
        headers={**author[5], "If-Match": published.headers["etag"]},
        json={"revision_id": initial.json()["revision_id"]},
    )
    assert repeated.status_code == 409


@pytest.mark.parametrize("scope", ["foreign", "private", "collection"])
def test_authoring_and_publication_keep_exact_public_glossary_scope(
    world, transport, author, scope
):
    # Hidden or unsupported containers remain inaccessible even with every Term grant.
    path, initial = workspace(world, transport, author)
    glossary = author[7][0]
    if scope == "foreign":
        glossary.domain_id = author[6].id
    elif scope == "private":
        glossary.status = "private"
    else:
        glossary.is_collection = True
    world.db.commit()
    assert transport.get(path, headers=author[5]).status_code == 404
    response = transport.post(
        path + "/publish",
        headers={**author[5], "If-Match": initial.headers["etag"]},
        json={"revision_id": initial.json()["revision_id"]},
    )
    assert response.status_code == 404


def test_failed_indexing_rolls_back_publication_and_application_attribution(
    world, transport, author, monkeypatch
):
    # Publication, revision actor, public projection and indexing either commit together or remain unchanged.
    path, initial = workspace(world, transport, author)

    def fail(*_args, **_kwargs):
        # Model a collaborator failing after the publication fields have been staged.
        raise RuntimeError("Index unavailable")

    monkeypatch.setattr(terms.catalogue, "entities_changed", fail)
    with pytest.raises(RuntimeError, match="Index unavailable"):
        transport.post(
            path + "/publish",
            headers={**author[5], "If-Match": initial.headers["etag"]},
            json={"revision_id": initial.json()["revision_id"]},
        )
    world.db.expire_all()
    revision = world.db.get_one(BusinessTermRevision, initial.json()["revision_id"])
    term = world.db.get_one(BusinessTerm, initial.json()["id"])
    assert revision.state == "draft" and revision.publisher_application_id is None
    assert (
        term.published_revision_id is None and term.working_revision_id == revision.id
    )


def test_application_can_publish_human_authored_term(world, transport, author):
    # Application publication is independent of who authored the selected current draft.
    term = terms.create_term(
        world.db, BusinessTermCreate(**term_body(world, author[7][0])), world.requester
    )
    path = f"/application/business-terms/{term.id}/working"
    initial = transport.get(path, headers=author[5])
    assert initial.status_code == 200, initial.text
    result = transport.post(
        path + "/publish",
        headers={**author[5], "If-Match": initial.headers["etag"]},
        json={"revision_id": initial.json()["revision_id"]},
    )
    assert result.status_code == 200, result.text
    world.db.expire_all()
    revision = world.db.get_one(BusinessTermRevision, result.json()["revision_id"])
    assert revision.created_by_id == world.requester.id
    assert (
        revision.creator_application_id is None
        and revision.publisher_application_id == author[3].id
    )


@pytest.mark.parametrize("proposal", ["relationship", "product"])
def test_content_publication_does_not_activate_pending_link_proposals(
    world, transport, author, proposal
):
    # Publishing a definition cannot silently publish separate relationship or Product membership work.
    path, initial = workspace(world, transport, author)
    term_id = initial.json()["id"]
    set_audit_actor(world.db, world.requester)
    if proposal == "product":
        link = DataProductBusinessTerm(
            data_product_id=author[0].id,
            business_term_id=term_id,
            created_by_user_id=world.requester.id,
            updated_by_user_id=world.requester.id,
        )
    else:
        kind = RelationshipType(
            glossary_id=author[7][0].id,
            key="related",
            label="Related",
            created_by_id=world.requester.id,
            updated_by_id=world.requester.id,
        )
        world.db.add(kind)
        world.db.flush()
        link = BusinessTermRelationship(
            owning_glossary_id=author[7][0].id,
            subject_term_id=term_id,
            object_term_id=term_id,
            relationship_type_id=kind.id,
            created_by_id=world.requester.id,
            updated_by_id=world.requester.id,
        )
    world.db.add(link)
    world.db.commit()
    response = transport.post(
        path + "/publish",
        headers={**author[5], "If-Match": initial.headers["etag"]},
        json={"revision_id": initial.json()["revision_id"]},
    )
    assert response.status_code == 409, response.text
    world.db.expire_all()
    assert world.db.get_one(BusinessTerm, term_id).published_revision_id is None
    assert link.state == "draft"


def test_contribution_pause_blocks_both_content_mutations(world, transport, author):
    # Publication authority cannot bypass a domain's paused Term contributions; reading remains available.
    path, initial = workspace(world, transport, author)
    pause = DomainFeatureScope(
        domain_id=author[0].domain_id, glossary_business_terms_enabled=False
    )
    world.db.add(pause)
    world.db.commit()
    headers = {**author[5], "If-Match": initial.headers["etag"]}
    assert (
        transport.put(
            path, headers=headers, json={"name": "Changed", "definition": "Changed"}
        ).status_code
        == 403
    )
    assert (
        transport.post(
            path + "/publish",
            headers=headers,
            json={"revision_id": initial.json()["revision_id"]},
        ).status_code
        == 403
    )
    assert transport.get(path, headers=author[5]).status_code == 200


@pytest.mark.parametrize(
    "field,value",
    [
        ("business_term_owner_id", 1),
        ("parent_id", None),
        ("kind", "business_object"),
        ("status", "published"),
    ],
)
def test_content_edits_reject_identity_and_publication_fields(
    world, transport, author, field, value
):
    # Content grants do not imply ownership, hierarchy, concept-kind or publication changes.
    path, initial = workspace(world, transport, author)
    response = transport.put(
        path,
        headers={**author[5], "If-Match": initial.headers["etag"]},
        json={"name": "Changed", "definition": "Changed", field: value},
    )
    assert response.status_code == 422, response.text
