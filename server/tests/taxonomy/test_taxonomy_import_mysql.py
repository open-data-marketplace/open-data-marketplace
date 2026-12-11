import json
from collections.abc import Generator
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

import pytest

from tests.mysql_test_data import clear_test_database

pytest.importorskip("rdflib")

from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import select

import app.relationships.service as relationship_service
from app.business_terms.models.revision import (
    BusinessTermRevision,
)
from app.business_terms.models.term import BusinessTerm
from app.core.database.session import SessionLocal, engine
from app.core.dependencies import get_current_user
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.main import app
from app.relationships.models.relationship import BusinessTermRelationship
from app.relationships.models.relationship_type import RelationshipType
from app.taxonomy.model import TaxonomySourceMapping
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL database whose name ends with _test",
)

client = TestClient(app)
VALID_TAXONOMY = b"""
@prefix ex: <https://example.test/> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
ex:Parent a owl:Class ; rdfs:label "Parent" ; rdfs:comment "Parent definition." .
ex:Child a owl:Class ; rdfs:label "Child" ; rdfs:subClassOf ex:Parent .
"""


@dataclass
class ImportWorld:
    owner: User
    other: User
    glossary_id: int
    other_glossary_id: int
    acting: list[User]


@pytest.fixture
def db(committed_catalogue) -> Generator:
    with SessionLocal() as session:
        yield session


@pytest.fixture
def import_world(db) -> Generator[ImportWorld, None, None]:
    clear_test_database(db.connection())
    owner = User(
        username="taxonomy-owner",
        password="hashed",
        email="owner@example.test",
        role="guest",
    )
    other = User(
        username="taxonomy-other",
        password="hashed",
        email="other@example.test",
        role="guest",
    )
    db.add_all([owner, other])
    db.commit()
    domain = Domain(name="Taxonomy", description="", functional_owner_id=owner.id)
    db.add(domain)
    db.commit()
    # Glossary ownership grants visibility; the assignment grants catalogue authoring.
    db.add(
        UserDomainResponsibility(
            user_id=owner.id, domain_id=domain.id, role="lead_data_steward"
        )
    )
    db.commit()
    glossaries = [
        Glossary(
            name=name,
            description="",
            domain_id=domain.id,
            glossary_owner_id=owner.id,
        )
        for name in ("Import target", "Other glossary")
    ]
    db.add_all(glossaries)
    db.commit()
    acting = [owner]
    app.dependency_overrides[get_current_user] = lambda: acting[0]
    try:
        yield ImportWorld(owner, other, glossaries[0].id, glossaries[1].id, acting)
    finally:
        app.dependency_overrides.clear()


def upload(content: bytes = VALID_TAXONOMY, filename: str = "taxonomy.ttl"):
    return {"file": (filename, content, "text/turtle")}


def preview_and_import(
    world: ImportWorld, content: bytes = VALID_TAXONOMY, options=None
):
    data = {"options": json.dumps(options or {})}
    preview = client.post(
        f"/glossaries/{world.glossary_id}/taxonomy-import/validate",
        files=upload(content),
        data=data,
    )
    assert preview.json()["success"], preview.text
    return client.post(
        f"/glossaries/{world.glossary_id}/taxonomy-import",
        files=upload(content),
        data={**data, "preview_token": preview.json()["preview_token"]},
    )


