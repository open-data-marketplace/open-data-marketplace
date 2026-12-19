"""Revision comparison against a real, isolated PostgreSQL 8 database.

Reuses the revision suite's fixtures, which empty the tables; skipped unless
DB_NAME ends with "_test".
"""

from datetime import datetime

from sqlalchemy import select, update

from app.data_products.model import DataProduct, DataProductBusinessTerm
from app.domains.model import Domain
from app.glossaries.model import Glossary
from tests.business_terms.test_business_term_revisions_mysql import (
    World,
    client,
    create_term,
    save_draft,
)
from tests.business_terms.test_business_term_revisions_mysql import db as db  # noqa: F401
from tests.business_terms.test_business_term_revisions_mysql import (
    pytestmark as pytestmark,
)
from tests.business_terms.test_business_term_revisions_mysql import world as world  # noqa: F401

V1_DEFINITION = (
    "A software solution used to support business or operational capabilities."
)
V2_DEFINITION = (
    "A software solution used to support business processes and operational "
    "capabilities, including the services and data they depend on."
)


def make_products(db, world: World, *names: str) -> list[int]:
    # Data Products are plain catalogue rows; links to them ride term revisions.
    domain_id = db.scalar(select(Domain.id))
    products = [
        DataProduct(
            name=name,
            definition="A test product.",
            type="subject-oriented",
            update_frequency="daily",
            data_product_owner_id=world.owner.id,
            domain_id=domain_id,
            certification_status=False,
        )
        for name in names
    ]
    db.add_all(products)
    db.commit()
    return [product.id for product in products]


def link(product_id: int, term_id: int) -> None:
    response = client.post(
        f"/data-products/{product_id}/business-terms",
        json={"business_term_id": term_id},
    )
    assert response.status_code in (200, 201), response.text


def unlink(product_id: int, term_id: int) -> None:
    current = client.get(f"/data-products/{product_id}/business-terms").json()
    row = next(item for item in current if item["business_term_id"] == term_id)
    response = client.delete(
        f"/data-products/{product_id}/business-terms/{term_id}",
        headers={"If-Match": f'"{row["row_version"]}"'},
    )
    assert response.status_code == 204, response.text


def publish(term_id: int) -> None:
    current = client.get(f"/business-terms/{term_id}")
    response = client.post(
        f"/business-terms/{term_id}/working/publish",
        json={"revision_id": current.json()["working_revision_id"]},
        headers={"If-Match": current.headers["ETag"]},
    )
    assert response.status_code == 200, response.text


def revisions(term_id: int) -> dict[int, int]:
    # Map visible version numbers to revision ids.
    listed = client.get(f"/business-terms/{term_id}/revisions").json()
    return {item["revision_number"]: item["id"] for item in listed}


def compare(term_id: int, revision_id: int):
    return client.get(f"/business-terms/{term_id}/revisions/{revision_id}/comparison")


