"""Run seeded discovery through the live MCP endpoint and verify database facts."""

import asyncio
from secrets import token_urlsafe
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app.assets.model import Asset, AssetType
from app.business_terms.models.term import BusinessTerm
from app.core.database.session import engine
from app.core.security import hash_password
from app.critical_data_elements.model import CriticalDataElement
from app.data_issues.model import DataIssue
from app.data_products.model import DataProduct, DataProductAsset, DataProductRelease
from app.data_quality.model import DataQualityCheck
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.source_systems.model import SourceSystem
from app.use_cases.model import UseCase
from app.users.model import User
from tests.mcp.http_contract.results import Tools


@pytest.fixture(scope="session", autouse=True)
def application_catalogue():
    # A disposable clone preserves the real demo, including YAML releases and governance relationships.
    assert engine.url.get_backend_name() == "postgresql"
    assert engine.url.host in {"localhost", "127.0.0.1", "::1"}
    assert (engine.url.database or "").endswith("_demo_test")


@pytest.fixture
def api_database(application_catalogue):
    # Explicit demo tests share one local clone with the HTTP process.
    return sessionmaker(engine, expire_on_commit=False)


@pytest.fixture
def records(api_database):
    # Select a published Product with an independently linked Asset and a configured Check.
    with api_database() as db:
        product, asset, check = db.execute(
            select(DataProduct, Asset, DataQualityCheck)
            .join(DataProductAsset, DataProductAsset.data_product_id == DataProduct.id)
            .join(Asset, Asset.id == DataProductAsset.asset_id)
            .join(AssetType, AssetType.id == Asset.asset_type_id)
            .join(DataQualityCheck, DataQualityCheck.asset_id == Asset.id)
            .where(
                DataProduct.status == "published",
                DataProduct.current_published_version.is_not(None),
                Asset.effective_domain_id == DataProduct.domain_id,
                Asset.status == "active",
                AssetType.code == "table",
            )
            .order_by(DataProduct.id, Asset.id, DataQualityCheck.id)
            .limit(1)
        ).one()
        domain = db.get_one(Domain, product.domain_id)
        source = db.get_one(SourceSystem, asset.source_system_id)
        release = db.scalars(
            select(DataProductRelease).where(
                DataProductRelease.data_product_id == product.id,
                DataProductRelease.version == product.current_published_version,
            )
        ).one()
        releases = set(
            db.scalars(
                select(DataProductRelease.id).where(
                    DataProductRelease.data_product_id == product.id
                )
            )
        )
        use_case = db.scalars(
            select(UseCase)
            .where(UseCase.domain_id == domain.id, UseCase.status == "active")
            .order_by(UseCase.id)
            .limit(1)
        ).one()
        term, glossary = db.execute(
            select(BusinessTerm, Glossary)
            .join(Glossary, Glossary.id == BusinessTerm.glossary_id)
            .where(
                Glossary.domain_id == domain.id,
                Glossary.status == "public",
                Glossary.is_collection.is_(False),
                BusinessTerm.status == "published",
                BusinessTerm.kind == "business_term",
                BusinessTerm.current.is_(True),
            )
            .order_by(BusinessTerm.id)
            .limit(1)
        ).one()
        cde, cde_term = db.execute(
            select(CriticalDataElement, BusinessTerm)
            .join(BusinessTerm, BusinessTerm.id == CriticalDataElement.business_term_id)
            .join(Glossary, Glossary.id == BusinessTerm.glossary_id)
            .where(
                CriticalDataElement.data_domain_id == domain.id,
                CriticalDataElement.status == "APPROVED",
                Glossary.status == "public",
            )
            .order_by(CriticalDataElement.id)
            .limit(1)
        ).one()
        issue = db.scalars(
            select(DataIssue)
            .where(DataIssue.data_domain_id == domain.id)
            .order_by(DataIssue.id)
            .limit(1)
        ).one()
        foreign = db.scalars(
            select(Domain).where(Domain.id != domain.id).order_by(Domain.id).limit(1)
        ).one()
    return SimpleNamespace(
        product=product,
        asset=asset,
        check=check,
        domain=domain,
        source=source,
        release=release,
        releases=releases,
        use_case=use_case,
        term=term,
        glossary=glossary,
        cde=cde,
        cde_term=cde_term,
        issue=issue,
        foreign=foreign,
    )