def test_validates_then_imports_as_draft_in_the_selected_glossary(
    import_world: ImportWorld, db
) -> None:
    preview = client.post(
        f"/glossaries/{import_world.glossary_id}/taxonomy-import/validate",
        files=upload(),
    )
    assert preview.status_code == 200, preview.text
    assert preview.json()["success"] is True
    assert preview.json()["classes_discovered"] == 2
    assert preview.json()["new_terms"] == 2
    assert preview.json()["relationships_to_create"] == 1
    assertion = preview.json()["preview"]["relationships"][0]
    assert assertion["subject_source_uri"] == "https://example.test/Child"
    assert (
        assertion["predicate_uri"] == "http://www.w3.org/2000/01/rdf-schema#subClassOf"
    )
    assert assertion["object_source_uri"] == "https://example.test/Parent"

    imported = client.post(
        f"/glossaries/{import_world.glossary_id}/taxonomy-import",
        files=upload(),
        data={"preview_token": preview.json()["preview_token"]},
    )
    assert imported.status_code == 200, imported.text
    assert imported.json()["terms_created"] == 2
    assert imported.json()["relationship_types_created"] == 1
    assert imported.json()["relationships_created"] == 1

    terms = list(
        db.scalars(
            select(BusinessTerm).where(
                BusinessTerm.glossary_id == import_world.glossary_id
            )
        )
    )
    assert {term.name for term in terms} == {"Parent", "Child"}
    assert all(term.status == "draft" for term in terms)
    assert all(term.published_revision_id is None for term in terms)
    assert all(term.working_revision_id is not None for term in terms)
    assert all(term.business_term_owner_id == import_world.owner.id for term in terms)
    assert (
        db.scalar(
            select(BusinessTerm).where(
                BusinessTerm.glossary_id == import_world.other_glossary_id
            )
        )
        is None
    )

    relationship = db.scalar(select(BusinessTermRelationship))
    assert relationship is not None
    assert relationship.state == "draft"
    assert relationship.pending_retirement is False
    assert relationship.owning_glossary_id == import_world.glossary_id
    assert relationship.introduced_revision_id is None
    relation_type = db.get(RelationshipType, relationship.relationship_type_id)
    assert relation_type is not None
    assert (relation_type.key, relation_type.hierarchical, relation_type.acyclic) == (
        "is_a",
        True,
        True,
    )


def test_rejects_hierarchy_cycles_before_creating_records(
    import_world: ImportWorld, db
) -> None:
    cycle = b"""
    @prefix ex: <https://example.test/> .
    @prefix owl: <http://www.w3.org/2002/07/owl#> .
    @prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
    ex:A a owl:Class ; rdfs:label "A" ; rdfs:subClassOf ex:B .
    ex:B a owl:Class ; rdfs:label "B" ; rdfs:subClassOf ex:A .
    """
    response = client.post(
        f"/glossaries/{import_world.glossary_id}/taxonomy-import/validate",
        files=upload(cycle),
    )

    assert response.status_code == 200
    assert response.json()["success"] is False
    assert any(
        "cycle" in issue["message"].lower() for issue in response.json()["errors"]
    )
    assert db.scalar(select(BusinessTerm.id)) is None
    assert db.scalar(select(RelationshipType.id)) is None


def test_rolls_back_created_types_and_terms_if_relationship_creation_fails(
    import_world: ImportWorld, db, monkeypatch
) -> None:
    def fail_relationship(*_args, **_kwargs):
        raise HTTPException(status_code=409, detail="relationship rejected")

    monkeypatch.setattr(relationship_service, "create_relationship", fail_relationship)
    response = preview_and_import(import_world)

    assert response.status_code == 409
    assert response.json()["success"] is False
    assert "rolled back" in response.json()["summary"].lower()
    assert db.scalar(select(BusinessTerm.id)) is None
    assert db.scalar(select(BusinessTermRevision.id)) is None
    assert db.scalar(select(RelationshipType.id)) is None
    assert db.scalar(select(BusinessTermRelationship.id)) is None
    assert db.scalar(select(TaxonomySourceMapping.id)) is None


def test_requires_glossary_owner_or_admin(import_world: ImportWorld) -> None:
    import_world.acting[0] = import_world.other
    response = client.post(
        f"/glossaries/{import_world.glossary_id}/taxonomy-import/validate",
        files=upload(),
    )
    assert response.status_code == 403


