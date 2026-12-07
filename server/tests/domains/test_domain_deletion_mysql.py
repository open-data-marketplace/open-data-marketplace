"""Domain deletion with real MySQL constraints and rollback-isolated fixtures."""

from collections.abc import Generator
from dataclasses import dataclass
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.activity.model import MarketplaceActivity
from app.assets.model import Asset, AssetType
from app.business_terms.models.revision import (
    BusinessTermRevision,
    BusinessTermRevisionProperty,
)
from app.business_terms.models.term import BusinessTerm
from app.core.database.base import Base
from app.core.database.session import engine, get_db
from app.core.dependencies import get_current_user
from app.data_products.model import (
    DataProduct,
    DataProductAsset,
    DataProductBusinessTerm,
    DataProductUseCase,
)
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.main import app
from app.relationships.models.relationship import BusinessTermRelationship
from app.relationships.models.relationship_type import RelationshipType
from app.taxonomy.model import TaxonomySourceMapping
from app.use_cases.model import UseCase, UseCaseBusinessTerm
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL database whose name ends with _test",
)

client = TestClient(app)


@dataclass
class World:
    db: Session
    root_id: int
    owner: User
    users: list[User]
    removed: dict[type[Base], list[int]]
    preserved: dict[type[Base], list[int]]
    external_glossary_id: int
    external_domain_id: int


