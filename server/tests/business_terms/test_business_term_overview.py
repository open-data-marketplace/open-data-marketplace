"""Native Term overviews disclose only explicit, effective catalogue associations."""

import pytest
from sqlalchemy import event

from app.business_terms import detail_service, service
from app.business_terms.schemas import BusinessTermCreate, BusinessTermResponse
from app.data_products.model import DataProductBusinessTerm
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.relationships.models.relationship import BusinessTermRelationship
from app.use_cases.model import UseCase, UseCaseBusinessTerm
from app.users.model import User
from tests.business_terms.test_business_term_creation_mysql import (
    CreationWorld,
)
from tests.business_terms.test_business_term_creation_mysql import (
    world as creation_world,
)
from tests.data_products import test_product_publications_mysql as publications

world = creation_world
publication_world = publications.world


def create_term(world: CreationWorld, name: str, **fields):
    # Use the normal revision pipeline so the detail projection serves real published content.
    response = world.client.post(
        "/business-terms",
        json={**world.payload(), "name": name, "status": "published", **fields},
    )
    assert response.status_code == 201, response.text
    return response.json()


def link(world: CreationWorld, subject: int, target: int, type_id: int, **fields):
    # Fixture assertions retain stable identities and the same owning Collection as production.
    world.db.add(
        BusinessTermRelationship(
            subject_term_id=subject,
            object_term_id=target,
            owning_glossary_id=world.glossary.id,
            relationship_type_id=type_id,
            state="published",
            created_by_id=world.actor.id,
            updated_by_id=world.actor.id,
            **fields,
        )
    )


@pytest.mark.parametrize("prefix", ["", "/public"])
def test_native_overview_counts_distinct_published_neighbours_and_direct_use_cases(
    world: CreationWorld, prefix: str
):
    world.actor.firstname = "Anna"
    world.actor.lastname = "de Boer"
    parent = create_term(world, "Customer")
    root = create_term(world, "Active customer", parent_id=parent["id"])
    predicate = world.client.post(
        f"/glossaries/{world.glossary.id}/relationship-types",
        json={
            "key": "relates_to",
            "label": "Relates to",
            "description": "Explicit semantic association",
        },
    ).json()
    for index in range(6):
        related = create_term(world, f"Related {index}")
        link(world, root["id"], related["id"], predicate["id"])
    obj = create_term(world, "Customer object", kind="business_object")
    attr = create_term(world, "Customer status", kind="business_attribute")
    inactive = create_term(world, "Archived object", kind="business_object")
    archived = world.client.post(
        f"/business-terms/{inactive['id']}/archive",
        headers={"If-Match": f'"{inactive["row_version"]}"'},
        json={},
    )
    assert archived.status_code == 200, archived.text
    unpublished = create_term(world, "Unpublished relation", kind="business_attribute")
    retired = create_term(world, "Retired relation", kind="business_attribute")
    link(world, root["id"], obj["id"], predicate["id"], pending_retirement=True)
    link(world, obj["id"], root["id"], predicate["id"])
    link(world, root["id"], attr["id"], predicate["id"])
    link(world, root["id"], inactive["id"], predicate["id"])
    # Publication, not the manager's draft visibility, decides overview usage.
    world.db.add_all(
        [
            BusinessTermRelationship(
                subject_term_id=root["id"],
                object_term_id=item["id"],
                owning_glossary_id=world.glossary.id,
                relationship_type_id=predicate["id"],
                state=state,
                created_by_id=world.actor.id,
                updated_by_id=world.actor.id,
            )
            for item, state in ((unpublished, "draft"), (retired, "retired"))
        ]
    )
    for state in ("active", "retired"):
        use_case = UseCase(
            name=f"Use {state}",
            description="",
            business_objective="",
            type="defensive",
            status=state,
            domain_id=world.glossary.domain_id,
            use_case_owner_id=world.actor.id,
        )
        world.db.add(use_case)
        world.db.flush()
        world.db.add(
            UseCaseBusinessTerm(use_case_id=use_case.id, business_term_id=root["id"])
        )
    world.db.commit()
    response = world.client.get(f"{prefix}/business-terms/{root['id']}")
    assert response.status_code == 200, response.text
    detail = response.json()
    overview = detail["overview"]
    assert detail["definition"] == root["definition"]
    assert detail["parent"]["id"] == parent["id"]
    assert overview["collection"] == {
        "id": world.glossary.id,
        "name": world.glossary.name,
    }
    assert overview["data_domain"]["id"] == world.glossary.domain_id
    assert overview["owner"] == {"id": world.actor.id, "display_name": "Anna de Boer"}
    assert overview["related_term_count"] == 6
    assert [item["name"] for item in overview["related_terms"]] == [
        f"Related {index}" for index in range(4)
    ]
    assert overview["usage"] == {
        "business_object_count": 1,
        "business_attribute_count": 1,
        "data_product_count": 0,
        "use_case_count": 2,
    }
    assert "password" not in response.text
    # Rendering more neighbours never starts a per-related-record metadata load.
    world.db.expunge_all()
    term = service.read_business_term(root["id"], world.db, world.actor)
    projection = BusinessTermResponse.model_validate(term)
    queries = []

    def observe(_connection, _cursor, statement, _parameters, _context, _many):
        if statement.lstrip().upper().startswith(("SELECT", "WITH")):
            queries.append(statement)

    event.listen(world.db.bind, "before_cursor_execute", observe)
    try:
        detail_service.enrich_native(
            world.db, term, projection, world.actor
        ).model_dump()
    finally:
        event.remove(world.db.bind, "before_cursor_execute", observe)
    assert len(queries) == 3, "\n".join(queries)