def test_rejects_non_turtle_extension(import_world: ImportWorld) -> None:
    response = client.post(
        f"/glossaries/{import_world.glossary_id}/taxonomy-import/validate",
        files=upload(filename="taxonomy.rdf"),
    )
    assert response.status_code == 200
    assert response.json()["success"] is False
    assert response.json()["errors"][0]["message"].startswith("Choose a Turtle file")


@pytest.mark.parametrize(
    "statements",
    [
        """
            ex:familyName a rdf:Property .
            ex:family_name a rdf:Property .
        """,
        "ex:Account rdfs:subClassOf owl:Thing .",
    ],
)
def test_accepts_foaf_style_collisions_and_universal_class(
    import_world: ImportWorld, db, statements: str
) -> None:
    content = f"""
    @prefix ex: <https://example.test/> .
    @prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .
    @prefix owl: <http://www.w3.org/2002/07/owl#> .
    @prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
    ex:Account a owl:Class ; rdfs:label "Account" .
    {statements}
    """.encode()
    response = preview_and_import(import_world, content)
    assert response.status_code == 200, response.text
    assert response.json()["terms_created"] == 1
    assert db.scalar(select(BusinessTermRelationship.id)) is None


FOAF_STYLE = (Path(__file__).parents[1] / "fixtures" / "foaf_style.ttl").read_bytes()
FOAF = (Path(__file__).parents[1] / "fixtures" / "foaf.ttl").read_bytes()
EXTERNAL_RESOURCE = "https://external.example/Resource"


@pytest.mark.parametrize("skip_archaic", [False, True])
def test_exact_foaf_import_plan_and_repeat_are_idempotent(
    import_world: ImportWorld, db, skip_archaic: bool
) -> None:
    options = {"skip_archaic_terms": skip_archaic}
    path = f"/glossaries/{import_world.glossary_id}/taxonomy-import"
    preview = client.post(
        path + "/validate",
        files=upload(FOAF, "foaf.ttl"),
        data={
            "options": json.dumps(options),
        },
    )
    assert preview.json()["success"], preview.text
    assert preview.json()["error_code"] is None
    assert preview.json()["preview"]["external_references"] == []
    if not skip_archaic:
        assert preview.json()["classes_discovered"] == 15
        assert len(preview.json()["preview"]["properties"]) == 62
    imported = preview_and_import(import_world, FOAF, options)
    assert imported.status_code == 200, imported.text
    assert (
        imported.json()["relationships_created"]
        == preview.json()["relationships_to_create"]
    )
    mappings = {
        row.source_uri: (
            row.id,
            row.term_id,
            row.relationship_type_id,
            row.property_key,
        )
        for row in db.scalars(select(TaxonomySourceMapping))
    }
    assert "http://www.w3.org/2002/07/owl#Thing" not in mappings
    family = db.scalar(
        select(TaxonomySourceMapping).where(
            TaxonomySourceMapping.source_uri == "http://xmlns.com/foaf/0.1/familyName",
        )
    )
    assert family.property_kind == "datatype"
    assert family.relationship_type_id is None
    if not skip_archaic:
        other_family = db.scalar(
            select(TaxonomySourceMapping).where(
                TaxonomySourceMapping.source_uri
                == "http://xmlns.com/foaf/0.1/family_name",
            )
        )
        assert family.property_key != other_family.property_key
        assert other_family.relationship_type_id is None
    again = preview_and_import(import_world, FOAF, options)
    assert again.status_code == 200, again.text
    assert again.json()["terms_created"] == 0
    assert again.json()["relationship_types_created"] == 0
    assert again.json()["relationships_created"] == 0
    db.rollback()
    assert mappings == {
        row.source_uri: (
            row.id,
            row.term_id,
            row.relationship_type_id,
            row.property_key,
        )
        for row in db.scalars(select(TaxonomySourceMapping))
    }
    assert all(
        term.status == "draft" and term.published_revision_id is None
        for term in db.scalars(select(BusinessTerm))
    )


