"""Verify reviewed governance moves against the isolated PostgreSQL catalogue."""

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.assets.history_model import AssetHistory
from app.business_terms.asset_mapping import BusinessTermAssetMapping
from app.business_terms.models.term import BusinessTerm
from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.data_products.model import DataProduct, DataProductAsset
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.main import app
from tests.source_systems.test_asset_moves import world as world


def test_table_handover_reviews_links_and_reassigns_all_columns(world):
    # The Table and Column inherit governance from their Source before the move.
    db, admin, source, _, (_, _, table, column) = world
    parent = Domain(
        name="Customers", description="Parent", functional_owner_id=admin.id
    )
    db.add(parent)
    db.flush()
    child = Domain(
        name="Identity",
        description="Subdomain",
        functional_owner_id=admin.id,
        parent_domain_id=parent.id,
    )
    outside = Domain(
        name="Finance", description="Other branch", functional_owner_id=admin.id
    )
    db.add_all([child, outside])
    source.data_domain_id = parent.id
    for asset in (table, column):
        asset.assignment_resolved_at = None
    db.commit()

    def session():
        # A request failure rolls back only its own transaction before the next request.
        try:
            yield db
        finally:
            db.rollback()

    base = f"/domains/{parent.id}/data-assets/{table.id}/domain-move"
    selection = {"destination_id": child.id}
    app.dependency_overrides[get_db] = session
    app.dependency_overrides[get_current_user] = lambda: admin
    api = TestClient(app)
    try:
        # Only administrators can review a handover, and unrelated branches are rejected.
        admin.role = "guest"
        assert api.post(f"{base}/preview", json=selection).status_code == 403
        admin.role = "admin"
        assert (
            api.post(f"{base}/preview", json={"destination_id": outside.id}).status_code
            == 422
        )
        first = api.post(f"{base}/preview", json=selection)
        assert first.status_code == 200, first.text
        review = first.json()
        assert review["current_path"] == "Customers"
        assert review["destination_path"] == "Customers / Identity"
        assert review["column_count"] == 1
        assert review["blockers"] == []
        assert column.data_domain_id is None

        # Links added after review must prevent confirmation for both the Table and its Column.
        glossary = Glossary(
            name="Customers",
            description="Customer terms",
            domain_id=parent.id,
            glossary_owner_id=admin.id,
        )
        product = DataProduct(
            name="Customer Product",
            definition="Customer data",
            type="subject-oriented",
            update_frequency="daily",
            domain_id=parent.id,
            data_product_owner_id=admin.id,
            certification_status=False,
        )
        db.add_all([glossary, product])
        db.flush()
        term = BusinessTerm(
            name="Customer Identifier",
            definition="Customer key",
            glossary_id=glossary.id,
            business_term_owner_id=admin.id,
        )
        table.product_family_id = product.family_id
        db.add(term)
        db.flush()
        membership = DataProductAsset(
            asset_id=table.id,
            data_product_id=product.id,
            family_id=product.family_id,
        )
        mapping = BusinessTermAssetMapping(asset_id=column.id, business_term_id=term.id)
        db.add_all([membership, mapping])
        db.commit()

        rejected = api.post(
            f"{base}/confirm", json={**selection, "token": review["token"]}
        )
        assert rejected.status_code == 409, rejected.text
        blocked = api.post(f"{base}/preview", json=selection).json()
        assert blocked["token"] is None
        assert [(item["kind"], item["name"]) for item in blocked["blockers"]] == [
            ("product", "Customer Product"),
            ("term", "Customer Identifier"),
        ]
        assert all(asset.effective_domain_id == parent.id for asset in (table, column))

        # A fresh review can proceed once the governing relationships are resolved independently.
        db.delete(membership)
        db.delete(mapping)
        db.flush()
        table.product_family_id = None
        db.commit()
        ready = api.post(f"{base}/preview", json=selection).json()
        moved = api.post(f"{base}/confirm", json={**selection, "token": ready["token"]})
        assert moved.status_code == 204, moved.text
        for asset in (table, column):
            db.refresh(asset)
            assert asset.source_system_id == source.id
            assert asset.data_domain_id == asset.effective_domain_id == child.id
            assert asset.assignment_mode == "explicit"
        assert set(
            db.scalars(
                select(AssetHistory.asset_id).where(
                    AssetHistory.asset_id.in_([table.id, column.id])
                )
            )
        ) == {table.id, column.id}
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_current_user, None)
