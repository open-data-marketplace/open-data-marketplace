"""Verify the Marketplace seed against its own discovered application schema."""

import sys

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.assets.model import Asset
from app.business_terms.models.term import BusinessTerm
from app.core.database.session import engine
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.logical_data_models.model import (
    BusinessAttributeLogicalAttributeMapping,
    BusinessObjectLogicalEntityMapping,
    LogicalAttributeAssetMapping,
    LogicalDataModel,
    LogicalEntityAssetMapping,
    LogicalRelationship,
    LogicalRelationshipAttributePair,
)
from app.relationships.models.relationship import BusinessTermRelationship
from app.relationships.models.relationship_type import RelationshipType
from app.source_systems.model import SourceSystem
from scripts.seed_bootstrap import (
    bootstrap_administrator,
    bootstrap_source,
    scan_local_source,
)
from scripts.seed_marketplace_linkage import COLLECTION_NAME, MODEL_CODE, SUBJECTS, main
from tests.conftest import isolated_catalogue

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires dedicated PostgreSQL _test configuration",
)


def test_links_business_concepts_to_scanned_application_assets(
    catalogue_routing, capsys, monkeypatch
):
    # Bootstrap a custom Source System code against a fixture-owned migrated application schema.
    with (
        isolated_catalogue("marketplace_linkage") as catalogue,
        catalogue_routing(catalogue),
    ):
        admin = bootstrap_administrator()
        capsys.readouterr()
        source_id = bootstrap_source(admin, "marketplace_linkage_test")
        # Discover the entire migrated application catalogue before testing its business mappings.
        # This is a correctness test; its 154-table fixture exceeds two minutes on shared runners.
        scan_local_source(source_id, timeout=300)
        with Session(engine) as db, db.begin():
            domain = Domain(
                name="Information Technology",
                description="Governance of the technology landscape.",
                functional_owner_id=admin,
            )
            db.add(domain)
            db.flush()
            domain_id = domain.id

        # Keep the real scanner's identities and prove that reapplying the seed is additive.
        with Session(engine) as db:
            assets = set(
                db.scalars(select(Asset.id).where(Asset.source_system_id == source_id))
            )
        monkeypatch.setattr(
            sys,
            "argv",
            [
                "seed_marketplace_linkage",
                "--database-name",
                engine.url.database,
                "--source-system-code",
                "marketplace_linkage_test",
                "--confirm",
            ],
        )
        first_publication = None
        for _ in range(2):
            main()
            with Session(engine) as db:
                assert db.get_one(SourceSystem, source_id).data_domain_id == domain_id
                assert (
                    set(
                        db.scalars(
                            select(Asset.id).where(
                                Asset.source_system_id == source_id,
                                Asset.effective_domain_id == domain_id,
                            )
                        )
                    )
                    == assets
                )
                model = db.scalars(
                    select(LogicalDataModel).where(LogicalDataModel.code == MODEL_CODE)
                ).one()
                collection = db.scalars(
                    select(Glossary).where(Glossary.name == COLLECTION_NAME)
                ).one()
                assert model.data_domain_id == collection.domain_id == domain_id
                assert collection.is_collection and model.status == "published"

                publication = db.execute(
                    select(BusinessTerm.id, BusinessTerm.published_revision_id)
                    .where(BusinessTerm.glossary_id == collection.id)
                    .order_by(BusinessTerm.id)
                ).all()
                if first_publication is None:
                    first_publication = publication
                assert publication == first_publication

                # Each published term traverses both mapping levels to an IT-owned discovered Asset.
                for business, physical, business_endpoint, physical_endpoint, count in (
                    (
                        BusinessObjectLogicalEntityMapping,
                        LogicalEntityAssetMapping,
                        BusinessObjectLogicalEntityMapping.logical_entity_id,
                        LogicalEntityAssetMapping.logical_entity_id,
                        len(SUBJECTS),
                    ),
                    (
                        BusinessAttributeLogicalAttributeMapping,
                        LogicalAttributeAssetMapping,
                        BusinessAttributeLogicalAttributeMapping.logical_attribute_id,
                        LogicalAttributeAssetMapping.logical_attribute_id,
                        sum(1 + len(subject.attributes) for subject in SUBJECTS),
                    ),
                ):
                    ids = list(
                        db.scalars(
                            select(BusinessTerm.id)
                            .join(
                                business, BusinessTerm.id == business.business_term_id
                            )
                            .join(physical, business_endpoint == physical_endpoint)
                            .join(Asset, Asset.id == physical.asset_id)
                            .where(
                                BusinessTerm.glossary_id == collection.id,
                                BusinessTerm.published_revision_id.is_not(None),
                                business.status == "active",
                                physical.status == "active",
                                Asset.id.in_(assets),
                                Asset.origin == "discovered",
                            )
                        )
                    )
                    assert len(ids) == len(set(ids)) == count
                # Each Business Attribute is published as part of its parent Business Object.
                assert db.scalar(
                    select(func.count())
                    .select_from(BusinessTermRelationship)
                    .join(RelationshipType)
                    .where(
                        RelationshipType.glossary_id == collection.id,
                        RelationshipType.key == "part_of",
                        BusinessTermRelationship.state == "published",
                    )
                ) == sum(1 + len(subject.attributes) for subject in SUBJECTS)
                assert (
                    db.scalar(select(func.count()).select_from(LogicalRelationship))
                    == 11
                )
                assert (
                    db.scalar(
                        select(func.count()).select_from(
                            LogicalRelationshipAttributePair
                        )
                    )
                    == 11
                )