@pytest.mark.parametrize("action", ["skip", "create-reference", "map"])
def test_external_class_requires_explicit_resolution_and_persists_schema(
    import_world: ImportWorld, db, action: str
) -> None:
    term = client.post(
        "/business-terms",
        json={
            "glossary_id": import_world.glossary_id,
            "name": "Resource",
            "definition": "Existing term must not be matched by its label.",
            "business_term_owner_id": import_world.owner.id,
        },
    )
    assert term.status_code == 201, term.text
    preview = client.post(
        f"/glossaries/{import_world.glossary_id}/taxonomy-import/validate",
        files=upload(FOAF_STYLE),
    ).json()
    assert preview["success"] is False
    assert preview["error_code"] == "mapping_conflict"
    assert len(preview["preview"]["external_references"]) == 1
    assert all(issue["category"] != "syntax" for issue in preview["errors"])
    assert any(
        issue["predicate"].endswith("#equivalentClass") for issue in preview["warnings"]
    )
    choice = {"source_uri": EXTERNAL_RESOURCE, "action": action}
    if action == "map":
        choice["term_id"] = term.json()["id"]
    options = {"references": [choice]}
    imported = preview_and_import(import_world, FOAF_STYLE, options)
    assert imported.status_code == 200, imported.text
    assert imported.json()["terms_created"] == (
        4 if action == "create-reference" else 3
    )
    assert imported.json()["relationships_created"] == (1 if action == "skip" else 2)
    mappings = list(db.scalars(select(TaxonomySourceMapping)))
    by_uri = {mapping.source_uri: mapping for mapping in mappings}
    family_name = by_uri["http://xmlns.com/foaf/0.1/familyName"]
    family_name_archaic = by_uri["http://xmlns.com/foaf/0.1/family_name"]
    assert family_name.property_kind == "datatype"
    assert family_name.relationship_type_id is None
    assert family_name.property_key != family_name_archaic.property_key
    assert family_name.domains == ["http://xmlns.com/foaf/0.1/Person"]
    assert family_name.ranges == ["http://www.w3.org/2001/XMLSchema#string"]
    assert "http://www.w3.org/2002/07/owl#Thing" not in by_uri
    assert "https://external.example/Person" not in by_uri
    if action != "skip":
        assert EXTERNAL_RESOURCE in by_uri
    before = {
        uri: (row.id, row.term_id, row.property_key) for uri, row in by_uri.items()
    }
    second = preview_and_import(import_world, FOAF_STYLE, options)
    assert second.status_code == 200, second.text
    assert second.json()["terms_created"] == 0
    assert second.json()["relationship_types_created"] == 0
    assert second.json()["relationships_created"] == 0
    db.expire_all()
    assert before == {
        row.source_uri: (row.id, row.term_id, row.property_key)
        for row in db.scalars(select(TaxonomySourceMapping))
    }


def test_repeat_import_preserves_source_identity_despite_changed_labels(
    import_world: ImportWorld, db
) -> None:
    initial = preview_and_import(import_world)
    assert initial.status_code == 200, initial.text
    renamed = VALID_TAXONOMY.replace(b'"Parent"', b'"Renamed parent"')
    again = preview_and_import(import_world, renamed)
    assert again.status_code == 200, again.text
    assert again.json()["terms_created"] == 0
    assert again.json()["relationships_created"] == 0
    assert {row.name for row in db.scalars(select(BusinessTerm))} == {"Parent", "Child"}


def test_same_labels_never_merge_terms_or_properties(
    import_world: ImportWorld, db
) -> None:
    content = b"""
        @prefix ex: <https://example.test/> .
        @prefix owl: <http://www.w3.org/2002/07/owl#> .
        @prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
        ex:A a owl:Class ; rdfs:label "Same" .
        ex:B a owl:Class ; rdfs:label "Same" .
        ex:familyName a owl:ObjectProperty ; rdfs:label "Same" .
        ex:family_name a owl:ObjectProperty ; rdfs:label "Same" .
        ex:A ex:familyName ex:B ; ex:family_name ex:B .
    """
    imported = preview_and_import(import_world, content)
    assert imported.status_code == 200, imported.text
    assert imported.json()["terms_created"] == 2
    assert imported.json()["relationship_types_created"] == 2
    assert imported.json()["relationships_created"] == 2
    keys = {row.key for row in db.scalars(select(RelationshipType))}
    assert len(keys) == 2
    second = preview_and_import(import_world, content)
    assert second.status_code == 200, second.text
    assert second.json()["relationships_created"] == 0