@pytest.fixture
def world() -> Generator[World, None, None]:
    with (
        engine.connect() as connection,
        connection.begin() as transaction,
        Session(
            bind=connection,
            join_transaction_mode="create_savepoint",
            expire_on_commit=False,
        ) as db,
    ):
        removed: dict[type[Base], list[int]] = {}
        preserved: dict[type[Base], list[int]] = {}

        def add(record, *, keep: bool = False):
            db.add(record)
            db.flush()
            target = preserved if keep else removed
            target.setdefault(type(record), []).append(record.id)
            return record

        prefix = uuid4().hex
        users = [
            add(
                User(
                    username=f"{prefix}-{index}",
                    password="unused-test-password",
                    email=f"{index}@example.com",
                    role="guest",
                ),
                keep=True,
            )
            for index in range(4)
        ]
        domains = []
        for index in range(4):
            domains.append(
                add(
                    Domain(
                        name=f"Domain {index}",
                        description="",
                        functional_owner_id=users[index].id,
                        parent_domain_id=(
                            domains[index - 1].id if index in (1, 2) else None
                        ),
                    ),
                    keep=index == 3,
                )
            )
            add(
                UserDomainResponsibility(
                    domain_id=domains[index].id,
                    user_id=users[index].id,
                    role="data_domain_owner",
                    created_by_user_id=users[index].id,
                ),
                keep=index == 3,
            )

        glossaries = []
        terms = []
        revisions = []
        types = []
        products = []
        use_cases = []
        for index, domain in enumerate(domains):
            keep = index == 3
            glossary = add(
                Glossary(
                    name=f"Glossary {index}",
                    description="",
                    domain_id=domain.id,
                    glossary_owner_id=users[index].id,
                    glossary_parent_id=glossaries[0].id if index else None,
                ),
                keep=keep,
            )
            glossaries.append(glossary)
            term = add(
                BusinessTerm(
                    name=f"Term {index}",
                    definition="",
                    glossary_id=glossary.id,
                    business_term_owner_id=users[index].id,
                ),
                keep=keep,
            )
            terms.append(term)
            parent_id = None
            for number, state in enumerate(
                ("superseded", "published", "draft"), start=1
            ):
                revision = add(
                    BusinessTermRevision(
                        business_term_id=term.id,
                        revision_number=number,
                        parent_revision_id=parent_id,
                        name=term.name,
                        definition="Snapshot",
                        state=state,
                        created_by_id=users[index].id,
                    ),
                    keep=keep,
                )
                add(
                    BusinessTermRevisionProperty(
                        revision_id=revision.id,
                        ordinal=0,
                        name="property",
                        value="value",
                    ),
                    keep=keep,
                )
                if state == "published":
                    term.published_revision_id = revision.id
                parent_id = revision.id
            term.working_revision_id = revision.id
            revisions.append(revision)
            relationship_type = add(
                RelationshipType(
                    glossary_id=glossary.id,
                    key="related_to",
                    label="Related to",
                    created_by_id=users[index].id,
                    updated_by_id=users[index].id,
                ),
                keep=keep,
            )
            types.append(relationship_type)
            add(
                TaxonomySourceMapping(
                    glossary_id=glossary.id,
                    source_uri=f"urn:term:{index}",
                    source_hash=f"{index:064x}",
                    term_id=term.id,
                    relationship_type_id=relationship_type.id,
                ),
                keep=keep,
            )
            product = add(
                DataProduct(
                    name=f"Product {index}",
                    definition="",
                    type="subject-oriented",
                    update_frequency="daily",
                    data_product_owner_id=users[index].id,
                    domain_id=domain.id,
                    certification_status=False,
                ),
                keep=keep,
            )
            products.append(product)
            use_case = add(
                UseCase(
                    name=f"Use case {index}",
                    description="",
                    business_objective="",
                    type="offensive",
                    use_case_owner_id=users[index].id,
                    domain_id=domain.id,
                ),
                keep=keep,
            )
            use_cases.append(use_case)
            add(
                DataProductUseCase(data_product_id=product.id, use_case_id=use_case.id),
                keep=keep,
            )
            add(
                UseCaseBusinessTerm(use_case_id=use_case.id, business_term_id=term.id),
                keep=keep,
            )
            if keep:
                add(
                    UseCaseBusinessTerm(
                        use_case_id=use_case.id,
                        business_term_id=terms[0].id,
                    )
                )
            add(
                UserDomainResponsibility(
                    domain_id=domain.id,
                    user_id=users[(index + 1) % len(users)].id,
                    role="steward",
                    created_by_user_id=users[index].id,
                ),
                keep=keep,
            )
            for entity_type, entity in (
                ("domain", domain),
                ("glossary", glossary),
                ("business_term", term),
                ("data_product", product),
                ("use_case", use_case),
            ):
                add(
                    MarketplaceActivity(
                        user_id=users[index].id,
                        entity_type=entity_type,
                        entity_id=entity.id,
                    ),
                    keep=keep,
                )

        for subject, target, state in (
            (0, 3, "draft"),
            (3, 0, "published"),
            (3, 1, "retired"),
            (3, 3, "draft"),
        ):
            add(
                BusinessTermRelationship(
                    subject_term_id=terms[subject].id,
                    object_term_id=terms[target].id,
                    owning_glossary_id=glossaries[subject].id,
                    relationship_type_id=types[subject].id,
                    state=state,
                    introduced_revision_id=revisions[subject].id,
                    created_by_id=users[subject].id,
                    updated_by_id=users[subject].id,
                ),
                keep=subject == target == 3,
            )
        for product_index, term_index in ((0, 3), (3, 0), (3, 3)):
            add(
                DataProductBusinessTerm(
                    data_product_id=products[product_index].id,
                    business_term_id=terms[term_index].id,
                    introduced_revision_id=revisions[term_index].id,
                    created_by_user_id=users[0].id,
                    updated_by_user_id=users[0].id,
                ),
                keep=product_index == term_index == 3,
            )
        for product_index, case_index in ((0, 3), (3, 0)):
            add(
                DataProductUseCase(
                    data_product_id=products[product_index].id,
                    use_case_id=use_cases[case_index].id,
                )
            )
        asset_type = add(AssetType(code=prefix, name="Test type"), keep=True)
        asset = add(
            Asset(asset_type_id=asset_type.id, name="Preserved asset"),
            keep=True,
        )
        add(DataProductAsset(data_product_id=products[0].id, asset_id=asset.id))
        # A mapping owned elsewhere must not retain deleted term/type IDs.
        add(
            TaxonomySourceMapping(
                glossary_id=glossaries[3].id,
                source_uri="urn:external",
                source_hash="f" * 64,
                term_id=terms[0].id,
                relationship_type_id=types[0].id,
            )
        )
        db.commit()
        app.dependency_overrides[get_db] = lambda: db
        app.dependency_overrides[get_current_user] = lambda: users[0]
        try:
            yield World(
                db,
                domains[0].id,
                users[0],
                users,
                removed,
                preserved,
                glossaries[3].id,
                domains[3].id,
            )
        finally:
            app.dependency_overrides.clear()
            db.close()
            transaction.rollback()


