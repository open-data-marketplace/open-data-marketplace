"""Verify independently selected records from a disposable copy of the complete ODM demo."""

from secrets import token_urlsafe
from time import perf_counter
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import event, select
from sqlalchemy.orm import sessionmaker

from app.assets.model import Asset
from app.core.database.session import engine
from app.core.security import hash_password
from app.data_products.model import DataProduct, DataProductRelease
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.users.model import User
from tests.external_applications.http_contract.conftest import api_url as api_url
from tests.external_applications.http_contract.conftest import register
from tests.external_applications.http_contract.support import status


@pytest.fixture(scope="session", autouse=True)
def application_catalogue():
    # This explicitly selected suite reads the seed catalogue in a dedicated local database.
    assert engine.url.get_backend_name() == "postgresql"
    assert engine.url.host in {"localhost", "127.0.0.1", "::1"}
    assert (engine.url.database or "").endswith("_demo_test")


@pytest.fixture
def api_database(application_catalogue):
    # Request sessions use exactly the independently seeded database.
    return sessionmaker(engine, expire_on_commit=False)


def test_seeded_glossaries_assets_and_publications(
    api_url, api_database, record_property
):
    # Calculate public populations from database records and mint a read-only token through ODM.
    password = token_urlsafe(24)
    identity = uuid4().hex[:12]
    with api_database.begin() as db:
        domain = db.scalars(
            select(Domain)
            .join(DataProduct)
            .where(DataProduct.current_published_version.is_not(None))
            .order_by(Domain.id)
            .limit(1)
        ).one()
        products = db.scalars(
            select(DataProduct).where(
                DataProduct.domain_id == domain.id,
                DataProduct.status == "published",
                DataProduct.current_published_version.is_not(None),
            )
        ).all()
        assert products
        product = products[0]
        release = db.scalars(
            select(DataProductRelease).where(
                DataProductRelease.data_product_id == product.id,
                DataProductRelease.version == product.current_published_version,
            )
        ).one()
        asset = db.scalars(
            select(Asset)
            .where(
                Asset.effective_domain_id == domain.id,
                Asset.status == "active",
                Asset.external_qualified_name.is_not(None),
            )
            .order_by(Asset.id)
            .limit(1)
        ).one()
        glossaries = db.scalars(
            select(Glossary).where(
                Glossary.domain_id == domain.id,
                Glossary.status == "public",
                Glossary.is_collection.is_(False),
            )
        ).all()
        assert glossaries
        admin = User(
            username=f"demo-{identity}",
            password=hash_password(password),
            email=f"demo-{identity}@example.test",
            role="admin",
        )
        db.add(admin)

    with (
        httpx.Client(
            base_url=api_url, trust_env=False, headers={"X-Marketplace-CSRF": "1"}
        ) as administrator,
        httpx.Client(base_url=api_url, trust_env=False) as client,
    ):
        status(
            administrator.post(
                "/auth/login", json={"username": admin.username, "password": password}
            ),
            200,
        )
        credential = register(
            administrator,
            domain.id,
            {
                "asset_read",
                "glossary_read",
                "data_product_get",
                "data_product_list_releases",
                "data_product_get_release",
            },
        )
        client.headers["Authorization"] = f"Bearer {credential.token}"
        try:
            queries = 0

            def count_sql(
                _connection, _cursor, _statement, _parameters, _context, _many
            ):
                # Count database calls without retaining SQL values or credential material.
                nonlocal queries
                queries += 1

            for path, expected in (
                (
                    "/application/glossaries",
                    {item.id: item.name for item in glossaries},
                ),
                (
                    "/application/data-products",
                    {item.id: item.name for item in products},
                ),
            ):
                for limit in (1, 100):
                    queries = 0
                    event.listen(engine, "before_cursor_execute", count_sql)
                    start = perf_counter()
                    try:
                        response = client.get(path, params={"limit": limit})
                    finally:
                        event.remove(engine, "before_cursor_execute", count_sql)
                    elapsed = perf_counter() - start
                    status(response, 200)
                    page = response.json()
                    assert page["domain_id"] == domain.id and page["total"] == len(
                        expected
                    )
                    got = {row["id"]: row["name"] for row in page["items"]}
                    assert len(got) == min(limit, len(expected))
                    assert got.items() <= expected.items()
                    if limit == 100:
                        assert got == expected
                    record_property(
                        "seeded_read",
                        f"{path} limit={limit} queries={queries} seconds={elapsed:.6f}",
                    )
            detail = client.get(f"/application/assets/{asset.id}")
            status(detail, 200)
            assert detail.json()["qualified_name"] == asset.external_qualified_name
            assert detail.json()["description"] == asset.description
            receipt = client.get(
                f"/data-products/{product.id}/releases/{release.version}/yaml"
            )
            status(receipt, 200)
            assert receipt.json()["yaml_text"] == release.declaration_yaml
            assert receipt.json()["release"]["version"] == release.version
        finally:
            status(
                administrator.delete(
                    f"/admin/external-applications/{credential.application_id}"
                ),
                204,
            )