def test_import_requires_exact_resolved_preview(import_world: ImportWorld, db) -> None:
    path = f"/glossaries/{import_world.glossary_id}/taxonomy-import"
    missing = client.post(path, files=upload())
    assert missing.status_code == 422
    assert missing.json()["error_code"] == "preview_required"
    preview = client.post(path + "/validate", files=upload()).json()
    for content, options in [
        (VALID_TAXONOMY + b"\n# different content", {}),
        (VALID_TAXONOMY, {"skip_archaic_terms": True}),
    ]:
        changed = client.post(
            path,
            files=upload(content),
            data={
                "preview_token": preview["preview_token"],
                "options": json.dumps(options),
            },
        )
        assert changed.status_code == 422, changed.text
        assert changed.json()["error_code"] == "preview_required"
    assert db.scalar(select(BusinessTerm.id)) is None
    assert db.scalar(select(TaxonomySourceMapping.id)) is None


def test_syntax_errors_are_not_mapping_or_unsupported_errors(
    import_world: ImportWorld,
) -> None:
    result = client.post(
        f"/glossaries/{import_world.glossary_id}/taxonomy-import/validate",
        files=upload(b"not Turtle ["),
    ).json()
    assert result["error_code"] == "invalid_rdf"
    assert result["errors"][0]["category"] == "syntax"
    for issue in result["errors"]:
        assert all(
            issue[field]
            for field in ("subject", "predicate", "object", "source_uri", "resolution")
        )


def test_skip_archaic_option_and_saved_property_keys(
    import_world: ImportWorld, db
) -> None:
    options = {
        "skip_archaic_terms": True,
        "references": [
            {"source_uri": EXTERNAL_RESOURCE, "action": "skip"},
        ],
    }
    result = preview_and_import(import_world, FOAF_STYLE, options)
    assert result.status_code == 200, result.text
    saved = db.scalar(
        select(TaxonomySourceMapping).where(
            TaxonomySourceMapping.source_uri == "http://xmlns.com/foaf/0.1/familyName",
        )
    )
    assert saved is not None
    original_key = saved.property_key
    assert (
        db.scalar(
            select(TaxonomySourceMapping).where(
                TaxonomySourceMapping.source_uri
                == "http://xmlns.com/foaf/0.1/family_name",
            )
        )
        is None
    )
    result = preview_and_import(
        import_world,
        FOAF_STYLE,
        {
            "references": options["references"],
        },
    )
    assert result.status_code == 200, result.text
    db.refresh(saved)
    assert saved.property_key == original_key


def test_saved_reference_cannot_be_remapped_or_skipped(
    import_world: ImportWorld, db
) -> None:
    initial = preview_and_import(
        import_world,
        FOAF_STYLE,
        {
            "references": [
                {"source_uri": EXTERNAL_RESOURCE, "action": "create-reference"},
            ]
        },
    )
    assert initial.status_code == 200, initial.text
    original = db.scalar(
        select(TaxonomySourceMapping).where(
            TaxonomySourceMapping.source_uri == EXTERNAL_RESOURCE,
        )
    )
    assert original is not None
    original_term_id = original.term_id
    other_id = db.scalar(
        select(BusinessTerm.id).where(BusinessTerm.id != original_term_id)
    )
    for choice in [
        {"source_uri": EXTERNAL_RESOURCE, "action": "skip"},
        {"source_uri": EXTERNAL_RESOURCE, "action": "map", "term_id": other_id},
    ]:
        response = client.post(
            f"/glossaries/{import_world.glossary_id}/taxonomy-import/validate",
            files=upload(FOAF_STYLE),
            data={"options": json.dumps({"references": [choice]})},
        ).json()
        assert response["success"] is False
        assert any(
            "cannot be replaced" in issue["message"] for issue in response["errors"]
        )
    db.refresh(original)
    assert original.term_id == original_term_id


