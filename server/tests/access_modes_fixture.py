"""Disposable MySQL records shared by access-mode API tests and browser validation."""

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.assets.model import Asset, AssetRelationship, AssetRelationshipType, AssetType
from app.business_terms.models.revision import BusinessTermRevision
from app.business_terms.models.term import BusinessTerm
from app.classifications.model import Classification, ClassificationAssignment
from app.core.security import hash_password
from app.critical_data_elements.enums import CDEStatus, Criticality
from app.critical_data_elements.model import CriticalDataElement
from app.data_products.model import DataProduct, DataProductAsset
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.relationships.models.relationship import BusinessTermRelationship
from app.relationships.models.relationship_type import RelationshipType
from app.source_systems.model import SourceSystem
from app.tags.models import Tag, TagAssignment
from app.users.model import User
from tests.publication_fixture import publish_fixture

PASSWORD = "Fixture-Password9!"


def build_access_records(db: Session) -> dict[str, int | str]:
    # Callers must enforce an isolated *_test database; these identities are never demo/production seeds.
    assert (db.get_bind().engine.url.database or "").endswith("_test")
    suffix = uuid4().hex[:12]
    user = User(
        username=f"access-{suffix}",
        firstname="Access",
        lastname="Visitor",
        email=f"access-{suffix}@example.test",
        password=hash_password(PASSWORD),
        role="guest",
    )
    db.add(user)
    db.flush()
    domain = Domain(
        name="Public discovery context",
        description="Customer portfolios and shared business context.",
        functional_owner_id=user.id,
    )
    db.add(domain)
    db.flush()
    glossary = Glossary(
        name="Public knowledge glossary",
        description="Approved vocabulary for public discovery.",
        domain_id=domain.id,
        glossary_owner_id=user.id,
        status="public",
    )
    private = Glossary(
        name="HIDDEN_PRIVATE_GLOSSARY",
        description="HIDDEN_PRIVATE_DESCRIPTION",
        domain_id=domain.id,
        glossary_owner_id=user.id,
        status="private",
    )
    db.add_all([glossary, private])
    db.flush()
    terms = []
    for owner, name in [
        (glossary, "Customer profile"),
        (glossary, "Customer insight"),
        (private, "HIDDEN_PRIVATE_TERM"),
    ]:
        term = BusinessTerm(
            name=name,
            definition="Published meaning",
            glossary_id=owner.id,
            business_term_owner_id=user.id,
            status="published",
        )
        db.add(term)
        db.flush()
        revision = BusinessTermRevision(
            business_term_id=term.id,
            revision_number=1,
            name=name,
            definition="Public meaning and shared understanding.",
            state="published",
            created_by_id=user.id,
            published_by_id=user.id,
            published_at=datetime.now(UTC).replace(tzinfo=None),
        )
        db.add(revision)
        db.flush()
        term.published_revision_id = revision.id
        terms.append(term)
    draft = BusinessTerm(
        name="HIDDEN_DRAFT_TERM",
        definition="HIDDEN_DRAFT_DEFINITION",
        glossary_id=glossary.id,
        business_term_owner_id=user.id,
    )
    db.add(draft)
    db.flush()
    working = BusinessTermRevision(
        business_term_id=terms[0].id,
        revision_number=2,
        name="HIDDEN_WORKING_NAME",
        definition="HIDDEN_WORKING_DEFINITION",
        state="draft",
        created_by_id=user.id,
    )
    db.add(working)
    db.flush()
    terms[0].working_revision_id = working.id
    terms[0].name = "HIDDEN_WORKING_NAME"
    terms[0].definition = "HIDDEN_WORKING_DEFINITION"
    products = []
    for name, _state in [
        ("Public customer data product", "published"),
        ("HIDDEN_INTERNAL_PRODUCT", "published"),
        ("HIDDEN_DRAFT_PRODUCT", "design"),
        ("HIDDEN_UNCLASSIFIED_PRODUCT", "published"),
    ]:
        row = DataProduct(
            name=name,
            definition="Approved customer insight metadata.",
            type="subject-oriented",
            update_frequency="daily",
            data_product_owner_id=user.id,
            domain_id=domain.id,
            certification_status=False,
            status="design",
        )
        db.add(row)
        products.append(row)
    db.flush()
    table_type = db.scalar(select(AssetType).where(AssetType.code == "table"))
    assert table_type
    flow_type = db.scalar(
        select(AssetRelationshipType).where(AssetRelationshipType.code == "data_flow")
    )
    assert flow_type
    # Public-read fixtures still satisfy the same governed publication boundary as private Products.
    source = SourceSystem(
        code=f"access-fixture-{suffix}",
        name=f"Access catalogue source {suffix}",
        source_type="mysql",
        data_domain_id=domain.id,
    )
    db.add(source)
    db.flush()
    asset = Asset(
        name="Public customer table",
        asset_type_id=table_type.id,
        source_system_id=source.id,
        status="active",
        origin="manual",
        external_qualified_name=f"HIDDEN_CONNECTOR_PATH_{suffix}",
        metadata_json={
            "secret": "HIDDEN_METADATA",
            "primary_key": None,
            "foreign_keys": [],
            "indexes": [],
            "constraints": [],
        },
    )
    hidden_asset = Asset(
        name="HIDDEN_INTERNAL_TABLE",
        asset_type_id=table_type.id,
        source_system_id=source.id,
        status="active",
        origin="manual",
        external_qualified_name=f"HIDDEN_INTERNAL_TABLE_{suffix}",
        metadata_json={
            "primary_key": None,
            "foreign_keys": [],
            "indexes": [],
            "constraints": [],
        },
    )
    db.add_all([asset, hidden_asset])
    db.flush()
    db.add_all(
        [
            DataProductAsset(data_product_id=products[0].id, asset_id=asset.id),
            DataProductAsset(data_product_id=products[0].id, asset_id=hidden_asset.id),
            AssetRelationship(
                relationship_type_id=flow_type.id,
                source_asset_id=asset.id,
                target_asset_id=hidden_asset.id,
            ),
        ]
    )
    db.flush()
    for product in (products[0], products[1], products[3]):
        publish_fixture(db, product)
    public_level = db.scalar(
        select(Classification).where(Classification.code == "PUBLIC")
    )
    internal_level = db.scalar(
        select(Classification).where(Classification.code == "INTERNAL")
    )
    assert public_level and internal_level
    # Approval and classification are separate gates for governance designations and reusable labels.
    cde = CriticalDataElement(
        business_term_id=terms[0].id,
        criticality=Criticality.HIGH,
        justification="Approved public customer meaning",
        status=CDEStatus.APPROVED,
        approved_by=user.id,
        approved_at=datetime.now(UTC).replace(tzinfo=None),
        created_by=user.id,
    )
    hidden_cde = CriticalDataElement(
        business_term_id=terms[1].id,
        criticality=Criticality.HIGH,
        justification="HIDDEN_PROPOSED_DESIGNATION",
        status=CDEStatus.PROPOSED,
        created_by=user.id,
    )
    tag = Tag(name=f"Public discovery {suffix}", slug=f"public-discovery-{suffix}")
    hidden_tag = Tag(name=f"HIDDEN_LABEL_{suffix}", slug=f"hidden-label-{suffix}")
    db.add_all([cde, hidden_cde, tag, hidden_tag])
    db.flush()
    db.add_all(
        [
            TagAssignment(
                tag_id=t.id,
                entity_type="data_product",
                entity_id=products[0].id if t is tag else products[1].id,
                assigned_by=user.id,
            )
            for t in [tag, hidden_tag]
        ]
    )
    for kind, identity, level in [
        ("CRITICAL_DATA_ELEMENT", cde.id, public_level.id),
        ("CRITICAL_DATA_ELEMENT", hidden_cde.id, public_level.id),
        ("TAG", tag.id, public_level.id),
        ("TAG", hidden_tag.id, internal_level.id),
        ("DATA_PRODUCT", products[0].id, public_level.id),
        ("DATA_PRODUCT", products[1].id, internal_level.id),
        ("DATA_PRODUCT", products[2].id, public_level.id),
        ("DATA_ASSET", asset.id, public_level.id),
        ("DATA_ASSET", hidden_asset.id, internal_level.id),
    ]:
        db.add(
            ClassificationAssignment(
                target_type=kind,
                target_id=identity,
                classification_id=level,
                created_by=user.id,
            )
        )
    relation_type = RelationshipType(
        glossary_id=glossary.id,
        key="relates",
        label="Relates to",
        description="Public relationship",
        state="active",
        created_by_id=user.id,
        updated_by_id=user.id,
    )
    db.add(relation_type)
    db.flush()
    for target in terms[1:]:
        db.add(
            BusinessTermRelationship(
                subject_term_id=terms[0].id,
                object_term_id=target.id,
                relationship_type_id=relation_type.id,
                owning_glossary_id=glossary.id,
                state="published",
                created_by_id=user.id,
                updated_by_id=user.id,
            )
        )
    db.flush()
    return {
        "user": user.id,
        "username": user.username,
        "domain": domain.id,
        "glossary": glossary.id,
        "private_glossary": private.id,
        "term": terms[0].id,
        "neighbor": terms[1].id,
        "private_term": terms[2].id,
        "draft_term": draft.id,
        "product": products[0].id,
        "internal_product": products[1].id,
        "draft_product": products[2].id,
        "unclassified_product": products[3].id,
        "cde": cde.id,
        "hidden_cde": hidden_cde.id,
        "tag": tag.id,
        "hidden_tag": hidden_tag.id,
        "asset": asset.id,
        "hidden_asset": hidden_asset.id,
    }


if __name__ == "__main__":
    # An explicit isolated database is mandatory before preparing repeatable real-browser journeys.
    import json

    from app.core.database import model_registry  # noqa: F401
    from app.core.database.session import SessionLocal

    with SessionLocal() as session:
        identities = build_access_records(session)
        session.commit()
    print(json.dumps(identities))