def relate(glossary_id: int, term_id: int, target_id: int) -> dict:
    # Create a governed predicate and propose one outgoing relationship in the normal API.
    predicate = client.post(
        f"/glossaries/{glossary_id}/relationship-types",
        json={
            "key": "related_to",
            "label": "Related to",
            "description": "Related concept",
        },
    )
    assert predicate.status_code == 201, predicate.text
    response = client.post(
        f"/business-terms/{term_id}/relationships",
        json={
            "relationship_type_id": predicate.json()["id"],
            "object_term_id": target_id,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_comparison_keeps_relationship_and_definition_in_their_own_revisions(
    world,
) -> None:
    # A relationship-only publication precedes a definition edit on the same Term.
    term_id = create_term(
        world,
        world.glossary_a,
        "Service request",
        definition=V1_DEFINITION,
        status="published",
    ).json()["id"]
    target_id = create_term(
        world, world.glossary_a, "Customer", status="published"
    ).json()["id"]
    relationship = relate(world.glossary_a, term_id, target_id)
    added = {
        "id": relationship["id"],
        "relationship_type_id": relationship["relationship_type_id"],
        "type_label": "Related to",
        "object_term_id": target_id,
        "object_name": "Customer",
        "is_critical": False,
    }
    publish(term_id)
    current = client.get(f"/business-terms/{term_id}")
    assert (
        save_draft(
            term_id,
            current.headers["ETag"],
            name="Service request",
            definition=V2_DEFINITION,
        ).status_code
        == 200
    )
    publish(term_id)
    ids = revisions(term_id)

    # Published history remains correct even after the definition changes again.
    world.act_as(world.other)
    first = compare(term_id, ids[1]).json()
    assert first["definition"] is None
    assert first["term_relationships"] == {
        "available": True,
        "unavailable_reason": None,
        "added": [added],
        "removed": [],
    }
    assert first["changed_field_count"] == 1
    second = compare(term_id, ids[2]).json()
    assert second["definition"] == {"before": V1_DEFINITION, "after": V2_DEFINITION}
    assert (
        second["term_relationships"]["added"]
        == second["term_relationships"]["removed"]
        == []
    )
    assert second["changed_field_count"] == 1

    # Record the same assertion's retirement without losing the revision that introduced it.
    world.act_as(world.owner)
    path = f"/business-terms/{term_id}/relationships/{relationship['id']}"
    current = client.get(path)
    response = client.post(
        f"{path}/retire", headers={"If-Match": current.headers["ETag"]}
    )
    assert response.status_code == 200, response.text
    assert compare(term_id, ids[3]).json()["term_relationships"]["removed"] == [added]
    publish(term_id)
    retired = compare(term_id, ids[3]).json()
    assert retired["term_relationships"]["removed"] == [added]
    assert retired["changed_field_count"] == 1
    assert compare(term_id, ids[1]).json()["term_relationships"]["added"] == [added]


def test_comparison_preserves_private_relationship_target_visibility(world, db) -> None:
    # Publishing on a public subject must not disclose a target in a private Glossary.
    source = db.get_one(Glossary, world.glossary_a)
    source.allow_outgoing_cross_glossary_relationships = True
    target = db.get_one(Glossary, world.glossary_b)
    target.allow_incoming_cross_glossary_relationships = True
    target.status = "private"
    db.commit()
    term_id = create_term(
        world, source.id, "Public subject", status="published"
    ).json()["id"]
    target_id = create_term(
        world, target.id, "Confidential target", status="published"
    ).json()["id"]
    relate(source.id, term_id, target_id)
    publish(term_id)
    revision_id = revisions(term_id)[1]
    assert (
        compare(term_id, revision_id).json()["term_relationships"]["added"][0][
            "object_term_id"
        ]
        == target_id
    )

    world.act_as(world.other)
    comparison = compare(term_id, revision_id)
    assert comparison.status_code == 200, comparison.text
    assert comparison.json()["term_relationships"]["added"] == []
    assert comparison.json()["changed_field_count"] == 0
    assert "Confidential target" not in comparison.text


def application_term(db, world: World) -> tuple[int, int]:
    """Version 1 published, Version 2 a draft with new wording and a product link."""
    world.owner.firstname = "Clara"
    world.owner.lastname = "Fischer"
    db.merge(world.owner)
    db.commit()
    created = create_term(
        world,
        world.glossary_a,
        name="Application",
        definition=V1_DEFINITION,
        status="published",
    )
    term_id = created.json()["id"]
    draft = save_draft(
        term_id,
        created.headers["ETag"],
        name="Application",
        definition=V2_DEFINITION,
        change_reason="Data Product relationship change",
    )
    assert draft.status_code == 200, draft.text
    (portfolio,) = make_products(db, world, "Application Portfolio")
    link(portfolio, term_id)
    return term_id, portfolio


def test_published_to_draft_comparison_reports_text_and_product_changes(
    world, db
) -> None:
    term_id, portfolio = application_term(db, world)
    ids = revisions(term_id)

    response = compare(term_id, ids[1])
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["older"]["revision_number"] == 1
    assert body["older"]["state"] == "published"
    assert body["newer"]["revision_number"] == 2
    assert body["newer"]["state"] == "draft"
    assert body["newer"]["created_by"]["display_name"] == "Clara Fischer"
    assert body["name"] is None
    assert body["definition"] == {"before": V1_DEFINITION, "after": V2_DEFINITION}
    assert body["data_product_relationships"] == {
        "available": True,
        "unavailable_reason": None,
        "added": [{"id": portfolio, "name": "Application Portfolio"}],
        "removed": [],
    }
    assert body["changed_field_count"] == 2
    # Comparing never changes what readers are served.
    assert client.get(f"/business-terms/{term_id}").json()["definition"] == (
        V1_DEFINITION
    )


def test_comparison_uses_the_immediately_next_revision(world, db) -> None:
    term_id, _ = application_term(db, world)
    publish(term_id)
    current = client.get(f"/business-terms/{term_id}")
    third = save_draft(
        term_id, current.headers["ETag"], name="Application", definition="third"
    )
    assert third.status_code == 200
    ids = revisions(term_id)
    assert sorted(ids) == [1, 2, 3]

    first = compare(term_id, ids[1]).json()
    assert first["newer"]["revision_number"] == 2
    assert first["definition"]["after"] == V2_DEFINITION
    second = compare(term_id, ids[2]).json()
    assert second["newer"]["revision_number"] == 3
    assert second["definition"] == {"before": V2_DEFINITION, "after": "third"}
    # Version 2 is still the published link set, so Version 3 adds no products.
    assert second["data_product_relationships"]["added"] == []
    assert second["changed_field_count"] == 1

    latest = compare(term_id, ids[3])
    assert latest.status_code == 200
    assert latest.json()["newer"] is None
    assert latest.json()["changed_field_count"] == 0


def test_readers_skip_unpublished_revisions_and_never_see_draft_content(
    world, db
) -> None:
    term_id, _ = application_term(db, world)
    ids = revisions(term_id)

    world.act_as(world.other)
    assert sorted(revisions(term_id)) == [1]
    only_published = compare(term_id, ids[1])
    assert only_published.status_code == 200
    body = only_published.json()
    assert body["newer"] is None
    assert V2_DEFINITION not in only_published.text
    assert "Application Portfolio" not in only_published.text
    # A draft revision is indistinguishable from a missing one.
    assert compare(term_id, ids[2]).status_code == 404
    assert compare(term_id, 999_999).status_code == 404


def test_non_consecutive_visible_versions_and_uncaptured_draft_links(world, db) -> None:
    created = create_term(world, world.glossary_a, status="published")
    term_id = created.json()["id"]
    second = save_draft(term_id, created.headers["ETag"], definition="draft two")
    third = save_draft(term_id, second.headers["ETag"], definition="draft three")
    assert third.status_code == 200
    publish(term_id)
    ids = revisions(term_id)
    assert sorted(ids) == [1, 2, 3]

    # Managers compare against the replaced draft, whose links were never recorded.
    manager_view = compare(term_id, ids[1]).json()
    assert manager_view["newer"]["revision_number"] == 2
    assert manager_view["newer"]["state"] == "superseded"
    relationships = manager_view["data_product_relationships"]
    assert relationships["available"] is False
    assert relationships["unavailable_reason"]
    assert manager_view["changed_field_count"] == 1

    # Readers move from Version 1 directly to the next published Version 3.
    world.act_as(world.other)
    reader_view = compare(term_id, ids[1]).json()
    assert reader_view["newer"]["revision_number"] == 3
    assert reader_view["definition"] == {"before": "first", "after": "draft three"}
    assert reader_view["data_product_relationships"]["available"] is True


def test_removed_links_are_reconstructed_for_published_history(world, db) -> None:
    created = create_term(world, world.glossary_a, status="published")
    term_id = created.json()["id"]
    kept, dropped = make_products(db, world, "Kept product", "Dropped product")
    link(kept, term_id)
    link(dropped, term_id)
    publish(term_id)
    unlink(dropped, term_id)
    pending = compare(term_id, revisions(term_id)[2]).json()
    assert pending["data_product_relationships"]["removed"] == [
        {"id": dropped, "name": "Dropped product"}
    ]
    assert pending["changed_field_count"] == 1
    publish(term_id)

    ids = revisions(term_id)
    world.act_as(world.other)
    history = compare(term_id, ids[1]).json()
    assert [p["name"] for p in history["data_product_relationships"]["added"]] == [
        "Dropped product",
        "Kept product",
    ]
    removal = compare(term_id, ids[2]).json()
    assert removal["data_product_relationships"]["added"] == []
    assert removal["data_product_relationships"]["removed"] == [
        {"id": dropped, "name": "Dropped product"}
    ]


def test_identical_revisions_report_no_changes(world, db) -> None:
    created = create_term(world, world.glossary_a, status="published")
    term_id = created.json()["id"]
    (product,) = make_products(db, world, "Proposal")
    # Linking opens an identical working draft; withdrawing the proposal leaves it unchanged.
    link(product, term_id)
    unlink(product, term_id)
    body = compare(term_id, revisions(term_id)[1]).json()
    assert body["newer"]["revision_number"] == 2
    assert body["name"] is None
    assert body["definition"] is None
    assert body["properties"] == []
    assert body["data_product_relationships"]["available"] is True
    assert body["data_product_relationships"]["added"] == []
    assert body["changed_field_count"] == 0


def test_property_changes_count_once_per_named_property(world, db) -> None:
    created = create_term(
        world,
        world.glossary_a,
        status="published",
        properties=[{"name": "Source", "value": "CRM"}, {"name": "Unit", "value": "€"}],
    )
    term_id = created.json()["id"]
    draft = save_draft(
        term_id,
        created.headers["ETag"],
        definition="first",
        properties=[
            {"name": "Source", "value": "ERP"},
            {"name": "Unit", "value": "€"},
            {"name": "Steward", "value": "Finance"},
        ],
    )
    assert draft.status_code == 200
    body = compare(term_id, revisions(term_id)[1]).json()
    assert body["properties"] == [
        {"name": "Source", "before": ["CRM"], "after": ["ERP"]},
        {"name": "Steward", "before": [], "after": ["Finance"]},
    ]
    assert body["changed_field_count"] == 2


def test_relinked_products_mark_overwritten_history_unavailable(world, db) -> None:
    created = create_term(world, world.glossary_a, status="published")
    term_id = created.json()["id"]
    (product,) = make_products(db, world, "Returning product")
    link(product, term_id)
    publish(term_id)  # Version 2 introduces the link.
    unlink(product, term_id)
    publish(term_id)  # Version 3 retires it.
    # The original link predates the later drafts by more than clock resolution.
    db.execute(
        update(DataProductBusinessTerm)
        .where(DataProductBusinessTerm.business_term_id == term_id)
        .values(created_at=datetime(2020, 1, 1))
    )
    db.commit()
    link(product, term_id)
    publish(term_id)  # Version 4 re-introduces it, overwriting the first interval.
    ids = revisions(term_id)
    body = compare(term_id, ids[2]).json()
    assert body["newer"]["revision_number"] == 3
    assert body["data_product_relationships"]["available"] is False
    assert body["changed_field_count"] == 0
    latest = compare(term_id, ids[3]).json()
    assert latest["data_product_relationships"]["available"] is True
    assert latest["data_product_relationships"]["added"] == [
        {"id": product, "name": "Returning product"}
    ]