@pytest.fixture
def api_owner(api_database, records):
    # This administrator exists only on the fresh clone and logs in through the standard HTTP route.
    secret = token_urlsafe(24)
    name = f"mcp-demo-{uuid4().hex[:12]}"
    with api_database.begin() as db:
        owner = User(
            username=name,
            email=f"{name}@example.test",
            password=hash_password(secret),
            role="admin",
        )
        db.add(owner)
        db.flush()
    return owner, secret, records.domain, records.foreign


def test_seeded_discovery_workflow(marketplace, records, record_property):
    # Search a published Product and follow stable references to technical, ownership and quality evidence.
    async def verify():
        row = records
        async with marketplace.connect("all") as client:
            tools = Tools(client, await client.list_tools(), record_property)
            product = await tools.call(
                "data_product_get",
                data_product_id=row.product.id,
                include_data_assets=True,
            )
            assert (
                product["name"],
                product["description"],
                product["owner"]["user_id"],
            ) == (
                row.product.name,
                row.product.definition,
                row.product.data_product_owner_id,
            )
            assert row.asset.id in {
                asset["id"] for asset in product["linked_data_assets"]
            }
            products = await tools.call("data_product_search", query=row.product.name)
            assert row.product.id in {item["id"] for item in products["items"]}
            detail = await tools.call("data_asset_get", asset_id=row.asset.id)
            assert (
                detail["id"],
                detail["name"],
                detail["external_qualified_name"],
            ) == (row.asset.id, row.asset.name, row.asset.external_qualified_name)
            assert {
                item["id"]
                for item in (
                    await tools.call(
                        "data_asset_search",
                        asset_name=row.asset.external_qualified_name,
                        data_product_id=row.product.id,
                        asset_type="table",
                    )
                )["items"]
            } == {row.asset.id}
            assert (await tools.call("data_asset_get_lineage", asset_id=row.asset.id))[
                "root_asset_id"
            ] == row.asset.id
            source = await tools.call(
                "source_system_get", source_system_id=row.source.id
            )
            assert source["code"] == row.source.code
            assert row.source.id in {
                item["id"]
                for item in (
                    await tools.call(
                        "source_system_search", source_system_name=row.source.name
                    )
                )["items"]
            }
            use_case = await tools.call("use_case_get", use_case_id=row.use_case.id)
            assert use_case["business_objective"] == row.use_case.business_objective
            assert row.use_case.id in {
                item["id"]
                for item in (
                    await tools.call("use_case_search", query=row.use_case.name)
                )["items"]
            }
            term = await tools.call("business_term_get", business_term_id=row.term.id)
            assert term["definition"] == row.term.definition
            assert row.term.id in {
                item["id"]
                for item in (
                    await tools.call("business_term_search", query=row.term.name)
                )["items"]
            }
            context = await tools.call("glossary_get_context", query=row.term.name)
            assert context["matches"]
            designated = await tools.call("cde_search", query=row.cde_term.name)
            assert row.cde.id in {item["id"] for item in designated["items"]}
            relationship = await tools.call(
                "data_management_list_related_entities",
                entity_type="data_product",
                entity_id=row.product.id,
            )
            assert (
                relationship["root"]["id"] == f"data_product:{row.product.id}"
                and relationship["scope_domain_id"] == row.domain.id
            )
            marketplace_hits = await tools.call(
                "data_management_search",
                query=row.product.name,
                entity_types=["data_product"],
            )
            assert row.product.id in {
                item["id"] for item in marketplace_hits["results"]
            }
            checks = await tools.call(
                "data_quality_list_checks", data_asset_id=row.asset.id
            )
            assert row.check.id in {item["id"] for item in checks["items"]}
            history = await tools.call(
                "data_quality_get_check_history", data_quality_check_id=row.check.id
            )
            assert history["check"]["id"] == row.check.id
            snapshot = await tools.call("data_quality_get_asset", asset_id=row.asset.id)
            assert snapshot["asset"]["id"] == row.asset.id
            release = await tools.call(
                "data_product_get_release",
                data_product_id=row.product.id,
                version=row.release.version,
            )
            assert (
                release["id"] == row.release.id
                and release["declaration_yaml"] == row.release.declaration_yaml
            )
            listed = await tools.call(
                "data_product_list_releases", data_product_id=row.product.id
            )
            assert {item["id"] for item in listed["items"]} == row.releases
            requests = await tools.call("data_product_list_access_requests")
            assert requests["items"] == [] and requests["total"] == 0

    asyncio.run(verify())