def test_property_classification_conflict_is_not_invalid_rdf(
    import_world: ImportWorld, db
) -> None:
    original = preview_and_import(
        import_world,
        FOAF_STYLE,
        {
            "references": [
                {"source_uri": EXTERNAL_RESOURCE, "action": "skip"},
            ]
        },
    )
    assert original.status_code == 200
    changed = FOAF_STYLE.replace(b"owl:DatatypeProperty", b"owl:ObjectProperty")
    preview = client.post(
        f"/glossaries/{import_world.glossary_id}/taxonomy-import/validate",
        files=upload(changed),
        data={
            "options": json.dumps(
                {"references": [{"source_uri": EXTERNAL_RESOURCE, "action": "skip"}]}
            )
        },
    ).json()
    assert preview["success"] is False
    assert preview["error_code"] == "mapping_conflict"
    issue = next(
        issue
        for issue in preview["errors"]
        if "classification conflicts" in issue["message"]
    )
    assert issue["category"] == "mapping"
    assert issue["source_uri"] == "http://xmlns.com/foaf/0.1/familyName"
    mapping = db.scalar(
        select(TaxonomySourceMapping).where(
            TaxonomySourceMapping.source_uri == issue["source_uri"],
        )
    )
    assert mapping.property_kind == "datatype"


def test_stale_preview_does_not_overwrite_changed_source_metadata(
    import_world: ImportWorld, db
) -> None:
    options = {"references": [{"source_uri": EXTERNAL_RESOURCE, "action": "skip"}]}
    assert preview_and_import(import_world, FOAF_STYLE, options).status_code == 200
    path = f"/glossaries/{import_world.glossary_id}/taxonomy-import"
    data = {"options": json.dumps(options)}
    preview = client.post(
        path + "/validate", files=upload(FOAF_STYLE), data=data
    ).json()
    mapping = db.scalar(
        select(TaxonomySourceMapping).where(
            TaxonomySourceMapping.source_uri == "http://xmlns.com/foaf/0.1/familyName",
        )
    )
    mapping.ranges = ["https://example.test/ChangedDatatype"]
    db.commit()
    result = client.post(
        path,
        files=upload(FOAF_STYLE),
        data={
            **data,
            "preview_token": preview["preview_token"],
        },
    )
    assert result.status_code == 422
    assert result.json()["error_code"] == "preview_required"
    db.refresh(mapping)
    assert mapping.ranges == ["https://example.test/ChangedDatatype"]


def test_explicit_external_target_mapping_can_cross_glossaries(
    import_world: ImportWorld, db
) -> None:
    # Explicit mappings require the source and destination owners to allow cross-glossary links.
    db.get_one(
        Glossary, import_world.glossary_id
    ).allow_outgoing_cross_glossary_relationships = True
    db.get_one(
        Glossary, import_world.other_glossary_id
    ).allow_incoming_cross_glossary_relationships = True
    db.commit()
    target = client.post(
        "/business-terms",
        json={
            "glossary_id": import_world.other_glossary_id,
            "name": "Remote resource",
            "definition": "Explicit external target.",
            "business_term_owner_id": import_world.owner.id,
        },
    )
    assert target.status_code == 201
    options = {
        "references": [
            {
                "source_uri": EXTERNAL_RESOURCE,
                "action": "map",
                "term_id": target.json()["id"],
            }
        ]
    }
    imported = preview_and_import(import_world, FOAF_STYLE, options)
    assert imported.status_code == 200, imported.text
    edge = db.scalar(
        select(BusinessTermRelationship).where(
            BusinessTermRelationship.object_term_id == target.json()["id"],
        )
    )
    assert edge is not None
    assert edge.owning_glossary_id == import_world.glossary_id
    assert preview_and_import(import_world, FOAF_STYLE, options).status_code == 200


