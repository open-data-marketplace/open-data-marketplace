"""Verify Glossary and Term authoring, public discovery and responsibility records."""

from sqlalchemy import select

from app.business_terms import service as terms
from app.business_terms.models.revision import BusinessTermRevision
from app.business_terms.schemas import BusinessTermCreate
from app.glossaries.model import Glossary
from app.relationships.models.relationship import BusinessTermRelationship
from app.relationships.models.relationship_type import RelationshipType

OPERATIONS = {
    "GET /application/domain/responsibilities",
    "GET /application/glossaries",
    "GET /application/glossaries/{glossary_id}",
    "GET /application/glossaries/{glossary_id}/relationship-types",
    "POST /application/glossaries",
    "PUT /application/glossaries/{glossary_id}",
    "POST /application/business-terms",
    "GET /application/business-terms",
    "GET /application/business-terms/{term_id}",
    "GET /application/business-terms/{term_id}/relationships",
    "GET /application/business-terms/{term_id}/working",
    "PUT /application/business-terms/{term_id}/working",
    "POST /application/business-terms/{term_id}/working/publish",
}


def test_catalogue_authoring_and_publication(http_api, api_database, api_owner):
    # Create authoring records through application routes and inspect the committed catalogue independently.
    owner, _, domain, foreign = api_owner
    with api_database.begin() as db:
        db.add_all(
            [
                Glossary(
                    name="Foreign résumé",
                    description="Foreign narrative",
                    domain_id=foreign.id,
                    glossary_owner_id=owner.id,
                    status="public",
                ),
                Glossary(
                    name="Private résumé",
                    description="Private narrative",
                    domain_id=domain.id,
                    glossary_owner_id=owner.id,
                    status="private",
                ),
            ]
        )
    roster = http_api.call("GET /application/domain/responsibilities").json()
    assert roster["domain_id"] == domain.id
    assert {row["user_id"]: set(row["roles"]) for row in roster["items"]} == {
        owner.id: {"data_domain_owner"}
    }

    glossary = http_api.call(
        "POST /application/glossaries",
        expected=201,
        json={
            "name": "Résumé",
            "description": "Original",
            "glossary_owner_id": owner.id,
        },
    ).json()
    glossary_path = f"/application/glossaries/{glossary['id']}"
    renamed = http_api.call(
        "PUT /application/glossaries/{glossary_id}",
        path=glossary_path,
        json={"name": "Résumé", "description": "Retained context"},
    ).json()
    assert renamed["description"] == "Retained context"
    page = http_api.call(
        "GET /application/glossaries", params={"search": "resume", "limit": 1}
    ).json()
    assert page["total"] == 1
    assert page["items"] == [renamed]
    assert (
        http_api.call(
            "GET /application/glossaries/{glossary_id}", path=glossary_path
        ).json()
        == renamed
    )

    draft = http_api.call(
        "POST /application/business-terms",
        expected=201,
        json={
            "name": "Échéance",
            "definition": "Initial definition",
            "glossary_id": glossary["id"],
            "business_term_owner_id": owner.id,
        },
    ).json()
    assert draft["status"] == "draft"
    assert draft["creator_application_id"] == http_api.credentials["all"].application_id
    term_path = f"/application/business-terms/{draft['id']}"
    working = term_path + "/working"
    current = http_api.call(
        "GET /application/business-terms/{term_id}/working", path=working
    )
    assert current.json()["revision_id"] == draft["working_revision_id"]
    content = {"name": "Échéance", "definition": "Published definition"}
    edit = http_api.call(
        "PUT /application/business-terms/{term_id}/working",
        path=working,
        headers={"If-Match": current.headers["etag"]},
        json=content,
    )
    stale = http_api.request(
        "PUT",
        working,
        token=http_api.credentials["all"].token,
        headers={"If-Match": current.headers["etag"]},
        json=content,
    )
    assert stale.status_code == 412
    published = http_api.call(
        "POST /application/business-terms/{term_id}/working/publish",
        path=working + "/publish",
        headers={"If-Match": edit.headers["etag"]},
        json={"revision_id": edit.json()["revision_id"]},
    ).json()
    assert (
        published["status"] == "published"
        and published["definition"] == content["definition"]
    )
    served = http_api.call(
        "GET /application/business-terms/{term_id}", path=term_path
    ).json()
    assert (
        served["name"] == content["name"]
        and served["definition"] == content["definition"]
    )
    page = http_api.call(
        "GET /application/business-terms", params={"search": "echeance"}
    ).json()
    assert page["items"] == [served]
    with api_database() as db:
        # A human prepares a published assertion because the application API only reads Term relationships.
        other = terms.create_term(
            db,
            BusinessTermCreate(
                glossary_id=glossary["id"],
                name="Billing period",
                definition="Ledger interval",
                business_term_owner_id=owner.id,
                status="published",
            ),
            owner,
        )
        kind = RelationshipType(
            glossary_id=glossary["id"],
            key="related",
            label="Related",
            description="Published concept relationship",
            created_by_id=owner.id,
            updated_by_id=owner.id,
        )
        db.add(kind)
        db.flush()
        assertion = BusinessTermRelationship(
            subject_term_id=draft["id"],
            object_term_id=other.id,
            relationship_type_id=kind.id,
            owning_glossary_id=glossary["id"],
            state="published",
            created_by_id=owner.id,
            updated_by_id=owner.id,
        )
        db.add(assertion)
        db.commit()
    types = http_api.call(
        "GET /application/glossaries/{glossary_id}/relationship-types",
        path=glossary_path + "/relationship-types",
    ).json()
    assert [(item["id"], item["key"], item["label"]) for item in types["items"]] == [
        (kind.id, "related", "Related")
    ]
    relations = http_api.call(
        "GET /application/business-terms/{term_id}/relationships",
        path=term_path + "/relationships",
    ).json()
    assert [(item["id"], item["object_name"]) for item in relations["items"]] == [
        (assertion.id, "Billing period")
    ]
    assert (
        http_api.request(
            "GET", term_path, token=http_api.credentials["foreign"].token
        ).status_code
        == 404
    )
    with api_database() as db:
        revision = db.get_one(BusinessTermRevision, published["published_revision_id"])
        assert (
            revision.definition == content["definition"]
            and revision.published_at is not None
        )
        assert (
            revision.publisher_application_id
            == http_api.credentials["all"].application_id
        )
        assert revision.published_by_id is None
        assert (
            db.scalar(select(Glossary.description).where(Glossary.id == glossary["id"]))
            == renamed["description"]
        )
    http_api.complete(OPERATIONS)
