"""Public publishing and complete graph crawling against isolated PostgreSQL."""

from collections.abc import Iterator
from contextlib import nullcontext
from datetime import UTC, datetime
from urllib.parse import urljoin
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import null, select, update
from sqlalchemy.orm import Session

from app.application_domains.model import ApplicationDomain
from app.assets.model import Asset, AssetRelationship, AssetRelationshipType, AssetType
from app.authorization.agent_scope import scoped_agent_session
from app.authorization.principal import AgentPrincipal
from app.business_rules.model import BusinessRule
from app.business_terms.models.revision import BusinessTermRevision
from app.business_terms.models.term import BusinessTerm
from app.classifications.model import Classification, ClassificationAssignment
from app.core.database.session import engine, get_db
from app.core.dependencies import SESSION_COOKIE
from app.core.security import create_session_token
from app.critical_data_elements.enums import CDEStatus, Criticality
from app.critical_data_elements.model import CriticalDataElement as CDE
from app.data_issues.model import DataIssue
from app.data_products import service as products
from app.data_products.model import (
    DataProduct,
    DataProductAsset,
    DataProductBusinessTerm,
    DataProductUseCase,
)
from app.data_products.schemas import DataProductUpdate
from app.data_quality.model import (
    DataQualityCheck,
    DataQualityExecution,
    DataQualityResult,
)
from app.data_use_contracts.models.contract import DataUseContract
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.logical_data_models.model import (
    LogicalDataModel,
    LogicalEntity,
    LogicalEntityAssetMapping,
)
from app.main import app
from app.markdown import router, service
from app.markdown.crawler import crawl
from app.markdown.registry import BY_KIND, CATEGORIES, CORE_CATEGORIES
from app.markdown.renderer import URLs
from app.source_systems.model import SourceSystem
from app.tags.models import Tag, TagAssignment
from app.use_cases.model import UseCase, UseCaseActivity
from app.users.model import User

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL database ending in _test",
)


@pytest.fixture(autouse=True)
def verification_request_budget(monkeypatch: pytest.MonkeyPatch):
    # These cases verify whole-catalogue content; dedicated throttle tests exercise refusal and Retry-After at normal limits.
    from app.core.rate_limiting import request_throttle

    monkeypatch.setenv("EXPENSIVE_RATE_LIMIT_REQUESTS_PER_MINUTE", "60000")
    monkeypatch.setenv("GLOBAL_RATE_LIMIT_REQUESTS_PER_MINUTE", "600000")
    request_throttle.cache_clear()
    yield
    request_throttle.cache_clear()