@pytest.mark.parametrize("prefix", ["", "/public"])
def test_native_overview_hides_private_neighbours_and_has_clean_zero_counts(
    world: CreationWorld, prefix: str
):
    root = create_term(world, "Customer")
    owner = User(
        username=f"private-{world.name}",
        password="unused",
        email=f"private-{world.name}@example.test",
    )
    world.db.add(owner)
    world.db.flush()
    domain = Domain(name="Private", description="", functional_owner_id=owner.id)
    world.db.add(domain)
    world.db.flush()
    private = Glossary(
        name="Hidden concepts",
        description="",
        domain_id=domain.id,
        glossary_owner_id=owner.id,
        status="private",
    )
    world.db.add(private)
    world.db.commit()
    secret = create_term(world, "Secret related term", glossary_id=private.id)
    predicate = world.client.post(
        f"/glossaries/{world.glossary.id}/relationship-types",
        json={
            "key": "relates_to",
            "label": "Relates to",
            "description": "Explicit semantic association",
        },
    ).json()
    link(world, root["id"], secret["id"], predicate["id"])
    world.actor.role = "guest"
    world.db.commit()
    response = world.client.get(f"{prefix}/business-terms/{root['id']}")
    assert response.status_code == 200, response.text
    overview = response.json()["overview"]
    assert overview["related_terms"] == []
    assert overview["related_term_count"] == 0
    assert set(overview["usage"].values()) == {0}
    assert "Secret related" not in response.text
    hidden = world.client.get(f"{prefix}/business-terms/{secret['id']}")
    assert hidden.status_code == 404


def test_native_overview_counts_only_published_product_memberships(publication_world):
    # Reuse the repository's complete Product publication fixture, not a fabricated release.
    product, _table, _column, declaration = publications.catalog(publication_world)
    publications.publish(publication_world, product, declaration)
    collection = Glossary(
        name="Product meaning",
        description="",
        domain_id=product.domain_id,
        glossary_owner_id=publication_world.requester.id,
    )
    publication_world.db.add(collection)
    publication_world.db.commit()
    root = service.create_term(
        publication_world.db,
        BusinessTermCreate(
            glossary_id=collection.id,
            name="Customer",
            definition="Customer meaning",
            business_term_owner_id=publication_world.requester.id,
            status="published",
        ),
        publication_world.requester,
    )
    membership = DataProductBusinessTerm(
        data_product_id=product.id,
        business_term_id=root.id,
        state="draft",
        created_by_user_id=publication_world.requester.id,
        updated_by_user_id=publication_world.requester.id,
    )
    publication_world.db.add(membership)
    publication_world.db.commit()
    projection = BusinessTermResponse.model_validate(root)
    before = detail_service.enrich_native(
        publication_world.db, root, projection, publication_world.requester
    )
    assert before.overview is not None
    assert before.overview.usage.data_product_count == 0
    membership.state = "published"
    membership.introduced_revision_id = root.published_revision_id
    publication_world.db.commit()
    after = detail_service.enrich_native(
        publication_world.db, root, projection, publication_world.requester
    )
    assert after.overview is not None
    assert after.overview.usage.data_product_count == 1
