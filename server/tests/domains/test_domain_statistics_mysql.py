"""Verify inventory aggregation and canonical domain attribution on isolated PostgreSQL."""

from datetime import date
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.business_terms.models.term import BusinessTerm
from app.core.database import model_registry  # noqa: F401
from app.core.database.session import SessionLocal, engine
from app.data_products.model import DataProduct
from app.data_use_contracts.models.contract import DataUseContract
from app.data_use_contracts.models.data_product import DataUseContractDataProduct
from app.domains.model import Domain
from app.domains.statistics import read_domain_editor_counts, read_domain_statistics
from app.glossaries.model import Glossary
from app.use_cases.model import UseCase, UseCaseActivity
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires migrated isolated PostgreSQL database ending in _test",
)


def test_domain_inventory_counts_deduplicate_and_do_not_roll_up_children():
    # All fixtures stay in one rolled-back transaction; no database reset or committed data changes.
    with SessionLocal() as db:
        before = read_domain_statistics(db, User(id=0, role="admin"))
        owner = User(
            username=f"stats-{uuid4().hex}", password="unused", email="", role="admin"
        )
        steward = User(
            username=f"stats-{uuid4().hex}", password="unused", email="", role="guest"
        )
        unassigned = User(
            username=f"stats-{uuid4().hex}", password="unused", email="", role="guest"
        )
        db.add_all([owner, steward, unassigned])
        db.flush()
        parent = Domain(
            name="Statistics parent", description="", functional_owner_id=owner.id
        )
        db.add(parent)
        db.flush()
        child = Domain(
            name="Statistics child",
            description="",
            functional_owner_id=owner.id,
            parent_domain_id=parent.id,
        )
        empty = Domain(
            name="Statistics empty", description="", functional_owner_id=owner.id
        )
        db.add_all([child, empty])
        db.flush()
        for user, role in [
            (owner, "data_domain_owner"),
            (steward, "steward"),
            (steward, "lead_data_steward"),
        ]:
            # Multiple responsibilities and the canonical owner still count as two people.
            db.add(
                UserDomainResponsibility(user_id=user.id, domain_id=child.id, role=role)
            )
        product = DataProduct(
            name="Product",
            definition="",
            type="subject-oriented",
            update_frequency="daily",
            data_product_owner_id=owner.id,
            domain_id=parent.id,
            certification_status=False,
            status="retired",
        )
        use_case = UseCase(
            name="Case",
            description="",
            business_objective="",
            type="offensive",
            use_case_owner_id=owner.id,
            domain_id=child.id,
            status="retired",
        )
        glossary = Glossary(
            name="Private inventory",
            description="",
            domain_id=child.id,
            glossary_owner_id=owner.id,
            status="private",
        )
        db.add_all([product, use_case, glossary])
        db.flush()
        for current, archived, status in [
            (True, False, "draft"),
            (True, True, "published"),
            (False, False, "published"),
        ]:
            # Current identities include archived/draft concepts, while legacy revision copies do not.
            db.add(
                BusinessTerm(
                    glossary_id=glossary.id,
                    business_term_owner_id=owner.id,
                    name="Term",
                    definition="",
                    current=current,
                    archived=archived,
                    status=status,
                )
            )
        contract = DataUseContract(
            use_case_activity=UseCaseActivity(
                use_case=use_case,
                name="Test activity",
                description="Use data in this scenario",
            ),
            purpose="Test",
            justification="Test",
            start_date=date.today(),
            requested_by_user_id=owner.id,
            status="rejected",
        )
        db.add(contract)
        db.flush()
        db.add(
            DataUseContractDataProduct(
                data_use_contract_id=contract.id,
                data_product_id=product.id,
                data_product_owner_id=owner.id,
            )
        )
        db.flush()
        result = read_domain_statistics(db, owner)
        rows = {row.id: row for row in result.domains}
        # The bounded projection must agree with the overview for each canonical Domain.
        for domain in (parent, child, empty):
            assert read_domain_editor_counts(db, owner, domain.id).model_dump() == rows[
                domain.id
            ].model_dump(include={"data_products", "use_cases", "business_terms"})
        with pytest.raises(HTTPException) as missing:
            read_domain_editor_counts(db, owner, -1)
        assert missing.value.status_code == 404
        assert len(result.domains) == len(before.domains) + 3
        assert rows[empty.id].model_dump(
            exclude={"id", "name", "parent_domain_id"}
        ) == {
            "users": 1,
            "data_products": 0,
            "use_cases": 0,
            "glossaries": 0,
            "business_terms": 0,
            "data_use_contracts": 0,
        }
        assert rows[parent.id].users == 1
        assert rows[parent.id].data_products == 1
        assert (
            rows[parent.id].use_cases
            == rows[parent.id].glossaries
            == rows[parent.id].business_terms
            == rows[parent.id].data_use_contracts
            == 0
        )
        assert rows[child.id].users == 2
        assert rows[child.id].data_products == 0
        assert (
            rows[child.id].use_cases
            == rows[child.id].glossaries
            == rows[child.id].data_use_contracts
            == 1
        )
        assert rows[child.id].business_terms == 2
        assert rows[child.id].parent_domain_id == parent.id
        assert result.totals.users == before.totals.users + 2
        for key, increment in {
            "data_products": 1,
            "use_cases": 1,
            "glossaries": 1,
            "business_terms": 2,
            "data_use_contracts": 1,
        }.items():
            # Cross-domain product links never move or multiply a contract's canonical attribution.
            assert (
                getattr(result.totals, key) == getattr(before.totals, key) + increment
            )
        db.rollback()
