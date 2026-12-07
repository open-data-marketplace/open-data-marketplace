"""Exact Data Domain governance is independent of administrator and custody permissions."""

from unittest.mock import MagicMock, patch

import pytest
from fastapi import HTTPException

from app.assets.model import Asset
from app.business_terms.asset_mapping_service import (
    TermAssetMappingCreate,
    create_mapping,
)
from app.business_terms.models.term import BusinessTerm
from app.glossaries.model import Glossary
from app.source_systems.model import SourceSystem
from app.users.model import User
from scripts.audit_term_asset_domains import audit


@pytest.mark.parametrize("source_domain", [10, 20, None])
@pytest.mark.parametrize("source_id", [3, None])
def test_canonical_create_requires_domain_equality_even_for_admin(
    source_domain, source_id
):
    # Both ordinary writes and idempotent accept retries must reject foreign or domainless Assets.
    db = MagicMock()
    term = BusinessTerm(id=1, glossary_id=2, archived=False, kind="business_term")
    asset = Asset(id=4, source_system_id=source_id, status="active")
    db.scalar.side_effect = [term, asset, None]
    db.get.return_value = Glossary(id=2, domain_id=10)
    db.scalars.return_value = [SourceSystem(id=3, data_domain_id=source_domain)]
    db.flush.side_effect = lambda: setattr(db.add.call_args.args[0], "id", 99)
    with (
        patch(
            "app.business_terms.asset_mapping_service.policy.can_manage_business_term",
            return_value=True,
        ),
        patch("app.business_terms.asset_mapping_service.require_asset_management"),
        patch("app.business_terms.asset_mapping_service.require_contribution"),
        patch("app.business_terms.asset_mapping_service.set_audit_actor"),
    ):
        if source_id == 3 and source_domain == 10:
            result = create_mapping(
                db,
                User(id=5, role="admin"),
                1,
                TermAssetMappingCreate(asset_id=4),
                allow_existing=True,
            )
            assert result.asset_id == 4
            db.commit.assert_called_once()
        else:
            with pytest.raises(HTTPException) as error:
                create_mapping(
                    db,
                    User(id=5, role="admin"),
                    1,
                    TermAssetMappingCreate(asset_id=4),
                    allow_existing=True,
                )
            assert error.value.status_code == 422
            db.add.assert_not_called()
            db.commit.assert_not_called()


def test_domain_audit_counts_unassigned_and_foreign_links_separately():
    # A seed audit cannot mistake a missing Source domain for a valid match or ignore old assertions.
    db = MagicMock()
    db.execute.return_value = [(10, 10, 3), (10, 20, 2), (10, None, 1)]
    assert audit(db) == {"total": 6, "matching": 3, "cross_domain": 2, "unassigned": 1}
    db.commit.assert_not_called()
