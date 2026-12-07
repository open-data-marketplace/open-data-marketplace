"""Marketplace domain visibility follows current included catalog mappings, not the domain register."""

# ruff: noqa: F811
from uuid import uuid4

import pytest
from sqlalchemy import delete

from app.core.database.session import SessionLocal, engine
from app.domains.model import Domain
from app.source_systems.model import SourceSystem
from app.source_systems.scan_model import ScanDomainRule, ScanPolicy, ScanScopeRule
from app.unity_catalog.connector.client import UnityCatalogRestClient
from tests.source_systems.test_source_setup_catalogs_mysql import configured, unity  # noqa: F401
from tests.source_systems.test_sync_orchestration_mysql import context as scan_context  # noqa: F401

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL _test database",
)


@pytest.fixture
def mapped(configured, monkeypatch):
    # Publish fixture mappings with matched, unmatched, excluded and unassigned catalogs.
    client, context, actor_id = configured
    unity(context)
    with SessionLocal() as db, db.begin():
        domains = [
            Domain(
                name=f"{name}_{uuid4().hex}",
                description="Catalog mapping domain",
                functional_owner_id=actor_id,
            )
            for name in ("Customer", "Finance", "Human Resources")
        ]
        db.add_all(domains)
        db.flush()
        ids = [domain.id for domain in domains]
        policy = ScanPolicy(
            source_system_id=context.source_id,
            version=987,
            status="draft",
            default_scan_action="exclude",
            unmatched_domain_action="source_default",
        )
        db.add(policy)
        db.flush()
        for index, pattern in enumerate(("customer_*", "finance_*", "hr_*")):
            db.add(
                ScanScopeRule(
                    source_system_id=context.source_id,
                    policy_id=policy.id,
                    name=pattern,
                    kind="catalog",
                    match="glob",
                    pattern=pattern,
                    action="include",
                    enabled=True,
                )
            )
            db.add(
                ScanDomainRule(
                    source_system_id=context.source_id,
                    policy_id=policy.id,
                    name=pattern,
                    kind="catalog",
                    match="glob",
                    pattern=pattern,
                    action="domain",
                    domain_id=ids[index],
                    enabled=True,
                )
            )
        db.add(
            ScanScopeRule(
                source_system_id=context.source_id,
                policy_id=policy.id,
                name="Excluded Finance",
                kind="catalog",
                match="exact",
                pattern="finance_private",
                action="exclude",
                enabled=True,
            )
        )
        db.flush()
        policy.status = "published"
        db.flush()
        db.get_one(SourceSystem, context.source_id).active_scan_policy_id = policy.id
    monkeypatch.setattr(
        UnityCatalogRestClient,
        "_get",
        lambda *_args, **_kwargs: {
            "catalogs": [
                {"name": name}
                for name in ("customer_prod", "finance_private", "unassigned")
            ]
        },
    )
    try:
        yield client, context, ids
    finally:
        # Remove this fixture's Source as a unit so immutable published policies follow its authorized cascade.
        response = client.delete(f"/source-systems/{context.source_id}/permanent")
        assert response.status_code == 204, response.text
        with SessionLocal() as db, db.begin():
            db.execute(delete(Domain).where(Domain.id.in_(ids)))


def test_available_domains_require_a_current_included_mapping(mapped):
    # An empty mapping, excluded catalog and unrelated live catalog cannot create selectable domain rows.
    client, context, ids = mapped
    response = client.get(
        f"/source-systems/{context.source_id}/marketplace-catalogs/available"
    )
    assert response.status_code == 200, response.text
    assert response.json()["eligible_domain_ids"] == [ids[0]]
    assert response.json()["catalogs_by_domain"] == {str(ids[0]): ["customer_prod"]}
    assert set(response.json()["catalogs"]) == {
        "customer_prod",
        "finance_private",
        "unassigned",
    }
    settings = client.get(
        f"/source-systems/{context.source_id}/marketplace-catalogs"
    ).json()
    assert set(ids).issubset({row["domain_id"] for row in settings["domains"]})


def test_source_default_and_unpublished_mappings_do_not_expose_domains(mapped):
    # A source's inherited business domain and unpublished choices cannot replace an explicit catalog mapping.
    client, context, ids = mapped
    with SessionLocal() as db, db.begin():
        source = db.get_one(SourceSystem, context.source_id)
        source.data_domain_id = ids[0]
        source.active_scan_policy_id = None
        draft = ScanPolicy(
            source_system_id=context.source_id, version=988, status="draft"
        )
        db.add(draft)
        db.flush()
        draft_id = draft.id
        db.add(
            ScanScopeRule(
                source_system_id=context.source_id,
                policy_id=draft_id,
                name="Included customers",
                kind="catalog",
                match="glob",
                pattern="customer_*",
                action="include",
                enabled=True,
            )
        )
    path = f"/source-systems/{context.source_id}/marketplace-catalogs/available"
    assert client.get(path).json()["eligible_domain_ids"] == []
    with SessionLocal() as db, db.begin():
        db.get_one(ScanPolicy, draft_id).status = "published"
        db.flush()
        db.get_one(SourceSystem, context.source_id).active_scan_policy_id = draft_id
    assert client.get(path).json()["eligible_domain_ids"] == []


def test_save_rejects_a_catalog_outside_the_domains_mapping(mapped):
    # A forged request cannot assign a live catalog from a different or excluded mapping.
    client, context, ids = mapped
    path = f"/source-systems/{context.source_id}/marketplace-catalogs"
    settings = client.get(path).json()
    row = next(row for row in settings["domains"] if row["domain_id"] == ids[0])
    row["within_domain"] = "finance_private"
    rejected = client.put(path, json=settings)
    assert rejected.status_code == 422, rejected.text
    row["within_domain"] = "customer_prod"
    accepted = client.put(path, json=settings)
    assert accepted.status_code == 200, accepted.text


def test_each_domain_receives_only_its_own_included_catalogs(mapped, monkeypatch):
    # Distinct domains receive disjoint choices and explicitly excluded catalogs stay absent.
    client, context, ids = mapped
    monkeypatch.setattr(
        UnityCatalogRestClient,
        "_get",
        lambda *_args, **_kwargs: {
            "catalogs": [
                {"name": name}
                for name in ("customer_prod", "finance_public", "finance_private")
            ]
        },
    )
    response = client.get(
        f"/source-systems/{context.source_id}/marketplace-catalogs/available"
    )
    assert response.status_code == 200, response.text
    assert response.json()["catalogs_by_domain"] == {
        str(ids[0]): ["customer_prod"],
        str(ids[1]): ["finance_public"],
    }


def test_unchanged_saved_destination_survives_a_mapping_removal(mapped):
    # Mapping refreshes must not silently erase previously saved deployment configuration.
    client, context, ids = mapped
    path = f"/source-systems/{context.source_id}/marketplace-catalogs"
    settings = client.get(path).json()
    next(row for row in settings["domains"] if row["domain_id"] == ids[0])[
        "within_domain"
    ] = "customer_prod"
    saved = client.put(path, json=settings)
    assert saved.status_code == 200, saved.text
    with SessionLocal() as db, db.begin():
        db.get_one(SourceSystem, context.source_id).active_scan_policy_id = None
    retained = client.put(path, json=saved.json())
    assert retained.status_code == 200, retained.text
    assert (
        next(row for row in retained.json()["domains"] if row["domain_id"] == ids[0])[
            "within_domain"
        ]
        == "customer_prod"
    )