def test_seeded_governance_and_quality_analysis(
    marketplace, records, api_database, record_property
):
    # A Product count directly from the catalogue anchors the registered-reuse denominator.
    row = records
    with api_database() as db:
        published_count = db.scalar(
            select(func.count())
            .select_from(DataProduct)
            .where(
                DataProduct.domain_id == row.domain.id,
                DataProduct.status == "published",
            )
        )

    async def verify():
        async with marketplace.connect("all") as client:
            tools = Tools(client, await client.list_tools(), record_property)
            metric_id = "data_product.registered_reuse_pct"
            registered = await tools.call(
                "data_management_get_metric",
                metric_id=metric_id,
                domain_ids=[row.domain.id],
            )
            assert registered["metric_id"] == metric_id
            assert registered["resolved_domain_ids"] == [row.domain.id]
            assert registered["denominator"] == published_count
            kpi = "data_products_without_consuming_use_cases"
            indicators = await tools.call("data_management_list_maturity_indicators")
            assert any(item["key"] == kpi for item in indicators["definitions"])
            overview = await tools.call(
                "data_management_get_maturity", domain_ids=[row.domain.id]
            )
            assert overview["overview"]
            maturity = await tools.call(
                "data_management_list_maturity_records",
                kpi_key=kpi,
                domain_id=row.domain.id,
            )
            assert maturity["definition"]["key"] == kpi
            explained = await tools.call(
                "data_management_analyze_maturity_record",
                kpi_key=kpi,
                entity_id=row.product.id,
            )
            assert explained["explanation"]
            context = await tools.call(
                "data_management_get_governance_context",
                entity_type="data_product",
                entity_id=row.product.id,
            )
            assert context["context"]
            overlaps = await tools.call(
                "data_management_list_overlapping_gaps",
                entity_type="data_product",
                kpi_keys=[kpi, "data_products_without_business_terms"],
            )
            assert 0 <= overlaps["matching_total"] <= overlaps["eligible_total"]
            sources = await tools.call("source_system_analyze_maturity")
            assert sources["source_total"] >= len(sources["rows"])
            contracts = await tools.call("data_product_analyze_contract_coverage")
            assert 0 <= contracts["uncovered_total"] <= contracts["eligible_total"]
            responsibilities = await tools.call(
                "data_management_get_responsibilities",
                entities=[{"entity_type": "data_product", "entity_id": row.product.id}],
            )
            assert responsibilities["entity_total"] == 1
            briefing = await tools.call(
                "data_domain_analyze_maturity", domain_id=row.domain.id
            )
            assert (
                briefing["domain_id"] == row.domain.id
                and briefing["domain_name"] == row.domain.name
            )
            gaps = await tools.call("data_management_list_governance_gaps")
            assert gaps["rules"]
            for operation in (
                "cde_list_product_quality_gaps",
                "data_product_list_quality_gaps",
                "data_product_list_low_quality",
                "source_system_list_quality_gaps",
                "use_case_list_quality_risks",
            ):
                outcome = await tools.call(operation)
                assert outcome["summary"] and outcome["limitations"]
            for operation in (
                "source_system_list_disabled_asset_owners",
                "data_domain_list_disabled_stewards",
                "data_product_list_limited_reuse",
                "use_case_list_value_gaps",
            ):
                outcome = await tools.call(operation)
                assert outcome["metadata"] and outcome["limitations"]

    asyncio.run(verify())
