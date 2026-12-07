"""Shared business meaning retains independent Collection identities and review packages."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from fastapi import HTTPException
from sqlalchemy import event, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased

from app.activity.model import MarketplaceActivity
from app.activity.service import _visible_catalogue_activity
from app.business_terms import ai_suggestions, reference_service, service
from app.business_terms import detail_service as concept_detail_service
from app.business_terms.models.revision import BusinessTermRevision
from app.business_terms.models.term import BusinessTerm
from app.business_terms.schemas import BusinessTermCreate, BusinessTermResponse
from app.core.database.session import engine
from app.domains.feature_scope import DomainFeatureScope
from app.domains.model import Domain
from app.glossaries.collection_mapping.context import (
    build_context as build_collection_context,
)
from app.glossaries.excel.repository import snapshot
from app.glossaries.excel.settings import ExcelSettings
from app.glossaries.model import Glossary
from app.logical_data_models import detail_service, link_service
from app.logical_data_models.model import (
    BusinessAttributeLogicalAttributeMapping,
    BusinessObjectLogicalEntityMapping,
    LogicalAttribute,
    LogicalDataModel,
    LogicalEntity,
)
from app.mcp import service as mcp_service
from app.relationships.graph.repository import load_nodes
from app.semantic_index.indexing.settings import WorkerSettings
from app.semantic_index.model import SemanticEmbeddingType, SemanticEntityType
from app.semantic_index.representations.builder import MarketplaceRepresentationBuilder
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User
from tests.business_terms.test_business_term_creation_mysql import CreationWorld
from tests.business_terms.test_business_term_creation_mysql import (
    world as creation_world,
)

world = creation_world
pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL database whose name ends with _test",
)


def collection(world: CreationWorld, name: str = "Insurance") -> Glossary:
    # Local implementation belongs to another Collection, not a duplicated source glossary.
    target = Glossary(
        name=name,
        description="Local business context",
        domain_id=world.glossary.domain_id,
        glossary_owner_id=world.actor.id,
        is_collection=True,
    )
    world.db.add(target)
    world.db.commit()
    return target


def concept(
    world: CreationWorld, kind: str = "business_attribute", status: str = "published"
) -> dict:
    response = world.client.post(
        "/business-terms",
        json={**world.payload(), "kind": kind, "status": status},
    )
    assert response.status_code == 201, response.text
    return response.json()


def imported(world: CreationWorld, target_id: int, source_id: int):
    return world.client.post(
        f"/glossaries/{target_id}/business-references",
        json={"referenced_business_concept_id": source_id},
    )


def test_collection_import_covers_all_members_and_preserves_existing_references(world):
    # More than one catalogue page imports in one transaction, without duplicating local context.
    sources = [
        service.create_term(
            world.db,
            BusinessTermCreate(
                **{
                    **world.payload(),
                    "name": f"{world.name}-{index}",
                    "kind": "business_object" if index == 0 else "business_attribute",
                    "status": "published" if index % 2 else "draft",
                }
            ),
            world.actor,
            commit=False,
        )
        for index in range(12)
    ]
    excluded = service.create_term(
        world.db, BusinessTermCreate(**world.payload()), world.actor, commit=False
    )
    world.db.commit()
    target = collection(world)
    local = imported(world, target.id, sources[0].id).json()
    reference_service.update_definition(
        world.db,
        local["id"],
        "Preserved local meaning",
        world.actor,
        local["row_version"],
    )
    path = f"/glossaries/{target.id}/business-references/import-collection"
    payload = {"source_collection_id": world.glossary.id}
    response = world.client.post(path, json=payload)
    assert response.status_code == 200, response.text
    assert response.json() == {"created_count": 11, "skipped_count": 1}
    rows = list(
        world.db.scalars(
            select(BusinessTerm).where(BusinessTerm.glossary_id == target.id)
        )
    )
    assert {row.referenced_business_concept_id for row in rows} == {
        s.id for s in sources
    }
    assert all(
        row._name is None
        and row._definition is None
        and row.parent_id is None
        and row.working_revision_id is None
        and row.published_revision_id is None
        for row in rows
    )
    assert all(row.referenced_business_concept_id != excluded.id for row in rows)
    assert (
        world.db.get_one(BusinessTerm, local["id"]).reference_definition
        == "Preserved local meaning"
    )
    assert world.client.post(path, json=payload).json() == {
        "created_count": 0,
        "skipped_count": 12,
    }


def test_collection_targets_include_partial_adoption_and_hide_complete_or_unwritable(
    world,
):
    first = concept(world, "business_object")
    second = concept(world)
    partial, complete = collection(world, "Partial"), collection(world, "Complete")
    imported(world, partial.id, first["id"])
    for source in (first, second):
        imported(world, complete.id, source["id"])
    response = world.client.get(
        f"/glossaries/{world.glossary.id}/reference-targets?search=Partial&limit=1"
    )
    assert response.status_code == 200, response.text
    assert response.json()["total"] == 1
    assert [row["id"] for row in response.json()["items"]] == [partial.id]
    all_targets = world.client.get(
        f"/glossaries/{world.glossary.id}/reference-targets"
    ).json()
    assert complete.id not in {row["id"] for row in all_targets["items"]}
    assert world.glossary.id not in {row["id"] for row in all_targets["items"]}
    world.actor.role = "guest"
    world.db.commit()
    assert (
        world.client.get(f"/glossaries/{world.glossary.id}/reference-targets").json()[
            "total"
        ]
        == 0
    )


def test_collection_import_flattens_references_and_excludes_archived_concepts(world):
    source = concept(world)
    adopted = collection(world, "Adopted")
    local = imported(world, adopted.id, source["id"]).json()
    reference_service.update_definition(
        world.db,
        local["id"],
        "Do not copy this context",
        world.actor,
        local["row_version"],
    )
    archived = service.create_term(
        world.db,
        BusinessTermCreate(
            **{**world.payload(), "name": "Archived", "kind": "business_object"}
        ),
        world.actor,
        commit=False,
    )
    world.db.commit()
    imported(world, adopted.id, archived.id)
    archived._archived = True
    world.db.commit()
    target = collection(world, "Destination")
    response = world.client.post(
        f"/glossaries/{target.id}/business-references/import-collection",
        json={"source_collection_id": adopted.id},
    )
    assert response.status_code == 200, response.text
    assert response.json() == {"created_count": 1, "skipped_count": 0}
    row = world.db.scalar(
        select(BusinessTerm).where(BusinessTerm.glossary_id == target.id)
    )
    assert row is not None and row.referenced_business_concept_id == source["id"]
    assert row.reference_definition is None
    original_response = world.client.post(
        f"/glossaries/{target.id}/business-references/import-collection",
        json={"source_collection_id": world.glossary.id},
    )
    assert original_response.json() == {"created_count": 0, "skipped_count": 1}


def test_collection_import_rolls_back_every_new_reference_on_late_failure(
    world, monkeypatch
):
    concept(world, "business_object")
    concept(world)
    target = collection(world)
    create = reference_service.create_reference
    calls = 0

    def reject_second(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise HTTPException(409, "Source changed while importing")
        return create(*args, **kwargs)

    monkeypatch.setattr(reference_service, "create_reference", reject_second)
    response = world.client.post(
        f"/glossaries/{target.id}/business-references/import-collection",
        json={"source_collection_id": world.glossary.id},
    )
    assert response.status_code == 409, response.text
    assert calls == 2
    assert (
        world.db.scalar(
            select(BusinessTerm.id).where(BusinessTerm.glossary_id == target.id)
        )
        is None
    )


@pytest.mark.parametrize("failure", ["same", "empty", "disabled", "denied", "private"])
def test_collection_import_revalidates_source_and_destination(world, failure):
    concept(world)
    target = collection(world)
    source_id = world.glossary.id
    if failure == "same":
        source_id = target.id
    elif failure == "empty":
        source_id = collection(world, "Empty").id
    elif failure == "disabled":
        world.actor.is_disabled = True
    elif failure == "denied":
        world.actor.role = "guest"
        # Ownership alone is not sufficient without the normal domain contribution rights.
    else:
        world.actor.role = "guest"
        world.glossary.status = "private"
        owner = User(
            username=f"private-{world.name}",
            email=f"private-{world.name}@example.test",
            password="unused",
        )
        world.db.add(owner)
        world.db.flush()
        world.glossary.glossary_owner_id = owner.id
        destination_domain = Domain(
            name=f"destination-{world.name}",
            description="Readable destination, unreadable source",
            functional_owner_id=world.actor.id,
        )
        world.db.add(destination_domain)
        world.db.flush()
        target.domain_id = destination_domain.id
        world.db.add(
            UserDomainResponsibility(
                user_id=world.actor.id,
                domain_id=destination_domain.id,
                role="steward",
            )
        )
    world.db.commit()
    response = world.client.post(
        f"/glossaries/{target.id}/business-references/import-collection",
        json={"source_collection_id": source_id},
    )
    expected_status = (
        422 if failure in ("same", "empty") else 404 if failure == "private" else 403
    )
    assert response.status_code == expected_status, response.text
    assert (
        world.db.scalar(
            select(BusinessTerm.id).where(BusinessTerm.glossary_id == target.id)
        )
        is None
    )


def test_collection_import_requires_destination_contribution_groups(world):
    # A manageable Collection still cannot accept Objects or Attributes when modelling is disabled.
    concept(world, "business_object")
    concept(world)
    target = collection(world)
    world.db.add(
        DomainFeatureScope(
            domain_id=target.domain_id,
            business_logical_modelling_enabled=False,
        )
    )
    world.db.commit()
    targets = world.client.get(f"/glossaries/{world.glossary.id}/reference-targets")
    assert targets.status_code == 200
    assert targets.json()["total"] == 0
    response = world.client.post(
        f"/glossaries/{target.id}/business-references/import-collection",
        json={"source_collection_id": world.glossary.id},
    )
    assert response.status_code == 403, response.text
    assert (
        world.db.scalar(
            select(BusinessTerm.id).where(BusinessTerm.glossary_id == target.id)
        )
        is None
    )


@pytest.mark.parametrize("kind", ["business_object", "business_attribute"])
def test_reference_definition_is_local_persistent_and_used_by_catalogue_readers(
    world: CreationWorld, kind: str
):
    source = concept(world, kind)
    target = collection(world)
    local = imported(world, target.id, source["id"]).json()
    assert local["original_definition"] == source["definition"]
    assert local["reference_definition"] is None
    sibling = imported(
        world, collection(world, "Other context").id, source["id"]
    ).json()
    path = f"/business-terms/{local['id']}"
    response = world.client.patch(
        f"{path}/reference",
        headers={"If-Match": f'"{local["row_version"]}"'},
        json={"definition": "  Collection-specific customer explanation  "},
    )
    assert response.status_code == 200, response.text
    saved = response.json()
    assert saved["definition"] == "Collection-specific customer explanation"
    assert saved["reference_definition"] == saved["definition"]
    assert saved["original_definition"] == source["definition"]
    assert saved["row_version"] == local["row_version"] + 1
    assert response.headers["ETag"] == f'"{saved["row_version"]}"'
    assert saved["updated_at"] != local["updated_at"]
    # Publication, ownership, local review packages and original content are not edited.
    for field in (
        "name",
        "kind",
        "status",
        "business_term_owner_id",
        "published_revision_id",
        "working_revision_id",
    ):
        assert saved[field] == local[field]
    world.db.expire_all()
    stored = world.db.get(BusinessTerm, local["id"])
    assert stored is not None
    assert stored.reference_definition == saved["definition"]
    assert stored._definition is None
    assert (
        world.db.scalar(
            select(BusinessTerm.id).where(
                BusinessTerm.definition == saved["definition"]
            )
        )
        == local["id"]
    )
    for prefix in ("", "/public"):
        detail = world.client.get(f"{prefix}{path}").json()
        assert detail["definition"] == saved["definition"]
        assert detail["reference_definition"] == saved["definition"]
        assert detail["original_definition"] == source["definition"]
        original = detail["authoritative_concept"]
        assert original["id"] == source["id"]
        assert original["definition"] == source["definition"]
        assert original["collection"] == {
            "id": world.glossary.id,
            "name": world.glossary.name,
        }
        assert original["data_domain"]["id"] == world.glossary.domain_id
        assert original["owner"]["id"] == world.actor.id
        assert original["published_version"] == source["version"]
        assert detail["local_context"]["collection"] == {
            "id": target.id,
            "name": target.name,
        }
        assert detail["local_context"]["data_domain"]["id"] == target.domain_id
        assert detail["local_context"]["collection_owner"]["id"] == world.actor.id
        page = world.client.get(
            f"{prefix}/business-terms?glossary_id={target.id}&paged=true&q=Collection-specific"
        )
        assert page.status_code == 200, page.text
        assert [item["id"] for item in page.json()["items"]] == [local["id"]]
        assert page.json()["items"][0]["definition"] == saved["definition"]
        assert page.json()["items"][0]["original_definition"] == source["definition"]
    for identity in (source["id"], sibling["id"]):
        assert (
            world.client.get(f"/business-terms/{identity}").json()["definition"]
            == source["definition"]
        )
    draft = world.client.put(
        f"/business-terms/{source['id']}/working",
        headers={"If-Match": f'"{source["row_version"]}"'},
        json={"name": "New authoritative name", "definition": "New original meaning"},
    )
    assert draft.status_code == 200, draft.text
    # Preparing new original wording must not disclose it as the published definition.
    for prefix in ("", "/public"):
        assert (
            world.client.get(f"{prefix}{path}").json()["original_definition"]
            == source["definition"]
        )
    published = world.client.post(
        f"/business-terms/{source['id']}/working/publish",
        headers={"If-Match": draft.headers["ETag"]},
        json={"revision_id": draft.json()["working_revision_id"]},
    )
    assert published.status_code == 200, published.text
    refreshed = world.client.get(path).json()
    assert refreshed["name"] == "New authoritative name"
    assert refreshed["definition"] == saved["definition"]
    assert refreshed["original_definition"] == "New original meaning"
    assert refreshed["reference_definition"] == saved["definition"]
    assert (
        world.client.get(f"/business-terms/{sibling['id']}").json()["definition"]
        == "New original meaning"
    )


@pytest.mark.parametrize("prefix", ["", "/public"])
def test_reference_detail_has_distinct_local_context_and_no_invented_local_version(
    world: CreationWorld, prefix: str
):
    source = concept(world, "business_object")
    owner = User(
        username=f"local-{world.name}",
        password="unused",
        email=f"local-{world.name}@example.test",
    )
    world.db.add(owner)
    world.db.flush()
    domain = Domain(name="Banking", description="", functional_owner_id=owner.id)
    world.db.add(domain)
    world.db.flush()
    target = collection(world)
    target.domain_id = domain.id
    target.glossary_owner_id = owner.id
    world.db.commit()
    local = imported(world, target.id, source["id"]).json()
    response = world.client.get(f"{prefix}/business-terms/{local['id']}")
    assert response.status_code == 200, response.text
    detail = response.json()
    assert detail["id"] == local["id"]
    assert detail["reference_definition"] is None
    assert detail["original_definition"] == source["definition"]
    assert detail["authoritative_concept"]["id"] == source["id"]
    assert detail["authoritative_concept"]["owner"]["id"] == world.actor.id
    assert (
        detail["authoritative_concept"]["data_domain"]["id"] == world.glossary.domain_id
    )
    assert detail["local_context"] == {
        "collection": {"id": target.id, "name": target.name},
        "data_domain": {"id": domain.id, "name": domain.name},
        "collection_owner": {"id": owner.id, "display_name": owner.username},
    }
    assert "published_version" not in detail["local_context"]
    assert "password" not in response.text
    assert (
        world.client.get(f"{prefix}/business-terms/{source['id']}").json()[
            "authoritative_concept"
        ]
        is None
    )


def test_reference_detail_batches_origin_context_reads(world: CreationWorld):
    source = concept(world)
    local = imported(world, collection(world).id, source["id"]).json()
    world.db.expunge_all()
    term = service.read_business_term(local["id"], world.db, world.actor)
    response = BusinessTermResponse.model_validate(term)
    statements = []

    def observe(_connection, _cursor, statement, _parameters, _context, _many):
        if statement.lstrip().upper().startswith("SELECT"):
            statements.append(statement)

    # Both Collections, domains and stewards load together, not once per displayed field.
    event.listen(world.db.bind, "before_cursor_execute", observe)
    try:
        detail = concept_detail_service.enrich_reference(world.db, term, response)
        payload = detail.model_dump()
    finally:
        event.remove(world.db.bind, "before_cursor_execute", observe)
    assert payload["authoritative_concept"]["id"] == source["id"]
    assert payload["local_context"]["collection"]["id"] == local["glossary_id"]
    assert 1 <= len(statements) <= 2, "\n".join(statements)


def test_reference_definition_rejects_stale_missing_tokens_and_inherited_field_writes(
    world: CreationWorld,
):
    source = concept(world)
    local = imported(world, collection(world).id, source["id"]).json()
    path = f"/business-terms/{local['id']}/reference"
    payload = {"definition": "Local explanation"}
    assert world.client.patch(path, json=payload).status_code == 428
    assert (
        world.client.patch(path, headers={"If-Match": '"0"'}, json=payload).status_code
        == 412
    )
    headers = {"If-Match": f'"{local["row_version"]}"'}
    for extra in (
        {"name": "Changed"},
        {"kind": "business_object"},
        {"parent_id": None},
        {"business_term_owner_id": world.actor.id},
        {"status": "draft"},
        {"properties": []},
        {"referenced_business_concept_id": source["id"]},
    ):
        assert (
            world.client.patch(
                path, headers=headers, json={**payload, **extra}
            ).status_code
            == 422
        )
    for definition in (" ", "x" * 65_536):
        assert (
            world.client.patch(
                path, headers=headers, json={"definition": definition}
            ).status_code
            == 422
        )
    assert (
        world.client.patch(
            f"/business-terms/{source['id']}/reference", headers=headers, json=payload
        ).status_code
        == 422
    )
    assert world.client.patch(path, headers=headers, json=payload).status_code == 200
    assert world.client.patch(path, headers=headers, json=payload).status_code == 412
    assert (
        world.client.get(f"/business-terms/{source['id']}").json()["definition"]
        == source["definition"]
    )


def test_reference_definition_requires_local_authority_active_source_and_contributions(
    world: CreationWorld,
):
    source = concept(world)
    target = collection(world)
    local_domain = Domain(
        name="Local stewardship", description="", functional_owner_id=world.actor.id
    )
    world.db.add(local_domain)
    world.db.flush()
    target.domain_id = local_domain.id
    world.db.commit()
    local = imported(world, target.id, source["id"]).json()
    path = f"/business-terms/{local['id']}/reference"
    headers = {"If-Match": f'"{local["row_version"]}"'}
    payload = {"definition": "Local explanation"}
    world.actor.role = "guest"
    world.db.commit()
    assert world.client.patch(path, headers=headers, json=payload).status_code == 403
    world.db.add(
        UserDomainResponsibility(
            user_id=world.actor.id,
            domain_id=target.domain_id,
            role="steward",
        )
    )
    world.db.commit()
    assert world.client.patch(path, headers=headers, json=payload).status_code == 200
    assert (
        world.client.put(
            f"/business-terms/{source['id']}/working",
            headers={"If-Match": f'"{source["row_version"]}"'},
            json={"name": source["name"], **payload},
        ).status_code
        == 403
    )
    local = world.client.get(f"/business-terms/{local['id']}").json()
    headers = {"If-Match": f'"{local["row_version"]}"'}
    configuration = DomainFeatureScope(
        domain_id=target.domain_id,
        business_logical_modelling_enabled=False,
    )
    world.db.add(configuration)
    world.db.commit()
    assert world.client.patch(path, headers=headers, json=payload).status_code == 403
    configuration.business_logical_modelling_enabled = True
    world.db.execute(
        update(BusinessTerm)
        .where(BusinessTerm.id == source["id"])
        .values(archived=True)
    )
    world.db.commit()
    assert world.client.patch(path, headers=headers, json=payload).status_code == 409


def test_target_selector_excludes_source_duplicates_and_supports_search_and_paging(
    world: CreationWorld,
):
    source = concept(world)
    insurance = collection(world, "Insurance")
    life = collection(world, "Life")
    local = imported(world, insurance.id, source["id"]).json()
    path = f"/business-terms/{source['id']}"
    assert world.client.get(f"{path}/reference-availability").json() == {
        "can_create_virtual_reference": True
    }
    response = world.client.get(f"{path}/reference-targets?search=LiFe&limit=1")
    assert response.status_code == 200, response.text
    domain = world.db.get(Domain, world.glossary.domain_id)
    assert domain is not None
    assert response.json() == {
        "items": [
            {
                "id": life.id,
                "name": life.name,
                "domain_id": world.glossary.domain_id,
                "domain_name": domain.name,
                "owner_id": world.actor.id,
                "owner_name": world.actor.username,
                "visibility": "public",
            }
        ],
        "total": 1,
    }
    assert world.client.get(f"{path}/reference-targets?offset=1").json() == {
        "items": [],
        "total": 1,
    }
    assert (
        world.client.get(f"/business-terms/{local['id']}/reference-targets").json()[
            "items"
        ][0]["id"]
        == life.id
    )
    assert world.client.get(
        f"/business-terms/{local['id']}/reference-availability"
    ).json() == {"can_create_virtual_reference": False}
    assert imported(world, life.id, source["id"]).status_code == 201
    assert world.client.get(f"{path}/reference-availability").json() == {
        "can_create_virtual_reference": False
    }


def test_target_selector_requires_actual_destination_governance(world: CreationWorld):
    source = concept(world, "business_object")
    allowed = collection(world)
    other_domain = Domain(
        name="Foreign scope", description="", functional_owner_id=world.actor.id
    )
    world.db.add(other_domain)
    world.db.flush()
    foreign = Glossary(
        name="Readable but not writable",
        description="",
        domain_id=other_domain.id,
        glossary_owner_id=world.actor.id,
        status="private",
    )
    world.db.add(foreign)
    world.actor.role = "guest"
    world.db.commit()
    path = f"/business-terms/{source['id']}"
    assert world.client.get(f"{path}/reference-targets").json()["total"] == 0
    assert world.client.get(f"{path}/reference-availability").json() == {
        "can_create_virtual_reference": False
    }
    assert imported(world, allowed.id, source["id"]).status_code == 403
    world.db.add(
        UserDomainResponsibility(
            user_id=world.actor.id,
            domain_id=world.glossary.domain_id,
            role="steward",
        )
    )
    world.db.commit()
    page = world.client.get(f"{path}/reference-targets")
    assert page.status_code == 200, page.text
    assert [row["id"] for row in page.json()["items"]] == [allowed.id]
    assert imported(world, foreign.id, source["id"]).status_code == 403


def test_target_selector_honors_contribution_groups_and_source_lifecycle(
    world: CreationWorld,
):
    source = concept(world)
    target = collection(world)
    needs_conversion = Glossary(
        name="Ordinary glossary",
        description="",
        domain_id=world.glossary.domain_id,
        glossary_owner_id=world.actor.id,
        is_collection=False,
    )
    world.db.add_all(
        [
            needs_conversion,
            DomainFeatureScope(
                domain_id=world.glossary.domain_id,
                glossary_business_terms_enabled=False,
            ),
        ]
    )
    world.db.commit()
    path = f"/business-terms/{source['id']}"
    assert [
        row["id"]
        for row in world.client.get(f"{path}/reference-targets").json()["items"]
    ] == [target.id]
    configuration = world.db.get(DomainFeatureScope, world.glossary.domain_id)
    assert configuration is not None
    configuration.business_logical_modelling_enabled = False
    world.db.commit()
    assert world.client.get(f"{path}/reference-targets").json()["total"] == 0
    assert world.client.get(f"{path}/reference-availability").json() == {
        "can_create_virtual_reference": False
    }
    world.db.execute(
        update(BusinessTerm)
        .where(BusinessTerm.id == source["id"])
        .values(archived=True)
    )
    world.db.commit()
    assert world.client.get(f"{path}/reference-targets").status_code == 409
    assert world.client.get(f"{path}/reference-availability").json() == {
        "can_create_virtual_reference": False
    }


def test_ordinary_terms_have_no_reference_action_or_targets(world: CreationWorld):
    source = concept(world, "business_term")
    collection(world)
    path = f"/business-terms/{source['id']}"
    assert world.client.get(f"{path}/reference-availability").json() == {
        "can_create_virtual_reference": False
    }
    assert world.client.get(f"{path}/reference-targets").status_code == 422


def test_target_selector_does_not_load_metadata_per_destination(world: CreationWorld):
    source = concept(world)
    for index in range(15):
        collection(world, f"Destination {index:02}")
    world.db.expunge_all()
    statements = []

    def observe(_connection, _cursor, statement, _parameters, _context, _many):
        if statement.lstrip().upper().startswith("SELECT"):
            statements.append(statement)

    event.listen(world.db.bind, "before_cursor_execute", observe)
    try:
        page = world.client.get(
            f"/business-terms/{source['id']}/reference-targets?limit=20"
        )
    finally:
        event.remove(world.db.bind, "before_cursor_execute", observe)
    assert page.status_code == 200, page.text
    assert len(page.json()["items"]) == 15
    assert page.json()["total"] == 15
    assert len(statements) <= 8, "\n".join(statements)


def test_origin_page_keeps_local_identity_effective_fields_and_collection_counts(
    world: CreationWorld,
):
    source = concept(world, "business_object")
    target = collection(world)
    local = imported(world, target.id, source["id"]).json()
    native_response = world.client.post(
        "/business-terms",
        json={
            **world.payload(),
            "glossary_id": target.id,
            "name": "Native attribute",
            "kind": "business_attribute",
        },
    )
    assert native_response.status_code == 201, native_response.text
    native = native_response.json()
    url = f"/business-terms?glossary_id={target.id}&paged=true"
    response = world.client.get(url + "&limit=1&origin=imported")
    assert response.status_code == 200, response.text
    page = response.json()
    assert page["total"] == 1
    assert page["origin_counts"] == {"local": 1, "imported": 1}
    item = page["items"][0]
    assert item["id"] == local["id"]
    assert item["referenced_business_concept_id"] == source["id"]
    assert item["origin"]["collection"]["id"] == world.glossary.id
    assert item["origin"]["data_domain"]["id"] == world.glossary.domain_id
    assert item["origin"]["owner"]["id"] == world.actor.id
    public = world.client.get(f"/public{url}&origin=imported")
    assert public.status_code == 200, public.text
    assert public.json()["items"][0]["id"] == local["id"]
    assert public.json()["items"][0]["origin"]["owner"]["id"] == world.actor.id
    assert public.json()["origin_counts"] == {"local": 0, "imported": 1}
    for query in ("statuses=draft", "statuses=archived", "archived=true"):
        assert world.client.get(f"/public{url}&{query}").json()["total"] == 0
    assert (
        world.client.get(url + "&origin=local").json()["items"][0]["id"] == native["id"]
    )
    assert (
        world.client.get(url + "&origin=local&origin=imported&limit=1&offset=1").json()[
            "total"
        ]
        == 2
    )
    filtered = world.client.get(
        url
        + f"&origin=imported&q=creation&kinds=business_object&statuses=published&owner_id={world.actor.id}"
    )
    assert filtered.status_code == 200, filtered.text
    assert filtered.json()["total"] == 1
    world.db.execute(
        update(BusinessTerm)
        .where(BusinessTerm.id == source["id"])
        .values(name="Changed source")
    )
    world.db.commit()
    assert (
        world.client.get(url + "&origin=imported").json()["items"][0]["name"]
        == "Changed source"
    )
    assert [
        row["id"]
        for row in world.client.get(
            f"/business-terms?glossary_id={target.id}&origin=imported"
        ).json()
    ] == [local["id"]]


@pytest.mark.parametrize("prefix", ["", "/public"])
def test_origin_page_batches_sources_across_collections_and_domains(
    world: CreationWorld,
    prefix: str,
):
    target = collection(world)
    other_domain = Domain(
        name=f"other-{world.name}", description="", functional_owner_id=world.actor.id
    )
    world.db.add(other_domain)
    world.db.flush()
    other = Glossary(
        name=f"other-{world.name}",
        description="",
        domain_id=other_domain.id,
        glossary_owner_id=world.actor.id,
    )
    world.db.add(other)
    world.db.commit()
    for index in range(6):
        response = world.client.post(
            "/business-terms",
            json={
                **world.payload(),
                "name": f"Shared {index}",
                "kind": "business_attribute",
                "status": "published",
                "glossary_id": world.glossary.id if index % 2 else other.id,
            },
        )
        assert response.status_code == 201, response.text
        assert imported(world, target.id, response.json()["id"]).status_code == 201
    counts = []
    statements = []

    def observe(_connection, _cursor, statement, _parameters, _context, _many):
        if statement.lstrip().upper().startswith("SELECT"):
            statements.append(statement)

    for limit in (1, 10):
        world.db.expunge_all()
        statements.clear()

        event.listen(world.db.bind, "before_cursor_execute", observe)
        try:
            response = world.client.get(
                f"{prefix}/business-terms?glossary_id={target.id}&paged=true&limit={limit}"
            )
        finally:
            event.remove(world.db.bind, "before_cursor_execute", observe)
        assert response.status_code == 200, response.text
        assert response.json()["total"] == 6
        counts.append(len(statements))
    assert counts[1] <= counts[0] + 1, counts
    assert (
        len({item["origin"]["data_domain"]["id"] for item in response.json()["items"]})
        == 2
    )


@pytest.mark.parametrize("prefix", ["", "/public"])
def test_downstream_usage_lists_distinct_targets_and_combines_facets(
    world: CreationWorld, prefix: str
):
    roots = []
    for name, kind in (
        ("Usage customer", "business_object"),
        ("Usage identifier", "business_attribute"),
        ("Usage unused", "business_attribute"),
    ):
        response = world.client.post(
            "/business-terms",
            json={**world.payload(), "name": name, "kind": kind, "status": "published"},
        )
        assert response.status_code == 201, response.text
        roots.append(response.json())
    destinations = [collection(world, name) for name in ("Zulu", "Alpha", "Insurance")]
    for target in destinations:
        assert imported(world, target.id, roots[0]["id"]).status_code == 201
    assert imported(world, destinations[0].id, roots[1]["id"]).status_code == 201
    external = world.client.post(
        "/business-terms",
        json={
            **world.payload(),
            "glossary_id": destinations[0].id,
            "kind": "business_attribute",
            "status": "published",
        },
    ).json()
    local = imported(world, world.glossary.id, external["id"]).json()
    # Importing via a reference resolves to the same authority, never a downstream chain.
    duplicate = imported(world, destinations[1].id, local["id"])
    assert duplicate.status_code == 201, duplicate.text
    url = f"{prefix}/business-terms?glossary_id={world.glossary.id}&paged=true"
    response = world.client.get(url)
    assert response.status_code == 200, response.text
    page = response.json()
    rows = {item["id"]: item for item in page["items"]}
    usage = rows[roots[0]["id"]]["virtual_reference_usage"]
    assert usage == {
        "collection_count": 3,
        "collections": [
            {"id": target.id, "name": target.name}
            for target in sorted(destinations, key=lambda target: target.name)
        ],
    }
    assert rows[roots[1]["id"]]["virtual_reference_usage"]["collection_count"] == 1
    for identity in (roots[2]["id"], local["id"]):
        assert rows[identity]["virtual_reference_usage"] == {
            "collection_count": 0,
            "collections": [],
        }
    assert page["used_in_counts"] == {"used": 2, "unused": 1}
    for selected, expected in (
        ("true", {roots[0]["id"], roots[1]["id"]}),
        ("false", {roots[2]["id"]}),
        ("true&used_in_other_collections=false", {root["id"] for root in roots}),
    ):
        filtered = world.client.get(
            f"{url}&used_in_other_collections={selected}"
        ).json()
        assert {item["id"] for item in filtered["items"]} == expected
        assert filtered["total"] == len(expected)
        assert filtered["used_in_counts"] == {"used": 2, "unused": 1}
    combined = world.client.get(
        f"{url}&used_in_other_collections=true&origin=local&q=Usage&kinds=business_attribute"
        f"&statuses=published&owner_id={world.actor.id}&limit=1"
    ).json()
    assert combined["items"][0]["id"] == roots[1]["id"]
    assert combined["total"] == 1
    assert combined["used_in_counts"] == {"used": 1, "unused": 1}
    assert combined["origin_counts"] == {"local": 1, "imported": 0}
    assert (
        world.client.get(
            f"{url}&origin=imported&used_in_other_collections=false"
        ).json()["total"]
        == 0
    )
    assert (
        world.client.get(
            f"{url}&used_in_other_collections=true&limit=1&offset=1"
        ).json()["total"]
        == 2
    )


def test_downstream_usage_excludes_hidden_removed_and_archived_targets(
    world: CreationWorld,
):
    source = concept(world, "business_object")
    target = collection(world, "Hidden target")
    local = imported(world, target.id, source["id"]).json()
    stranger = User(
        username=f"stranger-{world.name}",
        password="unused",
        email=f"stranger-{world.name}@example.test",
        role="guest",
    )
    world.db.add(stranger)
    world.db.flush()
    foreign_domain = Domain(
        name="Foreign usage domain", description="", functional_owner_id=stranger.id
    )
    world.db.add(foreign_domain)
    world.db.flush()
    target.domain_id = foreign_domain.id
    target.glossary_owner_id = stranger.id
    target.status = "private"
    world.db.commit()
    url = f"/business-terms?glossary_id={world.glossary.id}&paged=true"
    assert (
        world.client.get(url).json()["items"][0]["virtual_reference_usage"][
            "collection_count"
        ]
        == 1
    )
    world.actor.role = "guest"
    world.db.commit()
    for prefix in ("", "/public"):
        page = world.client.get(prefix + url).json()
        assert page["items"][0]["virtual_reference_usage"] == {
            "collection_count": 0,
            "collections": [],
        }
        assert page["used_in_counts"] == {"used": 0, "unused": 1}
    world.actor.role = "admin"
    world.db.commit()
    world.db.execute(
        update(BusinessTerm)
        .where(BusinessTerm.id == source["id"])
        .values(archived=True)
    )
    world.db.commit()
    assert (
        world.client.get(url).json()["items"][0]["virtual_reference_usage"][
            "collection_count"
        ]
        == 0
    )
    world.db.execute(
        update(BusinessTerm)
        .where(BusinessTerm.id == source["id"])
        .values(archived=False)
    )
    world.db.commit()
    assert (
        world.client.delete(
            f"/business-terms/{local['id']}/reference",
            headers={"If-Match": f'"{local["row_version"]}"'},
        ).status_code
        == 204
    )
    assert (
        world.client.get(url).json()["items"][0]["virtual_reference_usage"][
            "collection_count"
        ]
        == 0
    )


@pytest.mark.parametrize("prefix", ["", "/public"])
def test_downstream_usage_loading_stays_batched(world: CreationWorld, prefix: str):
    targets = [collection(world, name) for name in ("Usage A", "Usage B", "Usage C")]
    for index in range(6):
        response = world.client.post(
            "/business-terms",
            json={
                **world.payload(),
                "name": f"Usage {index}",
                "kind": "business_object",
                "status": "published",
            },
        )
        assert response.status_code == 201, response.text
        for target in targets:
            assert imported(world, target.id, response.json()["id"]).status_code == 201
    statements = []
    counts = []

    def observe(_connection, _cursor, statement, _parameters, _context, _many):
        if statement.lstrip().upper().startswith("SELECT"):
            statements.append(statement)

    for limit in (1, 10):
        world.db.expunge_all()
        statements.clear()
        event.listen(world.db.bind, "before_cursor_execute", observe)
        try:
            response = world.client.get(
                f"{prefix}/business-terms?glossary_id={world.glossary.id}&paged=true&limit={limit}"
            )
        finally:
            event.remove(world.db.bind, "before_cursor_execute", observe)
        assert response.status_code == 200, response.text
        assert response.json()["total"] == 6
        assert all(
            item["virtual_reference_usage"]["collection_count"] == 3
            for item in response.json()["items"]
        )
        counts.append(len(statements))
    assert counts[1] <= counts[0] + 1, counts


@pytest.mark.parametrize("kind", ["business_object", "business_attribute"])
def test_import_is_thin_and_resolves_authoritative_meaning(
    world: CreationWorld, kind: str
):
    source = concept(world, kind)
    target = collection(world)
    response = imported(world, target.id, source["id"])
    assert response.status_code == 201, response.text
    local = response.json()
    assert local["id"] != source["id"]
    assert local["glossary_id"] == target.id
    assert local["kind"] == kind
    assert local["is_imported"] is True
    assert local["referenced_business_concept_id"] == source["id"]
    assert local["source_collection"] == {
        "id": world.glossary.id,
        "name": world.glossary.name,
    }
    for field in (
        "name",
        "definition",
        "business_term_owner_id",
        "status",
        "version",
        "published_revision_id",
    ):
        assert local[field] == source[field]
    assert local["parent_id"] is None
    raw = world.db.execute(
        text(
            "SELECT name, definition, business_term_owner_id, status, archived, current, version, published_revision_id, working_revision_id FROM business_term WHERE id=:id"
        ),
        {"id": local["id"]},
    ).one()
    assert all(value is None for value in raw)
    assert snapshot(world.db, target.id, ExcelSettings()).terms == {}
    assert (
        world.db.scalars(
            select(BusinessTermRevision.id).where(
                BusinessTermRevision.business_term_id == local["id"]
            )
        ).all()
        == []
    )
    assert (
        world.client.get(f"/business-terms/{local['id']}/published").json()[
            "properties"
        ]
        == world.payload()["properties"]
    )
    listing = world.client.get(f"/glossaries/{target.id}/terms").json()
    assert [item["id"] for item in listing["items"]] == [local["id"]]
    assert listing["items"][0]["is_imported"] is True
    compact = world.client.get(
        f"/business-terms?glossary_id={target.id}&compact=true"
    ).json()
    assert compact[0]["referenced_business_concept_id"] == source["id"]
    # Aliased relationship readers must resolve the same source without a cartesian product.
    alias = aliased(BusinessTerm)
    assert (
        world.db.scalar(select(alias.name).where(alias.id == local["id"]))
        == source["name"]
    )


def test_native_bulk_updates_keep_authority_and_reference_reads_consistent(
    world: CreationWorld,
):
    source = concept(world)
    local = imported(world, collection(world).id, source["id"]).json()
    changes = {
        "name": "Reprojected shared identifier",
        "definition": "Refreshed authoritative projection",
        "status": "draft",
        "business_term_owner_id": world.actor.id,
        "archived": True,
        "current": False,
        "version": source["version"] + 1,
    }
    world.db.execute(
        update(BusinessTerm).where(BusinessTerm.id == source["id"]).values(**changes)
    )
    world.db.commit()
    world.db.expire_all()
    authority = world.client.get(f"/business-terms/{source['id']}").json()
    reference = world.client.get(f"/business-terms/{local['id']}").json()
    for field, value in changes.items():
        assert authority[field] == value
        assert reference[field] == value
    assert reference["id"] == local["id"]


def test_source_publication_updates_reference_without_copy_or_sync(
    world: CreationWorld,
):
    source = concept(world)
    target = collection(world)
    local = imported(world, target.id, source["id"]).json()
    assert world.client.get(f"/business-terms/{local['id']}").status_code == 200
    saved = world.client.put(
        f"/business-terms/{source['id']}/working",
        headers={"If-Match": f'"{source["row_version"]}"'},
        json={"name": "Shared identifier", "definition": "New agreed definition"},
    )
    assert saved.status_code == 200, saved.text
    before = world.client.get(f"/business-terms/{local['id']}").json()
    assert before["definition"] == source["definition"]
    draft = saved.json()
    published = world.client.post(
        f"/business-terms/{source['id']}/working/publish",
        headers={"If-Match": saved.headers["ETag"]},
        json={"revision_id": draft["working_revision_id"]},
    )
    assert published.status_code == 200, published.text
    after = world.client.get(f"/business-terms/{local['id']}").json()
    assert after["name"] == "Shared identifier"
    assert after["definition"] == "New agreed definition"
    assert after["version"] == published.json()["version"]
    assert after["published_revision_id"] == published.json()["published_revision_id"]
    assert after["id"] == local["id"]
    filtered = world.client.get(
        f"/business-terms?glossary_id={target.id}&q=Shared"
    ).json()
    assert [item["id"] for item in filtered] == [local["id"]]


def test_normalizes_import_candidate_and_rejects_duplicate_and_self_import(
    world: CreationWorld,
):
    source = concept(world)
    target = collection(world)
    local = imported(world, target.id, source["id"]).json()
    assert imported(world, target.id, source["id"]).status_code == 409
    assert imported(world, world.glossary.id, source["id"]).status_code == 422
    assert imported(world, world.glossary.id, local["id"]).status_code == 422
    another = collection(world, "Life")
    normalized = imported(world, another.id, local["id"])
    assert normalized.status_code == 201, normalized.text
    assert normalized.json()["referenced_business_concept_id"] == source["id"]
    assert imported(world, another.id, source["id"]).status_code == 409
    unsupported = concept(world, "business_term")
    assert imported(world, target.id, unsupported["id"]).status_code == 422


def test_first_local_relationship_draft_can_be_discarded_without_semantic_revision(
    world: CreationWorld,
):
    source = concept(world)
    target = collection(world)
    local = imported(world, target.id, source["id"]).json()
    other = world.client.post(
        "/business-terms",
        json={
            **world.payload(),
            "glossary_id": target.id,
            "name": "Local object",
            "kind": "business_object",
            "status": "published",
        },
    ).json()
    predicate = world.client.post(
        f"/glossaries/{target.id}/relationship-types",
        json={
            "key": "relates_to",
            "label": "Relates to",
            "description": "Local review",
        },
    ).json()
    world.actor.role = "guest"
    world.db.add(
        UserDomainResponsibility(
            user_id=world.actor.id, domain_id=target.domain_id, role="steward"
        )
    )
    world.db.commit()
    proposed = world.client.post(
        f"/business-terms/{local['id']}/relationships",
        json={
            "relationship_type_id": predicate["id"],
            "object_term_id": other["id"],
        },
    )
    assert proposed.status_code == 201, proposed.text
    current = world.client.get(f"/business-terms/{local['id']}")
    package = current.json()["working_revision_id"]
    denied = world.client.post(
        f"/business-terms/{local['id']}/working/publish",
        headers={"If-Match": current.headers["ETag"]},
        json={"revision_id": package},
    )
    assert denied.status_code == 403, denied.text
    discarded = world.client.delete(
        f"/business-terms/{local['id']}/working",
        headers={"If-Match": current.headers["ETag"]},
    )
    assert discarded.status_code == 200, discarded.text
    assert discarded.json()["working_revision_id"] is None
    assert discarded.json()["local_published_revision_id"] is None
    assert discarded.json()["published_revision_id"] == source["published_revision_id"]
    assert world.client.get(f"/business-terms/{local['id']}/relationships").json() == []
    assert (
        world.client.get(f"/business-terms/{source['id']}/revisions").json()[0]["id"]
        == source["published_revision_id"]
    )


def test_governed_edits_archive_and_reclassification_are_protected(
    world: CreationWorld,
):
    source = concept(world)
    target = collection(world)
    local = imported(world, target.id, source["id"]).json()
    headers = {"If-Match": f'"{local["row_version"]}"'}
    edited = world.client.put(
        f"/business-terms/{local['id']}/working",
        headers=headers,
        json={
            "name": "Divergent",
            "definition": "Not authoritative",
            "business_term_owner_id": world.actor.id,
        },
    )
    assert edited.status_code == 422, edited.text
    assert "authoritative Collection" in edited.json()["detail"]
    assert (
        world.client.post(
            f"/business-terms/{local['id']}/archive", headers=headers
        ).status_code
        == 422
    )
    changed_kind = world.client.put(
        f"/business-terms/{source['id']}/working",
        headers={"If-Match": f'"{source["row_version"]}"'},
        json={
            "name": source["name"],
            "definition": source["definition"],
            "kind": "business_object",
        },
    )
    assert changed_kind.status_code == 409, changed_kind.text
    archived = world.client.post(
        f"/business-terms/{source['id']}/archive",
        headers={"If-Match": f'"{source["row_version"]}"'},
    )
    assert archived.status_code == 200, archived.text
    historical = world.client.get(f"/business-terms/{local['id']}").json()
    assert historical["archived"] is True
    assert historical["id"] == local["id"]
    assert (
        imported(world, collection(world, "New usage").id, source["id"]).status_code
        == 409
    )


@pytest.mark.parametrize("kind", ["business_object", "business_attribute"])
def test_local_logical_mapping_does_not_change_source(world: CreationWorld, kind: str):
    source = concept(world, kind)
    target = collection(world)
    local = imported(world, target.id, source["id"]).json()
    model = LogicalDataModel(
        code=f"local-{kind}",
        name="Insurance logical model",
        data_domain_id=target.domain_id,
        status="published",
    )
    world.db.add(model)
    world.db.flush()
    entity = LogicalEntity(
        logical_data_model_id=model.id,
        code="policy",
        name="Policy",
        status="published",
    )
    world.db.add(entity)
    world.db.flush()
    logical = entity
    if kind == "business_attribute":
        logical = LogicalAttribute(
            logical_entity_id=entity.id,
            code="personal_id",
            name="Personal identifier",
            status="published",
        )
        world.db.add(logical)
    world.db.commit()
    editor = world.client.get(f"/business-terms/{local['id']}/logical-link")
    assert editor.status_code == 200, editor.text
    saved = world.client.put(
        f"/business-terms/{local['id']}/logical-link",
        json={
            "version": editor.json()["version"],
            "logical_model_id": model.id,
            "logical_concept_id": logical.id,
        },
    )
    assert saved.status_code == 200, saved.text
    mapping = (
        BusinessObjectLogicalEntityMapping
        if kind == "business_object"
        else BusinessAttributeLogicalAttributeMapping
    )
    assert world.db.scalars(select(mapping.business_term_id)).all() == [local["id"]]
    assert (
        world.client.get(f"/business-terms/{source['id']}/logical-link").json()[
            "logical_count"
        ]
        == 0
    )
    removal = world.client.delete(
        f"/business-terms/{local['id']}/reference",
        headers={"If-Match": f'"{local["row_version"]}"'},
    )
    assert removal.status_code == 409, removal.text
    archived = world.client.post(
        f"/business-terms/{source['id']}/archive",
        headers={"If-Match": f'"{source["row_version"]}"'},
    )
    assert archived.status_code == 200, archived.text
    reverse = link_service.read_editor(
        world.db,
        world.actor,
        model.id,
        logical.id,
        attribute=kind == "business_attribute",
    )
    assert reverse.business is not None
    assert reverse.business.id == local["id"]
    options = link_service.search_options(
        world.db,
        world.actor,
        model.id,
        logical.id,
        attribute=kind == "business_attribute",
        layer="business",
        search="",
    )
    assert local["id"] not in [item.id for item in options]
    owner = User(
        username=f"source-owner-{world.name}",
        password="unused",
        email=f"source-owner-{world.name}@example.test",
    )
    world.db.add(owner)
    world.db.flush()
    world.glossary.glossary_owner_id = owner.id
    world.glossary.status = "private"
    world.actor.role = "guest"
    world.db.commit()
    hidden = detail_service._business_mappings(
        world.db,
        world.actor,
        logical.id,
        attribute=kind == "business_attribute",
        offset=0,
    )
    assert hidden.total == 0
    assert hidden.items == []


@pytest.mark.parametrize("source_status", ["draft", "published"])
def test_local_relationship_publication_uses_content_free_review_packages(
    world: CreationWorld,
    source_status: str,
):
    source = concept(world, status=source_status)
    target = collection(world)
    local = imported(world, target.id, source["id"]).json()
    other = world.client.post(
        "/business-terms",
        json={
            **world.payload(),
            "glossary_id": target.id,
            "name": "Insurance Policy",
            "kind": "business_object",
            "status": "published",
        },
    ).json()
    predicate = world.client.post(
        f"/glossaries/{target.id}/relationship-types",
        json={
            "key": "relates_to",
            "label": "Relates to",
            "description": "Local association",
        },
    ).json()
    proposed = world.client.post(
        f"/business-terms/{local['id']}/relationships",
        json={"relationship_type_id": predicate["id"], "object_term_id": other["id"]},
    )
    assert proposed.status_code == 201, proposed.text
    assert proposed.json()["subject_term_id"] == local["id"]
    assert proposed.json()["state"] == "draft"
    current = world.client.get(f"/business-terms/{local['id']}")
    working = world.client.get(f"/business-terms/{local['id']}/working")
    assert working.status_code == 200, working.text
    assert working.json()["is_context_only"] is True
    package = world.db.execute(
        text("SELECT name, definition FROM business_term_revision WHERE id=:id"),
        {"id": working.json()["id"]},
    ).one()
    assert package == (None, None)
    published = world.client.post(
        f"/business-terms/{local['id']}/working/publish",
        headers={"If-Match": current.headers["ETag"]},
        json={"revision_id": working.json()["id"]},
    )
    assert published.status_code == 200, published.text
    assert published.json()["published_revision_id"] == source["published_revision_id"]
    assert published.json()["local_published_revision_id"] == working.json()["id"]
    rows = world.client.get(f"/business-terms/{local['id']}/relationships").json()
    assert rows[0]["state"] == "published"
    assert rows[0]["subject_term_id"] == local["id"]
    assert (
        world.client.get(f"/business-terms/{source['id']}/relationships").json() == []
    )
    assert (
        world.db.scalar(
            select(BusinessTerm.effective_published_revision_id).where(
                BusinessTerm.id == local["id"]
            )
        )
        == source["published_revision_id"]
    )
    nodes = load_nodes(world.db, [local["id"]], world.actor)
    if source_status == "draft":
        assert nodes == {}
        assert (
            world.client.get(f"/public/business-terms/{local['id']}").status_code == 404
        )
        semantic_publication = world.client.post(
            f"/business-terms/{source['id']}/working/publish",
            headers={"If-Match": f'"{source["row_version"]}"'},
            json={"revision_id": source["working_revision_id"]},
        )
        assert semantic_publication.status_code == 200, semantic_publication.text
        nodes = load_nodes(world.db, [local["id"]], world.actor)
    assert nodes[local["id"]].name == source["name"]
    assert nodes[local["id"]].glossary_id == target.id
    comparison = world.client.get(
        f"/business-terms/{local['id']}/revisions/{working.json()['id']}/comparison"
    )
    assert comparison.status_code == 200, comparison.text
    assert comparison.json()["older"]["is_context_only"] is True
    assert comparison.json()["definition"] is None
    assert (
        world.client.delete(
            f"/business-terms/{local['id']}/reference",
            headers={"If-Match": published.headers["ETag"]},
        ).status_code
        == 409
    )


def test_remove_unused_reference_preserves_source_and_checks_etag(world: CreationWorld):
    source = concept(world)
    local = imported(world, collection(world).id, source["id"]).json()
    path = f"/business-terms/{local['id']}/reference"
    assert world.client.delete(path).status_code == 428
    assert world.client.delete(path, headers={"If-Match": '"999"'}).status_code == 412
    removed = world.client.delete(
        path, headers={"If-Match": f'"{local["row_version"]}"'}
    )
    assert removed.status_code == 204, removed.text
    assert world.client.get(f"/business-terms/{local['id']}").status_code == 404
    assert world.client.get(f"/business-terms/{source['id']}").status_code == 200
    assert (
        world.client.delete(f"/business-terms/{source['id']}/reference").status_code
        == 422
    )


def test_reference_used_by_local_hierarchy_cannot_be_removed(world: CreationWorld):
    source = concept(world)
    target_id = collection(world).id
    local = imported(world, target_id, source["id"]).json()
    child = world.client.post(
        "/business-terms",
        json={
            **world.payload(),
            "glossary_id": target_id,
            "parent_id": local["id"],
            "name": "Independent local child",
        },
    )
    assert child.status_code == 201, child.text
    in_use = world.client.delete(
        f"/business-terms/{local['id']}/reference",
        headers={"If-Match": f'"{local["row_version"]}"'},
    )
    assert in_use.status_code == 409, in_use.text
    retained = world.client.get(f"/business-terms/{child.json()['id']}")
    assert retained.status_code == 200, retained.text
    assert retained.json()["parent"]["id"] == local["id"]


def test_private_source_cannot_leak_through_public_collection(world: CreationWorld):
    source = concept(world)
    target = collection(world)
    local = imported(world, target.id, source["id"]).json()
    assert world.client.get(f"/business-terms/{local['id']}").status_code == 200
    updated = world.client.patch(
        f"/business-terms/{local['id']}/reference",
        headers={"If-Match": f'"{local["row_version"]}"'},
        json={"definition": "Local context still requires source access"},
    )
    assert updated.status_code == 200, updated.text
    child = world.client.post(
        "/business-terms",
        json={
            **world.payload(),
            "glossary_id": target.id,
            "parent_id": local["id"],
            "name": "Independent local child",
            "status": "published",
        },
    )
    assert child.status_code == 201, child.text
    other = User(
        username=f"source-owner-{world.name}",
        password="unused",
        email=f"source-{world.name}@example.test",
    )
    world.db.add(other)
    world.db.flush()
    world.glossary.glossary_owner_id = other.id
    world.glossary.status = "private"
    world.actor.role = "guest"
    world.db.commit()
    world.db.expunge_all()
    assert world.client.get(f"/business-terms/{local['id']}").status_code == 404
    visible = world.client.get(f"/business-terms?glossary_id={target.id}").json()
    assert [row["id"] for row in visible] == [child.json()["id"]]
    assert visible[0]["parent"] is None
    world.db.expunge_all()
    page = world.client.get(f"/business-terms?glossary_id={target.id}&paged=true")
    assert page.status_code == 200, page.text
    assert page.json()["origin_counts"] == {"local": 1, "imported": 0}
    assert [row["id"] for row in page.json()["items"]] == [child.json()["id"]]
    assert page.json()["items"][0]["parent"] is None
    public_page = world.client.get(
        f"/public/business-terms?glossary_id={target.id}&paged=true"
    )
    assert public_page.status_code == 200, public_page.text
    assert public_page.json()["origin_counts"]["imported"] == 0
    listed = world.client.get(f"/glossaries/{target.id}/terms").json()
    assert [row["id"] for row in listed["items"]] == [child.json()["id"]]
    assert listed["items"][0]["parent"] is None
    assert listed["total"] == 1
    for prefix in ("", "/public"):
        detail = world.client.get(f"{prefix}/business-terms/{child.json()['id']}")
        assert detail.status_code == 200, detail.text
        assert detail.json()["parent"] is None
    assert world.client.get(f"/public/business-terms/{local['id']}").status_code == 404
    assert (
        world.client.patch(
            f"/business-terms/{local['id']}/reference",
            headers={"If-Match": f'"{local["row_version"]}"'},
            json={"definition": "Must not bypass source visibility"},
        ).status_code
        == 404
    )
    assert load_nodes(world.db, [local["id"]], world.actor) == {}
    with pytest.raises(HTTPException) as hidden:
        mcp_service.get_business_term(local["id"], world.db, world.actor)
    assert hidden.value.status_code == 404
    visible_activity = world.db.scalars(
        select(MarketplaceActivity.entity_id).where(
            MarketplaceActivity.entity_type == "business_term",
            _visible_catalogue_activity(world.actor),
        )
    ).all()
    assert local["id"] not in visible_activity
    assert imported(world, target.id, source["id"]).status_code == 403


def test_collection_listing_has_bounded_queries(world: CreationWorld):
    source = concept(world)
    target = collection(world)
    first = imported(world, target.id, source["id"])
    assert first.status_code == 201, first.text
    # Distinct authoritative concepts exercise batched resolution rather than repeated identity-map hits.
    for index in range(12):
        created = world.client.post(
            "/business-terms",
            json={
                **world.payload(),
                "name": f"Shared {index}",
                "kind": "business_attribute",
                "status": "published",
            },
        ).json()
        assert imported(world, target.id, created["id"]).status_code == 201
    world.db.expunge_all()
    queries = []

    def observe(_connection, _cursor, statement, _parameters, _context, _many):
        if statement.lstrip().upper().startswith("SELECT"):
            queries.append(statement)

    event.listen(world.db.bind, "before_cursor_execute", observe)
    try:
        rows = world.client.get(f"/business-terms?glossary_id={target.id}").json()
    finally:
        event.remove(world.db.bind, "before_cursor_execute", observe)
    assert len(rows) == 13
    assert all(row["source_collection"]["id"] == world.glossary.id for row in rows)
    assert len(queries) <= 8, "\n".join(queries)


@pytest.mark.parametrize("kind", ["business_object", "business_attribute"])
@pytest.mark.parametrize(
    "invalid",
    ["wrong_kind", "chain", "same_collection", "duplicate", "content", "root_delete"],
)
def test_database_guards_apply_to_every_writer(
    world: CreationWorld, invalid: str, kind: str
):
    source = concept(world, kind)
    target = collection(world)
    local = imported(world, target.id, source["id"]).json()
    values = {"target": target.id, "source": source["id"], "kind": source["kind"]}
    if invalid == "wrong_kind":
        values["kind"] = (
            "business_object" if kind == "business_attribute" else "business_attribute"
        )
    if invalid == "chain":
        values["source"] = local["id"]
        values["target"] = collection(world, "Life").id
    if invalid == "same_collection":
        values["target"] = world.glossary.id
    with pytest.raises(IntegrityError), world.db.begin_nested():
        connection = world.db.connection()
        if invalid == "content":
            connection.execute(
                text("UPDATE business_term SET name='Divergent' WHERE id=:id"),
                {"id": local["id"]},
            )
        elif invalid == "root_delete":
            connection.execute(
                text("DELETE FROM business_term WHERE id=:id"), {"id": source["id"]}
            )
        else:
            connection.execute(
                text(
                    "INSERT INTO business_term (glossary_id, kind, referenced_business_concept_id, name, definition, status, business_term_owner_id, archived, current, version) VALUES (:target, :kind, :source, NULL, NULL, NULL, NULL, NULL, NULL, NULL)"
                ),
                values,
            )


def test_preexisting_reclassification_draft_cannot_invalidate_later_import(
    world: CreationWorld,
):
    source = concept(world)
    saved = world.client.put(
        f"/business-terms/{source['id']}/working",
        headers={"If-Match": f'"{source["row_version"]}"'},
        json={
            "name": source["name"],
            "definition": source["definition"],
            "kind": "business_object",
        },
    )
    assert saved.status_code == 200, saved.text
    local = imported(world, collection(world).id, source["id"])
    assert local.status_code == 201, local.text
    published = world.client.post(
        f"/business-terms/{source['id']}/working/publish",
        headers={"If-Match": saved.headers["ETag"]},
        json={"revision_id": saved.json()["working_revision_id"]},
    )
    assert published.status_code == 409, published.text
    assert (
        world.client.get(f"/business-terms/{local.json()['id']}").json()["kind"]
        == "business_attribute"
    )


def test_import_requires_local_authority_but_not_source_edit_authority(
    world: CreationWorld,
):
    source = concept(world)
    target = collection(world)
    local_domain = Domain(
        name=f"local-{world.name}",
        description="Independent local implementation",
        functional_owner_id=world.actor.id,
    )
    world.db.add(local_domain)
    world.db.flush()
    target.domain_id = local_domain.id
    world.actor.role = "guest"
    world.db.commit()
    assert imported(world, target.id, source["id"]).status_code == 403
    world.db.add(
        UserDomainResponsibility(
            user_id=world.actor.id,
            domain_id=local_domain.id,
            role="steward",
        )
    )
    world.db.commit()
    local = imported(world, target.id, source["id"])
    assert local.status_code == 201, local.text
    source_edit = world.client.put(
        f"/business-terms/{source['id']}/working",
        headers={"If-Match": f'"{source["row_version"]}"'},
        json={"name": "Unauthorized", "definition": "Different"},
    )
    assert source_edit.status_code == 403
    owner = User(
        username=f"authority-{world.name}",
        password="unused",
        email=f"authority-{world.name}@example.test",
    )
    world.db.add(owner)
    world.db.flush()
    world.glossary.glossary_owner_id = owner.id
    world.glossary.status = "private"
    model = LogicalDataModel(
        code=f"local-{world.name}",
        name="Local mapping context",
        data_domain_id=local_domain.id,
        status="published",
    )
    world.db.add(model)
    world.db.commit()
    assert ai_suggestions._existing_terms_context(world.db, target.id, world.actor) == (
        0,
        [],
    )
    assert (
        build_collection_context(world.db, target.id, model.id, world.actor).terms == {}
    )
    world.glossary.status = "public"
    world.db.commit()
    removed = world.client.delete(
        f"/business-terms/{local.json()['id']}/reference",
        headers={"If-Match": local.headers["ETag"]},
    )
    assert removed.status_code == 204, removed.text


def test_draft_meaning_and_ownership_resolve_without_local_semantic_history(
    world: CreationWorld,
):
    source_response = world.client.post(
        "/business-terms",
        json={**world.payload(), "kind": "business_object", "status": "draft"},
    )
    assert source_response.status_code == 201, source_response.text
    source = source_response.json()
    local = imported(world, collection(world).id, source["id"]).json()
    assert local["status"] == "draft"
    assert (
        world.client.get(f"/business-terms/{local['id']}/published").status_code == 404
    )
    assert load_nodes(world.db, [local["id"]], world.actor) == {}
    owner = User(
        username=f"owner-{world.name}",
        password="unused",
        email=f"owner-{world.name}@example.test",
    )
    world.db.add(owner)
    world.db.commit()
    saved = world.client.put(
        f"/business-terms/{source['id']}/working",
        headers={"If-Match": source_response.headers["ETag"]},
        json={
            "name": "Shared object",
            "definition": "Shared draft meaning",
            "business_term_owner_id": owner.id,
        },
    )
    assert saved.status_code == 200, saved.text
    effective = world.client.get(f"/business-terms/{local['id']}").json()
    assert effective["business_term_owner_id"] == owner.id
    assert effective["name"] == "Shared object"
    assert effective["definition"] == "Shared draft meaning"
    published = world.client.post(
        f"/business-terms/{source['id']}/working/publish",
        headers={"If-Match": saved.headers["ETag"]},
        json={"revision_id": saved.json()["working_revision_id"]},
    )
    assert published.status_code == 200, published.text
    assert (
        world.client.get(f"/business-terms/{local['id']}").json()["status"]
        == "published"
    )
    assert world.client.get(f"/business-terms/{local['id']}/revisions").json() == []


def test_reference_does_not_duplicate_authoritative_semantic_embeddings(
    world: CreationWorld,
):
    source = concept(world)
    local = imported(world, collection(world).id, source["id"]).json()
    builder = MarketplaceRepresentationBuilder(WorkerSettings())
    requested = set(SemanticEmbeddingType)
    authoritative = builder.build(
        world.db, SemanticEntityType.BUSINESS_TERM, source["id"], requested
    )
    reference = builder.build(
        world.db, SemanticEntityType.BUSINESS_TERM, local["id"], requested
    )
    assert authoritative.representations
    assert reference.representations == ()


def test_disabled_local_contributions_block_reference_creation_and_removal(
    world: CreationWorld,
):
    source = concept(world)
    target = collection(world)
    local = imported(world, target.id, source["id"]).json()
    world.db.add(
        DomainFeatureScope(
            domain_id=target.domain_id, business_logical_modelling_enabled=False
        )
    )
    world.db.commit()
    denied = imported(world, collection(world, "Paused").id, source["id"])
    assert denied.status_code == 403, denied.text
    assert denied.json()["detail"]["code"] == "DOMAIN_CONTRIBUTION_DISABLED"
    removal = world.client.delete(
        f"/business-terms/{local['id']}/reference",
        headers={"If-Match": f'"{local["row_version"]}"'},
    )
    assert removal.status_code == 403, removal.text


def test_concurrent_imports_keep_one_local_identity(
    migration_catalogue, catalogue_routing
):
    # Independent transactions race against one target Collection, not a shared test Session.
    isolated, _config = migration_catalogue
    with catalogue_routing(migration_catalogue):
        with Session(isolated, expire_on_commit=False) as db:
            actor = User(
                username="reference-importer",
                password="unused",
                email="references@example.test",
                role="admin",
            )
            db.add(actor)
            db.flush()
            domain = Domain(
                name="Reference race", description="", functional_owner_id=actor.id
            )
            db.add(domain)
            db.flush()
            source_collection = Glossary(
                name="Authority",
                description="",
                domain_id=domain.id,
                glossary_owner_id=actor.id,
                is_collection=True,
            )
            target = Glossary(
                name="Local",
                description="",
                domain_id=domain.id,
                glossary_owner_id=actor.id,
                is_collection=True,
            )
            db.add_all([source_collection, target])
            db.commit()
            source = service.create_term(
                db,
                BusinessTermCreate(
                    name="Shared Object",
                    definition="One meaning",
                    kind="business_object",
                    glossary_id=source_collection.id,
                    business_term_owner_id=actor.id,
                ),
                actor,
            )
            source_id, target_id, actor_id = source.id, target.id, actor.id
        ready = Barrier(2)

        def attempt(_index: int) -> int:
            with Session(isolated) as db:
                actor = db.get(User, actor_id)
                assert actor is not None
                ready.wait(timeout=10)
                try:
                    reference_service.create_reference(db, target_id, source_id, actor)
                except HTTPException as error:
                    return error.status_code
                return 201

        with ThreadPoolExecutor(max_workers=2) as authors:
            assert sorted(authors.map(attempt, range(2))) == [201, 409]
        with Session(isolated) as db:
            references = db.scalars(
                select(BusinessTerm).where(BusinessTerm.glossary_id == target_id)
            ).all()
            assert len(references) == 1
            assert references[0].referenced_business_concept_id == source_id