def assert_records(db: Session, records: dict[type[Base], list[int]], *, exist: bool):
    for model, identifiers in records.items():
        actual = set(
            db.scalars(
                select(model.__table__.c.id).where(
                    model.__table__.c.id.in_(identifiers)
                )
            )
        )
        assert actual == (set(identifiers) if exist else set()), model.__tablename__


@pytest.mark.parametrize("role", ["guest", "admin"])
def test_deleting_domain_removes_tree_and_preserves_external_records(world, role):
    world.owner.role = role
    response = client.delete(f"/domains/{world.root_id}")
    assert response.status_code == 204, response.text
    assert response.content == b""
    assert_records(world.db, world.removed, exist=False)
    assert_records(world.db, world.preserved, exist=True)
    world.db.expire_all()
    surviving_responsibilities = set(
        world.db.execute(
            select(
                UserDomainResponsibility.user_id,
                UserDomainResponsibility.domain_id,
            ).where(UserDomainResponsibility.domain_id == world.external_domain_id)
        ).all()
    )
    assert surviving_responsibilities == {
        (world.users[0].id, world.external_domain_id),
        (world.users[3].id, world.external_domain_id),
    }
    assert world.db.get(Glossary, world.external_glossary_id).glossary_parent_id is None
    assert client.delete(f"/domains/{world.root_id}").status_code == 404


def test_domain_deletion_rolls_back_all_cleanup_on_commit_failure(world, monkeypatch):
    def fail_commit():
        raise IntegrityError("delete", {}, Exception("private details"))

    monkeypatch.setattr(world.db, "commit", fail_commit)
    response = client.delete(f"/domains/{world.root_id}")
    assert response.status_code == 409
    assert response.json()["detail"] == "Domain could not be deleted"
    assert_records(world.db, world.removed, exist=True)
    assert_records(world.db, world.preserved, exist=True)
    world.db.expire_all()
    # A failed deletion preserves the owner's current domain responsibility association.
    assert (
        world.db.scalar(
            select(UserDomainResponsibility.id).where(
                UserDomainResponsibility.user_id == world.users[0].id,
                UserDomainResponsibility.domain_id == world.root_id,
                UserDomainResponsibility.role == "data_domain_owner",
            )
        )
        is not None
    )
    assert (
        world.db.get(Glossary, world.external_glossary_id).glossary_parent_id
        == world.removed[Glossary][0]
    )


def test_domain_deletion_handles_a_legacy_hierarchy_cycle(world):
    root = world.db.get(Domain, world.root_id)
    root.parent_domain_id = world.removed[Domain][-1]
    world.db.commit()

    response = client.delete(f"/domains/{world.root_id}")

    assert response.status_code == 204, response.text
    assert_records(world.db, world.removed, exist=False)
    assert_records(world.db, world.preserved, exist=True)


def test_deleting_an_empty_child_domain_preserves_its_parent(world):
    empty = Domain(
        name="Empty child",
        description="",
        functional_owner_id=world.owner.id,
        parent_domain_id=world.root_id,
    )
    world.db.add(empty)
    world.db.commit()
    empty_id = empty.id

    response = client.delete(f"/domains/{empty_id}")

    assert response.status_code == 204, response.text
    assert world.db.get(Domain, empty_id) is None
    assert_records(world.db, world.removed, exist=True)
    assert_records(world.db, world.preserved, exist=True)