def test_private_labelled_external_mapping_is_readable_without_modifying_target(
    import_world: ImportWorld, db
) -> None:
    foreign = db.get(Glossary, import_world.other_glossary_id)
    foreign.glossary_owner_id = import_world.other.id
    foreign.status = "private"
    target = BusinessTerm(
        glossary_id=foreign.id,
        name="Secret label",
        definition="Hidden",
        business_term_owner_id=import_world.other.id,
    )
    db.add(target)
    db.commit()
    result = client.post(
        f"/glossaries/{import_world.glossary_id}/taxonomy-import/validate",
        files=upload(FOAF_STYLE),
        data={
            "options": json.dumps(
                {
                    "references": [
                        {
                            "source_uri": EXTERNAL_RESOURCE,
                            "action": "map",
                            "term_id": target.id,
                        }
                    ]
                }
            )
        },
    )
    # Existing catalogue targets can be referenced across labels; previewing does not edit them.
    assert result.json()["success"] is True
    db.refresh(target)
    assert target.name == "Secret label" and target.definition == "Hidden"


def test_existing_unmapped_property_key_is_not_semantic_identity(
    import_world: ImportWorld, db
) -> None:
    existing = client.post(
        f"/glossaries/{import_world.glossary_id}/relationship-types",
        json={
            "key": "family_name",
            "label": "family name",
            "description": "Unrelated local predicate.",
        },
    )
    assert existing.status_code == 201
    content = b"""
        @prefix ex: <https://example.test/> .
        @prefix owl: <http://www.w3.org/2002/07/owl#> .
        ex:A a owl:Class .
        ex:familyName a owl:ObjectProperty .
    """
    first = preview_and_import(import_world, content)
    assert first.status_code == 200, first.text
    assert first.json()["relationship_types_created"] == 1
    mapping = db.scalar(
        select(TaxonomySourceMapping).where(
            TaxonomySourceMapping.source_uri == "https://example.test/familyName",
        )
    )
    assert mapping.relationship_type_id != existing.json()["id"]
    assert mapping.property_key != "family_name"
    second = preview_and_import(import_world, content)
    assert second.status_code == 200, second.text
    assert second.json()["relationship_types_created"] == 0


@pytest.mark.parametrize(
    ("key", "canonical_uri", "predicate"),
    [
        ("is_a", "http://www.w3.org/2000/01/rdf-schema#subClassOf", "rdfs:subClassOf"),
        ("broader", "http://www.w3.org/2004/02/skos/core#broader", "skos:narrower"),
    ],
)
def test_builtin_key_does_not_merge_a_different_saved_source_iri(
    import_world: ImportWorld, db, key: str, canonical_uri: str, predicate: str
) -> None:
    unrelated = client.post(
        f"/glossaries/{import_world.glossary_id}/relationship-types",
        json={
            "key": key,
            "label": "Local unrelated predicate",
            "description": "Not a built-in predicate.",
            "hierarchical": True,
            "acyclic": True,
        },
    )
    assert unrelated.status_code == 201
    uri = "https://example.test/unrelated"
    db.add(
        TaxonomySourceMapping(
            glossary_id=import_world.glossary_id,
            source_uri=uri,
            source_hash=sha256(uri.encode()).hexdigest(),
            property_key=key,
            property_kind="object",
            relationship_type_id=unrelated.json()["id"],
            domains=[],
            ranges=[],
        )
    )
    db.commit()
    content = (
        b"@prefix skos: <http://www.w3.org/2004/02/skos/core#> .\n"
        + VALID_TAXONOMY.replace(
            b"rdfs:subClassOf",
            predicate.encode(),
        )
    )
    imported = preview_and_import(import_world, content)
    assert imported.status_code == 200, imported.text
    mapping = db.scalar(
        select(TaxonomySourceMapping).where(
            TaxonomySourceMapping.source_uri == canonical_uri,
        )
    )
    assert mapping.property_key != key
    assert mapping.relationship_type_id != unrelated.json()["id"]
    again = preview_and_import(import_world, content)
    assert again.status_code == 200, again.text
    assert again.json()["relationship_types_created"] == 0