@pytest.fixture
def publication(
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[tuple[Session, TestClient, dict[str, int]]]:
    # A rollback-owned fixture cannot erase seeded development or other integration data.
    with engine.connect() as connection, connection.begin() as transaction:
        with Session(bind=connection, join_transaction_mode="create_savepoint") as db:
            owner = User(
                username="markdown-" + uuid4().hex,
                firstname="Catalog",
                lastname="Owner",
                password="NEVER_PUBLISH_PASSWORD",
                email="NEVER_PUBLISH_EMAIL@example.test",
                role="guest",
            )
            db.add(owner)
            db.flush()
            domain = Domain(
                name="Markdown Domain",
                description="A public domain",
                functional_owner_id=owner.id,
            )
            db.add(domain)
            db.flush()
            # Application context and sources remain navigable even without a domain assignment.
            application_parent = ApplicationDomain(
                name="Markdown Applications",
                description="Application portfolio",
                application_domain_owner_id=owner.id,
            )
            db.add(application_parent)
            db.flush()
            application_domain = ApplicationDomain(
                name="Markdown Application Domain",
                description="Applications serving customers",
                application_domain_owner_id=owner.id,
                parent_application_domain_id=application_parent.id,
            )
            db.add(application_domain)
            db.flush()
            source = SourceSystem(
                code="markdown-" + uuid4().hex,
                name="Markdown Source " + uuid4().hex,
                source_type="mysql",
                application_domain_id=application_domain.id,
                # Public Product outputs inherit this same governed Data Domain.
                data_domain_id=domain.id,
                description="SECRET_SOURCE_DESCRIPTION",
                external_url="https://SECRET_SOURCE_URL.example.test",
                environment="SECRET_SOURCE_ENVIRONMENT",
            )
            unassigned_source = SourceSystem(
                code="markdown-" + uuid4().hex,
                name="Unassigned Source " + uuid4().hex,
                source_type="mysql",
                is_active=False,
            )
            db.add_all([source, unassigned_source])
            db.flush()
            public = Glossary(
                name="Markdown Glossary",
                description="Public meaning",
                domain_id=domain.id,
                glossary_owner_id=owner.id,
                status="public",
            )
            private = Glossary(
                name="PRIVATE_GLOSSARY",
                description="SECRET_DESCRIPTION",
                domain_id=domain.id,
                glossary_owner_id=owner.id,
                status="private",
            )
            db.add_all([public, private])
            db.flush()
            terms = []
            for glossary, name in (
                (public, "Published meaning"),
                (private, "PRIVATE_TERM"),
            ):
                term = BusinessTerm(
                    name=name,
                    definition="Projection must not override published revision",
                    glossary_id=glossary.id,
                    business_term_owner_id=owner.id,
                    status="published",
                )
                db.add(term)
                db.flush()
                revision = BusinessTermRevision(
                    business_term_id=term.id,
                    revision_number=1,
                    name=name,
                    definition="Meaning\n\n[forged](/markdown/missing/1.md)",
                    state="published",
                    created_by_id=owner.id,
                    published_by_id=owner.id,
                    published_at=datetime.now(UTC).replace(tzinfo=None),
                )
                db.add(revision)
                db.flush()
                term.published_revision_id = revision.id
                terms.append(term)
            db.flush()
            product = DataProduct(
                name="Published product",
                definition="Product definition",
                type="subject-oriented",
                update_frequency="daily",
                data_product_owner_id=owner.id,
                domain_id=domain.id,
                certification_status=False,
                status="build",
            )
            draft = DataProduct(
                name="SECRET_DRAFT",
                definition="SECRET_DRAFT_BODY",
                type="subject-oriented",
                update_frequency="daily",
                data_product_owner_id=owner.id,
                domain_id=domain.id,
                certification_status=False,
                status="design",
            )
            use_case = UseCase(
                name="Active use",
                description="Business use",
                business_objective="Serve customers",
                type="offensive",
                use_case_owner_id=owner.id,
                domain_id=domain.id,
                status="active",
            )
            tag = Tag(
                name="Markdown " + uuid4().hex,
                slug="markdown-" + uuid4().hex,
                description="A label",
                is_active=True,
            )
            db.add_all([product, draft, use_case, tag])
            db.flush()
            asset_types = {row.code: row for row in db.scalars(select(AssetType))}
            parent = Asset(
                name="Database",
                asset_type_id=asset_types["database"].id,
                status="active",
                origin="manual",
                external_qualified_name=f"mysql://markdown/{uuid4().hex}/database",
            )
            asset = Asset(
                name="Table",
                source_system_id=source.id,
                data_owner_id=owner.id,
                asset_type_id=asset_types["table"].id,
                status="active",
                origin="manual",
                external_qualified_name=f"mysql://markdown/{uuid4().hex}/table",
                metadata_json={
                    "password": "SECRET_ASSET_JSON",
                    "primary_key": None,
                    "foreign_keys": [],
                    "indexes": [],
                    "constraints": [],
                },
            )
            db.add_all([parent, asset])
            db.flush()
            contains = db.scalar(
                select(AssetRelationshipType).where(
                    AssetRelationshipType.code == "contains"
                )
            )
            assert contains
            cde = CDE(
                business_term_id=terms[0].id,
                data_domain_id=domain.id,
                criticality=Criticality.HIGH,
                justification="Important customer meaning",
                status=CDEStatus.APPROVED,
                owner_id=owner.id,
                created_by=owner.id,
                approved_by=owner.id,
                approved_at=datetime.now(UTC).replace(tzinfo=None),
            )
            db.add(cde)
            db.flush()
            levels = {row.code: row for row in db.scalars(select(Classification))}
            db.add_all(
                [
                    DataProductAsset(data_product_id=product.id, asset_id=asset.id),
                    DataProductBusinessTerm(
                        data_product_id=product.id,
                        business_term_id=terms[0].id,
                        state="published",
                        created_by_user_id=owner.id,
                        updated_by_user_id=owner.id,
                    ),
                    DataProductUseCase(
                        data_product_id=product.id, use_case_id=use_case.id
                    ),
                    AssetRelationship(
                        relationship_type_id=contains.id,
                        source_asset_id=parent.id,
                        target_asset_id=asset.id,
                    ),
                    ClassificationAssignment(
                        target_type="DATA_ASSET",
                        target_id=parent.id,
                        classification_id=levels["PUBLIC"].id,
                        created_by=owner.id,
                    ),
                    TagAssignment(
                        tag_id=tag.id,
                        entity_type="business_term",
                        entity_id=terms[0].id,
                    ),
                    TagAssignment(
                        tag_id=tag.id,
                        entity_type="business_term",
                        entity_id=terms[1].id,
                    ),
                ]
            )
            # Publication now requires explicit PUBLIC classification as well as lifecycle approval.
            for kind, identity in [
                ("DATA_PRODUCT", product.id),
                ("CRITICAL_DATA_ELEMENT", cde.id),
                ("TAG", tag.id),
            ]:
                db.add(
                    ClassificationAssignment(
                        target_type=kind,
                        target_id=identity,
                        classification_id=levels["PUBLIC"].id,
                        created_by=owner.id,
                    )
                )
            db.flush()
            from tests.publication_fixture import publish_fixture

            publish_fixture(db, product)
            ids = {
                "owner": owner.id,
                "application_domain": application_domain.id,
                "application_parent": application_parent.id,
                "source_system": source.id,
                "unassigned_source": unassigned_source.id,
                "domain": domain.id,
                "glossary": public.id,
                "business_term": terms[0].id,
                "data_product": product.id,
                "use_case": use_case.id,
                "data_asset": asset.id,
                "critical_data_element": cde.id,
                "tag": tag.id,
                "classification": levels["PUBLIC"].id,
                "private_glossary": private.id,
                "private_term": terms[1].id,
                "draft": draft.id,
            }
            monkeypatch.setattr(router, "SessionLocal", lambda: nullcontext(db))
            previous = app.dependency_overrides.copy()
            app.dependency_overrides[get_db] = lambda: db
            monkeypatch.setattr(
                router, "public_urls", lambda: URLs("https://catalog.example")
            )
            try:
                yield db, TestClient(app), ids
            finally:
                app.dependency_overrides.clear()
                app.dependency_overrides.update(previous)
        transaction.rollback()


def test_every_entity_and_public_boundary(publication) -> None:
    # Every publication type is readable while drafts and private operational content stay hidden.
    db, client, ids = publication
    for category in CORE_CATEGORIES:
        response = client.get(URLs.entity(category.slug, ids[category.kind]))
        assert response.status_code == 200, response.text
        assert response.headers["content-type"] == "text/markdown; charset=utf-8"
        assert "canonical_url:" in response.text
        if category.kind != "classification":
            negotiated = client.get(
                f"/api/{category.api_slug or category.slug}/{ids[category.kind]}",
                headers={"Accept": "text/markdown"},
            )
            assert negotiated.status_code == 200
            assert negotiated.text == response.text
            assert negotiated.headers["etag"] == response.headers["etag"]
        for secret in (
            "NEVER_PUBLISH_PASSWORD",
            "NEVER_PUBLISH_EMAIL",
            "SECRET_ASSET_JSON",
            "PRIVATE_GLOSSARY",
            "PRIVATE_TERM",
            "SECRET_DRAFT",
            "SECRET_SOURCE_DESCRIPTION",
            "SECRET_SOURCE_URL",
            "SECRET_SOURCE_ENVIRONMENT",
        ):
            assert secret not in response.text
        assert client.get(URLs.entity(category.slug, 2147483647)).status_code == 404
        page = client.get(URLs.index(category.slug), params={"page_size": 1})
        assert page.status_code == 200 and "page_size: 1" in page.text
        assert (
            client.get(URLs.index(category.slug), params={"page": 0}).status_code == 422
        )
        assert (
            client.get(URLs.index(category.slug), params={"page_size": 101}).status_code
            == 422
        )
        assert (
            client.get(URLs.index(category.slug), params={"page": 100000}).status_code
            == 200
        )
    for slug, identity in (
        ("glossaries", ids["private_glossary"]),
        ("business-terms", ids["private_term"]),
        ("data-products", ids["draft"]),
    ):
        assert client.get(URLs.entity(slug, identity)).status_code == 404
    assert client.get("/markdown/unknown/index.md").status_code == 404
    assert client.put(URLs.entity("domains", ids["domain"])).status_code == 405
    assert client.get("/markdown/index.md").status_code == 200
    # Published revision content remains authoritative even while the projection differs.
    term = client.get(URLs.entity("business-terms", ids["business_term"])).text
    assert "Projection must not override" not in term
    assert "[forged]" not in term


def test_application_and_source_navigation(publication) -> None:
    # Readers can traverse application hierarchy, source context and technical Assets in both directions.
    _db, client, ids = publication
    documents = {
        key: client.get(URLs.entity(slug, ids[key])).text
        for key, slug in (
            ("application_parent", "application-domains"),
            ("application_domain", "application-domains"),
            ("source_system", "source-systems"),
            ("data_asset", "data-assets"),
        )
    }
    assert f"{ids['application_domain']}.md" in documents["application_parent"]
    assert f"{ids['application_parent']}.md" in documents["application_domain"]
    assert (
        f"../source-systems/{ids['source_system']}.md"
        in documents["application_domain"]
    )
    assert (
        f"../application-domains/{ids['application_domain']}.md"
        in documents["source_system"]
    )
    assert f"../data-assets/{ids['data_asset']}.md" in documents["source_system"]
    assert f"../source-systems/{ids['source_system']}.md" in documents["data_asset"]
    # Inactive sources without an Application Domain still have index and detail navigation.
    unassigned = client.get(URLs.entity("source-systems", ids["unassigned_source"]))
    assert unassigned.status_code == 200
    assert "| Is active | False |" in unassigned.text
    assert "## Application Domains" not in unassigned.text
    # Shared integration data can push the named source beyond the first index page.
    index_path = URLs.index("source-systems")
    page = 1
    target = f"]({ids['unassigned_source']}.md)"
    while True:
        index = client.get(index_path, params={"page": page, "page_size": 100})
        assert index.status_code == 200
        if target in index.text:
            break
        assert "- [Next Page]" in index.text
        page += 1
    for slug in ("application-domains", "source-systems"):
        assert f"{slug}/index.md" in client.get("/llms.txt").text
        assert f"{slug}/index.md" in client.get("/markdown/index.md").text


def test_classification_and_relationship_freshness(publication) -> None:
    # Shared containment inheritance appears with its origin, and relationship edits change the ETag.
    db, client, ids = publication
    path = URLs.entity("data-assets", ids["data_asset"])
    before = client.get(path)
    assert "Inherited" in before.text and "Database" in before.text
    assert f"../classifications/{ids['classification']}.md" in before.text
    assert f"../data-products/{ids['data_product']}.md" in before.text
    assert (
        client.get(path, headers={"If-None-Match": before.headers["etag"]}).status_code
        == 304
    )
    publisher = db.scalar(
        select(User).where(User.role == "admin", User.is_disabled.is_(False))
    )
    assert publisher is not None
    products.update_data_product(
        ids["data_product"],
        DataProductUpdate(name="Renamed product"),
        db,
        publisher,
        commit=False,
    )
    after = client.get(path, headers={"If-None-Match": before.headers["etag"]})
    assert after.status_code == 200 and after.headers["etag"] != before.headers["etag"]
    assert "Renamed product" in after.text


def test_complete_publication_crawler(publication) -> None:
    # Compare visited identities to every public SQL projection to detect orphaned entities.
    db, client, _ids = publication
    result = crawl(client)
    expected = set()
    for category in CATEGORIES:
        public = category.query().subquery()
        expected.update(
            (category.slug, identity) for identity in db.scalars(select(public.c.id))
        )
    assert result.entities == expected
    assert len(result.canonical_urls) == len(expected)
    print(
        f"Crawler: {result.documents} documents, {result.links} links, {len(expected)} public entities"
    )


def test_relationship_continuation_and_empty_category(publication) -> None:
    # Paging cannot orphan a high-degree neighborhood and empty public categories remain valid documents.
    db, client, ids = publication
    from app.markdown.relationships import listings

    category = BY_KIND["domain"]
    listing = next(
        item
        for item in listings(category, ids["domain"])
        if item.category.kind == "data_product"
    )
    path = service.relationship_path(category, ids["domain"], listing)
    result = client.get(path, params={"page_size": 1})
    assert result.status_code == 200 and "relationship_index" in result.text
    assert client.get(path.replace(listing.key, "missing")).status_code == 404
    db.execute(update(Tag).values(is_active=False))
    empty = client.get("/markdown/tags/index.md")
    assert (
        empty.status_code == 200
        and "No public entries." in empty.text
        and "total: 0" in empty.text
    )


def test_private_classification_origin_is_redacted(publication) -> None:
    # A hidden CDE can raise the effective level without revealing its private business meaning.
    from app.classifications.definitions import ClassificationTargetType as Kind
    from app.classifications.schemas import TargetReference
    from app.classifications.service import ClassificationService

    db, client, ids = publication
    owner = db.scalar(
        select(User).where(User.firstname == "Catalog", User.lastname == "Owner")
    )
    assert owner
    level = db.scalar(
        select(Classification).where(Classification.code == "HIGHLY_CONFIDENTIAL")
    )
    assert level
    cde = CDE(
        business_term_id=ids["private_term"],
        data_domain_id=ids["domain"],
        criticality=Criticality.HIGH,
        justification="PRIVATE_JUSTIFICATION",
        status=CDEStatus.APPROVED,
        created_by=owner.id,
        approved_by=owner.id,
        approved_at=datetime.now(UTC).replace(tzinfo=None),
    )
    db.add(cde)
    db.flush()
    db.add_all(
        [
            ClassificationAssignment(
                target_type="CRITICAL_DATA_ELEMENT",
                target_id=cde.id,
                classification_id=level.id,
                created_by=owner.id,
            ),
            DataProductBusinessTerm(
                data_product_id=ids["data_product"],
                business_term_id=ids["private_term"],
                state="published",
                created_by_user_id=owner.id,
                updated_by_user_id=owner.id,
            ),
        ]
    )
    db.flush()
    expected = ClassificationService(db, owner).get_effective_classification(
        TargetReference(target_type=Kind.DATA_ASSET, target_id=ids["data_asset"])
    )
    assert expected.effective_classification.code == "HIGHLY_CONFIDENTIAL"
    response = client.get(URLs.entity("data-assets", ids["data_asset"]))
    # Confidentiality labels leave Asset metadata public while private origins remain redacted.
    assert response.status_code == 200
    assert (
        "PRIVATE_TERM" not in response.text
        and "PRIVATE_JUSTIFICATION" not in response.text
    )
    assert URLs.entity("critical-data-elements", cde.id) not in response.text


def test_large_neighborhood_is_fully_paginated(publication) -> None:
    # Index and relationship pagination retain every identity, including duplicate display names.
    from app.markdown.crawler import LINK

    db, client, ids = publication
    template = db.get(DataProduct, ids["data_product"])
    assert template
    for _ in range(52):
        repeated = DataProduct(
            name="Repeated name",
            definition="More products",
            type=template.type,
            update_frequency=template.update_frequency,
            data_product_owner_id=template.data_product_owner_id,
            domain_id=ids["domain"],
            certification_status=False,
            status="build",
        )
        db.add(repeated)
        db.flush()
        from tests.publication_fixture import publish_fixture

        publish_fixture(db, repeated)
        db.add(
            ClassificationAssignment(
                target_type="DATA_PRODUCT",
                target_id=repeated.id,
                classification_id=ids["classification"],
                created_by=template.data_product_owner_id,
            )
        )
    db.flush()
    domain = client.get(URLs.entity("domains", ids["domain"]))
    assert "Browse all 53 relationships" in domain.text
    continuation = next(
        target
        for target in LINK.findall(domain.text)
        if "/relationships/domain-data_product-incoming.md" in target
    )
    first = client.get(urljoin(URLs.entity("domains", ids["domain"]), continuation))
    assert (
        first.status_code == 200
        and "Next Page" in first.text
        and "total: 53" in first.text
    )
    second_path = next(
        target for target in LINK.findall(first.text) if "page=2" in target
    )
    second = client.get(urljoin(str(first.url), second_path))
    assert (
        second.status_code == 200
        and "Previous Page" in second.text
        and "Next Page" not in second.text
    )
    assert (
        len(
            [
                target
                for target in LINK.findall(first.text)
                if "/data-products/" in target
            ]
        )
        == 50
    )
    assert (
        len(
            [
                target
                for target in LINK.findall(second.text)
                if "/data-products/" in target
            ]
        )
        == 3
    )


def test_extended_public_catalogue(publication) -> None:
    db, client, ids = publication
    # Public JSON evidence and logical structures must be reachable from Markdown.
    now = datetime.now(UTC).replace(tzinfo=None)
    domain = Domain(
        name="Use Case only",
        description="Governed by a Use Case",
        functional_owner_id=ids["owner"],
    )
    db.add(domain)
    db.flush()
    use_case = db.get(UseCase, ids["use_case"])
    assert use_case is not None
    use_case.domain_id = domain.id
    use_case.status = "retired"
    activity = UseCaseActivity(
        use_case_id=use_case.id,
        name="Review accounts",
        description="Review current accounts",
    )
    model = LogicalDataModel(
        name="Customer model", code="customer-model", status="published"
    )
    draft_model = LogicalDataModel(
        name="Unpublished model", code="draft-model", status="draft"
    )
    check = DataQualityCheck(asset_id=ids["data_asset"], name="Completeness check")
    execution = DataQualityExecution(execution_status="completed", started_at=now)
    db.add_all([activity, model, draft_model, check, execution])
    db.flush()
    entity = LogicalEntity(
        logical_data_model_id=model.id,
        name="Customer",
        code="customer",
        status="published",
    )
    hidden_entity = LogicalEntity(
        logical_data_model_id=draft_model.id,
        name="Draft customer",
        code="customer",
        status="published",
    )
    result = DataQualityResult(
        check_id=check.id,
        execution_id=execution.id,
        outcome="pass",
        record_status="current",
        executed_at=now,
    )
    db.add_all([entity, hidden_entity, result])
    db.flush()
    db.add(
        LogicalEntityAssetMapping(
            logical_entity_id=entity.id, asset_id=ids["data_asset"], status="active"
        )
    )
    db.flush()

    def detail(kind: str, identity: int):
        # Resolve the canonical path through the same category registry as the crawler.
        return client.get(URLs.entity(BY_KIND[kind].slug, identity))

    assert (
        f"../use-case-activities/{activity.id}.md"
        in detail("use_case", use_case.id).text
    )
    assert f"../domains/{domain.id}.md" in detail("use_case", use_case.id).text
    assert detail("domain", domain.id).status_code == 200
    assert (
        f"../logical-entities/{entity.id}.md"
        in detail("logical_data_model", model.id).text
    )
    assert detail("logical_entity", hidden_entity.id).status_code == 404
    asset = detail("data_asset", ids["data_asset"])
    assert f"../logical-entities/{entity.id}.md" in asset.text
    assert f"../data-quality-checks/{check.id}.md" in asset.text
    assert "Catalog Owner" in asset.text
    assert "External qualified name" in asset.text
    assert "## Data Quality" in asset.text
    assert (
        f"../data-quality-executions/{execution.id}.md"
        in detail("data_quality_result", result.id).text
    )

    # Retirement removes direct and reverse discovery of the Asset and its quality evidence.
    record = db.get(Asset, ids["data_asset"])
    assert record is not None
    record.marketplace_retired_at = now
    db.flush()
    assert detail("data_asset", record.id).status_code == 404
    assert detail("data_quality_check", check.id).status_code == 404
    assert detail("data_quality_result", result.id).status_code == 404
    assert (
        f"../data-assets/{record.id}.md" not in detail("logical_entity", entity.id).text
    )


def test_collection_reference_uses_published_source(publication) -> None:
    db, client, ids = publication
    # A virtual reference carries only its Collection and source identity.
    collection = Glossary(
        name="Public Collection",
        description="A virtual reference to shared business meaning",
        domain_id=ids["domain"],
        status="public",
        is_collection=True,
        glossary_owner_id=ids["owner"],
    )
    db.add(collection)
    db.flush()
    original = db.get(BusinessTerm, ids["business_term"])
    assert original is not None
    source = BusinessTerm(
        glossary_id=original.glossary_id,
        name="Customer object",
        definition="Canonical business meaning",
        kind="business_object",
        business_term_owner_id=ids["owner"],
        status="published",
    )
    db.add(source)
    db.flush()
    revision = BusinessTermRevision(
        business_term_id=source.id,
        revision_number=1,
        kind="business_object",
        name="Customer object",
        definition="Canonical business meaning",
        state="published",
        created_by_id=ids["owner"],
        published_by_id=ids["owner"],
        published_at=datetime.now(UTC).replace(tzinfo=None),
    )
    db.add(revision)
    db.flush()
    source.published_revision_id = revision.id
    reference = BusinessTerm(
        glossary_id=collection.id,
        kind="business_object",
        referenced_business_concept_id=source.id,
        _name=null(),
        _definition=null(),
        _status=null(),
        _business_term_owner_id=null(),
        _archived=null(),
        _current=null(),
        _version=null(),
    )
    db.add(reference)
    db.flush()
    agent = AgentPrincipal(
        1, 1, "Collection reader", ids["domain"], "reader", frozenset()
    )
    scoped_term = select(BusinessTerm.id).where(BusinessTerm.id == reference.id)
    with scoped_agent_session(db, agent):
        assert db.scalar(scoped_term) == reference.id
    glossary = client.get(f"/markdown/glossaries/{collection.id}.md")
    assert glossary.status_code == 200
    assert f"../business-terms/{reference.id}.md" in glossary.text
    assert "Is collection" in glossary.text
    result = client.get(f"/markdown/business-terms/{reference.id}.md")
    assert result.status_code == 200
    assert "Canonical business meaning" in result.text
    assert 'kind: "business_object"' in result.text
    assert f"({source.id}.md)" in result.text

    cde = CDE(
        business_term_id=reference.id,
        data_domain_id=ids["domain"],
        status=CDEStatus.APPROVED,
        criticality=Criticality.HIGH,
        justification="Approved designation for reference visibility",
        owner_id=ids["owner"],
        created_by=ids["owner"],
        approved_by=ids["owner"],
        approved_at=datetime.now(UTC).replace(tzinfo=None),
    )
    db.add(cde)
    db.flush()
    assert (
        client.get(f"/markdown/critical-data-elements/{cde.id}.md").status_code == 200
    )

    # Restricting the authoritative Glossary also retires its references from public projections.
    source_glossary = db.get(Glossary, source.glossary_id)
    assert source_glossary is not None
    source_glossary.status = "private"
    db.flush()
    with scoped_agent_session(db, agent):
        assert db.scalar(scoped_term) is None
    for slug, identity in (
        ("business-terms", reference.id),
        ("critical-data-elements", cde.id),
    ):
        for prefix in ("", "/api"):
            assert client.get(f"{prefix}/public/{slug}/{identity}").status_code == 404
            assert (
                client.get(f"{prefix}/markdown/{slug}/{identity}.md").status_code == 404
            )
            assert (
                client.get(
                    f"{prefix}/{slug}/{identity}", headers={"Accept": "text/markdown"}
                ).status_code
                == 404
            )
        index = client.get(f"/markdown/{slug}/index.md")
        assert index.status_code == 200
        assert f"({identity}.md)" not in index.text
    glossary = client.get(f"/markdown/glossaries/{collection.id}.md")
    assert glossary.status_code == 200
    assert f"../business-terms/{reference.id}.md" not in glossary.text


def test_restricted_categories_use_session_and_issue_visibility(publication) -> None:
    db, client, ids = publication
    # Signed-in rule and contract browsing is shared; Issues remain restricted by participant scope.
    actor = db.get(User, ids["owner"])
    assert actor is not None
    outsider = User(
        username="markdown-outsider-" + uuid4().hex,
        firstname="Outside",
        lastname="Reader",
        password="unused",
        email=f"outsider-{uuid4().hex}@example.test",
        role="guest",
    )
    activity = UseCaseActivity(
        use_case_id=ids["use_case"],
        name="Protected consumption",
        description="A contract activity",
    )
    rule = BusinessRule(
        rule_key=uuid4().hex,
        version=1,
        name="Signed-in validation rule",
        code="signed-in-rule",
        rule_type="VALIDATION",
        data_domain_id=ids["domain"],
        created_by_id=actor.id,
    )
    issue = DataIssue(
        title="Participant-only issue",
        description="Private to the reporting participant",
        severity="low",
        priority="low",
        data_domain_id=ids["domain"],
        reporter_id=actor.id,
        origin="MANUAL",
    )
    db.add_all([outsider, activity, rule, issue])
    db.flush()
    contract = DataUseContract(
        use_case_activity_id=activity.id,
        purpose="Approved use",
        justification="Review",
        start_date=datetime.now(UTC).date(),
        requested_by_user_id=actor.id,
    )
    db.add(contract)
    db.flush()
    records = {
        "business-rules": rule.id,
        "data-issues": issue.id,
        "data-use-contracts": contract.id,
    }

    for slug, identity in records.items():
        assert client.get(f"/markdown/{slug}/index.md").status_code == 401
        assert client.get(f"/markdown/{slug}/{identity}.md").status_code == 401
        assert (
            client.get(
                f"/api/{slug}/{identity}", headers={"Accept": "text/markdown"}
            ).status_code
            == 401
        )
    assert "Participant-only issue" not in client.get("/markdown/index.md").text

    client.cookies.set(
        SESSION_COOKIE,
        create_session_token(actor.id, session_version=actor.session_version),
    )
    for slug, identity in records.items():
        assert f"{slug}/index.md" in client.get("/markdown/index.md").text
        assert f"({identity}.md)" in client.get(f"/markdown/{slug}/index.md").text
        detail = client.get(f"/markdown/{slug}/{identity}.md")
        assert detail.status_code == 200, detail.text
        assert (
            client.get(
                f"/api/{slug}/{identity}", headers={"Accept": "text/markdown"}
            ).text
            == detail.text
        )

    client.cookies.set(
        SESSION_COOKIE,
        create_session_token(outsider.id, session_version=outsider.session_version),
    )
    assert client.get(f"/markdown/data-issues/{issue.id}.md").status_code == 404
    assert (
        "Participant-only issue"
        not in client.get("/markdown/data-issues/index.md").text
    )
    assert (
        "Participant-only issue"
        not in client.get(f"/markdown/domains/{ids['domain']}.md").text
    )


def test_real_markdown_documents_enforce_the_expensive_budget(publication, monkeypatch):
    # Broad content fixtures must not obscure the real application's production-default refusal path.
    from app.core.rate_limiting import request_throttle

    _, client, _ = publication
    monkeypatch.setenv("EXPENSIVE_RATE_LIMIT_REQUESTS_PER_MINUTE", "1")
    request_throttle.cache_clear()
    assert client.get("/markdown/index.md").status_code == 200
    response = client.get("/markdown/index.md")
    assert response.status_code == 429 and "Retry-After" in response.headers