def test_reimport_preserves_pending_and_completed_reviewed_retirements(
    import_world: ImportWorld, db
) -> None:
    assert preview_and_import(import_world).status_code == 200
    edge = db.scalar(select(BusinessTermRelationship))
    assert edge is not None

    def publish_subject():
        term = client.get(f"/business-terms/{edge.subject_term_id}")
        published = client.post(
            f"/business-terms/{edge.subject_term_id}/working/publish",
            json={"revision_id": term.json()["working_revision_id"]},
            headers={"If-Match": term.headers["ETag"]},
        )
        assert published.status_code == 200, published.text

    publish_subject()
    path = f"/business-terms/{edge.subject_term_id}/relationships/{edge.id}"
    current = client.get(path)
    retired = client.post(
        path + "/retire", headers={"If-Match": current.headers["ETag"]}
    )
    assert retired.status_code == 200
    assert retired.json()["pending_retirement"] is True
    pending_import = preview_and_import(import_world)
    assert pending_import.status_code == 200
    assert pending_import.json()["relationships_created"] == 0
    assert client.get(path).json()["pending_retirement"] is True
    db.rollback()
    db.refresh(edge)
    assert edge.pending_retirement is True
    publish_subject()
    db.rollback()
    db.refresh(edge)
    assert edge.state == "retired"
    completed_import = preview_and_import(import_world)
    assert completed_import.status_code == 200, completed_import.text
    assert completed_import.json()["relationships_created"] == 0
    assert any(
        "Previously retired" in issue["message"]
        for issue in completed_import.json()["warnings"]
    )
    kind = client.get(
        f"/glossaries/{import_world.glossary_id}/relationship-types/{edge.relationship_type_id}",
    )
    retired_kind = client.post(
        f"/glossaries/{import_world.glossary_id}/relationship-types/{edge.relationship_type_id}/retire",
        headers={"If-Match": kind.headers["ETag"]},
    )
    assert retired_kind.status_code == 200
    assert preview_and_import(import_world).status_code == 200


def test_acyclic_import_inspects_each_adjacency_once(
    import_world: ImportWorld, monkeypatch
):
    # A small ordinary hierarchy must be validated in bounded graph work, regardless of how many paths share a node.
    from collections import defaultdict

    from app.taxonomy import validator

    iterations = []

    class CountedEdges(list):
        # Count graph visits rather than relying on machine-dependent wall-clock timing.
        def __iter__(self):
            self.visits = getattr(self, "visits", 0) + 1
            iterations.append(self.visits)
            return super().__iter__()

    class ObservedGraph(defaultdict):
        # Preserve normal parser behavior while observing adjacency lists allocated by validation.
        def __missing__(self, key):
            if self.default_factory is list:
                self[key] = value = CountedEdges()
                return value
            return super().__missing__(key)

    monkeypatch.setattr(validator, "defaultdict", ObservedGraph)
    content = "@prefix ex: <https://example.test/> . @prefix owl: <http://www.w3.org/2002/07/owl#> . @prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .\n"
    for number in range(6):
        content += f'ex:N{number} a owl:Class ; rdfs:label "N{number}" .\n'
        for parent in range(number):
            content += f"ex:N{number} rdfs:subClassOf ex:N{parent} .\n"
    response = client.post(
        f"/glossaries/{import_world.glossary_id}/taxonomy-import/validate",
        files=upload(content.encode()),
    )
    assert response.status_code == 200 and response.json()["success"], response.text
    assert iterations and max(iterations) <= 2
