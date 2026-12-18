"""Durable analyses, review transactions, containment and migrations on MySQL 8."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import timedelta
from threading import Barrier
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import Engine, func, inspect, select
from sqlalchemy.orm import Session, sessionmaker

from app.agent.settings import AgentSettings
from app.assets.model import (
    Asset,
    AssetAttributeType,
    AssetAttributeValue,
    AssetRelationship,
    AssetRelationshipType,
    AssetType,
)
from app.audit.model import AuditRecord
from app.business_terms.asset_mapping import BusinessTermAssetMapping
from app.business_terms.asset_mapping_service import (
    TermAssetMappingCreate,
    create_mapping,
)
from app.business_terms.models.term import BusinessTerm
from app.core.database.session import engine, get_db
from app.core.dependencies import get_catalogue_reader, get_current_user
from app.domains.model import Domain
from app.glossaries.ai_mapping import jobs, lifecycle, service
from app.glossaries.ai_mapping.context import build_context, scope_assets
from app.glossaries.ai_mapping.model import MappingAnalysis, MappingSuggestion
from app.glossaries.ai_mapping.schemas import Candidate, CandidateBatch
from app.glossaries.ai_mapping.timeouts import utc_now
from app.glossaries.model import Glossary
from app.main import app
from app.source_systems.model import SourceSystem
from app.source_systems.schemas import SourceSystemUpdate
from app.source_systems.service import update_source_system
from app.users.model import User

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL _test database",
)


@dataclass
class World:
    engine: Engine
    actor_id: int
    glossary_id: int
    term_ids: list[int]
    asset_ids: list[int]


@pytest.fixture
def world(mysql_catalogue, monkeypatch):
    # Module-owned migrated schema keeps all writes away from development application data.
    isolated, _ = mysql_catalogue
    monkeypatch.setattr(jobs, "engine", isolated)
    monkeypatch.setattr(
        jobs, "SessionLocal", sessionmaker(bind=isolated, expire_on_commit=False)
    )
    settings = AgentSettings(api_key=SecretStr("test-only"))
    monkeypatch.setattr(service, "agent_settings", lambda: settings)
    monkeypatch.setattr(jobs, "agent_settings", lambda: settings)
    with Session(isolated, expire_on_commit=False) as db:
        actor = User(
            username="mapper_" + uuid4().hex,
            password="unused",
            email=uuid4().hex + "@example.test",
            role="admin",
        )
        db.add(actor)
        db.flush()
        domain = Domain(
            name="Customers",
            description="Customer domain meaning",
            functional_owner_id=actor.id,
        )
        db.add(domain)
        db.flush()
        glossary = Glossary(
            name="Customer glossary",
            description="Business definitions",
            domain_id=domain.id,
            glossary_owner_id=actor.id,
        )
        source = SourceSystem(
            code="mapper_" + uuid4().hex,
            source_type="mysql",
            name="Mapper source " + uuid4().hex,
            data_domain_id=domain.id,
        )
        db.add_all([glossary, source])
        db.flush()
        kinds = {t.code: t.id for t in db.scalars(select(AssetType))}
        assets = [
            Asset(
                name=name,
                description="Customer identifier meaning",
                asset_type_id=kinds[kind],
                source_system_id=source.id,
                external_qualified_name=name,
                metadata_json={
                    "sample_values": ["SECRET"],
                    "connection_string": "SECRET",
                },
            )
            for name, kind in [
                ("Database", "database"),
                ("Schema", "schema"),
                ("Table", "table"),
                ("Identifier", "column"),
                ("Unrelated", "column"),
            ]
        ]
        terms = [
            BusinessTerm(
                name=f"Customer {i}",
                definition="The customer identifier",
                glossary_id=glossary.id,
                business_term_owner_id=actor.id,
            )
            for i in range(2)
        ]
        db.add_all([*assets, *terms])
        db.flush()
        contains = db.scalar(
            select(AssetRelationshipType.id).where(
                AssetRelationshipType.code == "contains"
            )
        )
        db.add_all(
            [
                AssetRelationship(
                    relationship_type_id=contains,
                    source_asset_id=assets[a].id,
                    target_asset_id=assets[b].id,
                )
                for a, b in [(0, 1), (1, 2), (2, 3)]
            ]
        )
        # The real data_type catalogue attribute is used when one exists in seed data.
        actual = db.scalar(
            select(AssetAttributeType).where(
                AssetAttributeType.asset_type_id == kinds["column"],
                AssetAttributeType.code == "data_type",
            )
        )
        if actual is not None:
            db.add(
                AssetAttributeValue(
                    asset_id=assets[3].id,
                    asset_type_id=kinds["column"],
                    attribute_type_id=actual.id,
                    data_type="string",
                    position=0,
                    value_string="varchar",
                )
            )
        db.commit()
        return World(
            isolated,
            actor.id,
            glossary.id,
            [t.id for t in terms],
            [a.id for a in assets],
        )


def analyze(world, monkeypatch):
    # Mock only the provider: scope, authorization, audit and persistence stay real.
    with Session(world.engine, expire_on_commit=False) as db:
        actor = db.get(User, world.actor_id)
        assert actor is not None
        queued = service.enqueue(db, world.glossary_id, world.asset_ids[0], actor)
    provider = MagicMock()
    provider.generate_structured_with_timeout.return_value = CandidateBatch(
        suggestions=[
            Candidate(
                business_term_id=t,
                asset_id=world.asset_ids[3],
                reason="The description identifies the customer identifier.",
            )
            for t in world.term_ids
        ]
    )
    monkeypatch.setattr(jobs, "generation_provider", lambda _settings: provider)
    assert jobs.process_next_mapping()
    with Session(world.engine) as db:
        actor = db.get(User, world.actor_id)
        assert actor is not None
        result = service.read(db, world.glossary_id, queued.id, actor)
        assert result.status == "completed"
        assert (
            db.scalar(
                select(func.count())
                .select_from(BusinessTermAssetMapping)
                .where(BusinessTermAssetMapping.business_term_id.in_(world.term_ids))
            )
            == 0
        )
        return result


def test_supervised_worker_consumes_term_asset_analysis(
    world, supervised_mapping_worker
):
    # A standalone API launch needs no extra operator-started mapper process.
    with Session(world.engine, expire_on_commit=False) as db:
        actor = db.get_one(User, world.actor_id)
        queued = service.enqueue(db, world.glossary_id, world.asset_ids[0], actor)
    supervised_mapping_worker(world.engine, MappingAnalysis, queued.id)


def test_status_read_expires_queue_without_worker(world):
    with Session(world.engine, expire_on_commit=False) as db:
        actor = db.get_one(User, world.actor_id)
        queued = service.enqueue(db, world.glossary_id, world.asset_ids[0], actor)
        row = db.get_one(MappingAnalysis, queued.id)
        row.created_at = utc_now() - timedelta(seconds=61)
        db.commit()
        result = service.read(db, world.glossary_id, queued.id, actor)
        assert result.status == "failed"
        assert result.failure_code == "queue_timeout"
        assert result.completed_at is not None
    with Session(world.engine) as db:
        assert db.get_one(MappingAnalysis, queued.id).failure_code == "queue_timeout"


def test_expired_execution_keeps_committed_proposals(world, monkeypatch):
    result = analyze(world, monkeypatch)
    with Session(world.engine) as db:
        row = db.get_one(MappingAnalysis, result.id)
        row.status = "running"
        row.started_at = utc_now() - timedelta(seconds=21)
        db.commit()
        actor = db.get_one(User, world.actor_id)
        expired = service.read(db, world.glossary_id, result.id, actor)
        assert expired.status == "incomplete"
        assert expired.failure_code == "execution_timeout"
        assert [s.id for s in expired.suggestions] == [s.id for s in result.suggestions]
        assert not lifecycle.lock_analysis(db, row)


def test_context_and_scope(world):
    # Explicit edges include schema descendants and ignore unrelated same-source columns.
    with Session(world.engine) as db:
        actor = db.get(User, world.actor_id)
        assert actor is not None
        # Logical concepts in a mixed Glossary are ineligible for direct Asset proposals.
        db.add_all(
            [
                BusinessTerm(
                    name=label,
                    definition="Has a logical representation.",
                    glossary_id=world.glossary_id,
                    business_term_owner_id=actor.id,
                    kind=kind,
                )
                for kind, label in (
                    ("business_object", "Customer object"),
                    ("business_attribute", "Customer attribute"),
                )
            ]
        )
        db.flush()
        context = build_context(db, world.glossary_id, world.asset_ids[0], actor)
        assert set(context.terms) == set(world.term_ids)
        assert set(context.assets) == set(world.asset_ids[2:4])
        domains = context.glossary["domains"]
        assert isinstance(domains, list)
        assert domains[0]["description"] == "Customer domain meaning"
        assert context.assets[world.asset_ids[3]]["data_type"] == "varchar"
        assert "SECRET" not in str(context)
        parents = context.assets[world.asset_ids[3]]["parents"]
        assert isinstance(parents, list)
        assert {p["id"] for p in parents} == set(world.asset_ids[:3])
        _, nodes = scope_assets(db, world.asset_ids[2])
        assert set(nodes) == set(world.asset_ids[2:4])
        # Arbitrary discovered JSON may contain defaults or samples and must stay unread.
        assert all("metadata_json" in inspect(node).unloaded for node in nodes.values())
        with pytest.raises(HTTPException) as error:
            scope_assets(db, world.asset_ids[3])
        assert error.value.status_code == 422


@pytest.mark.parametrize("unassigned", [False, True])
def test_domain_change_blocks_enqueue_context_and_direct_link(world, unassigned):
    # Full administrator authority cannot turn an unknown or different Source domain into Term ownership.
    with Session(world.engine) as db:
        actor = db.get_one(User, world.actor_id)
        asset = db.get_one(Asset, world.asset_ids[0])
        source = db.get_one(SourceSystem, asset.source_system_id)
        foreign = Domain(
            name="Other " + uuid4().hex,
            description="Other governance",
            functional_owner_id=actor.id,
        )
        db.add(foreign)
        db.flush()
        # Managed Source changes also refresh persisted inherited Asset assignments.
        update_source_system(
            source.id,
            SourceSystemUpdate(data_domain_id=None if unassigned else foreign.id),
            db,
            actor,
        )
        for operation in (
            lambda: service.enqueue(db, world.glossary_id, asset.id, actor),
            lambda: build_context(db, world.glossary_id, asset.id, actor),
            lambda: create_mapping(
                db,
                actor,
                world.term_ids[0],
                TermAssetMappingCreate(asset_id=world.asset_ids[3]),
            ),
        ):
            with pytest.raises(HTTPException) as error:
                operation()
            assert error.value.status_code == 422
            db.rollback()
        assert (
            db.scalar(
                select(func.count())
                .select_from(BusinessTermAssetMapping)
                .where(BusinessTermAssetMapping.business_term_id.in_(world.term_ids))
            )
            == 0
        )


def test_asset_editor_lists_links_created_and_removed_by_term_endpoints(world):
    # The Asset editor sees canonical mappings across independent HTTP requests.
    with Session(world.engine, expire_on_commit=False) as db:
        actor = db.get_one(User, world.actor_id)
        asset_id = world.asset_ids[3]
        term_id = world.term_ids[0]
        term = db.get_one(BusinessTerm, term_id)
        glossary = db.get_one(Glossary, world.glossary_id)
        listing = f"/data-assets/{asset_id}/business-term-links"
        overview = f"/assets/{asset_id}/business-terms"
        write = f"/business-terms/{term_id}/asset-mappings"
        app.dependency_overrides[get_db] = lambda: db
        app.dependency_overrides[get_current_user] = lambda: actor
        try:
            client = TestClient(app)
            assert (
                client.get("/data-assets/99999999/business-term-links").status_code
                == 404
            )
            assert client.get(listing).json() == []
            created = client.post(write, json={"asset_id": asset_id})
            assert created.status_code == 201, created.text
            listed = client.get(listing)
            assert listed.status_code == 200, listed.text
            assert listed.json() == [
                {"business_term_id": term_id, "name": term.name, "can_remove": True}
            ]
            # Signed-in Overview readers see the same direct link with its glossary and definition.
            summary = {
                "business_term_id": term_id,
                "name": term.name,
                "glossary_name": glossary.name,
                "definition": term.definition,
            }
            assert client.get(overview).json() == [summary]
            app.dependency_overrides[get_catalogue_reader] = lambda: None
            glossary.status = "private"
            db.commit()
            assert client.get(f"/public{overview}").json() == []
            assert client.get(overview).json() == [summary]
            assert client.delete(f"{write}/{asset_id}").status_code == 204
            assert client.get(overview).json() == []
            assert client.get(listing).json() == []
        finally:
            app.dependency_overrides.clear()


def test_mapping_picker_uses_glossary_domain_before_pagination(world):
    # Other and unassigned Sources cannot enter picker results even for the platform administrator.
    with Session(world.engine) as db:
        actor = db.get_one(User, world.actor_id)
        other_domain = Domain(
            name="Other " + uuid4().hex,
            description="Other domain",
            functional_owner_id=actor.id,
        )
        db.add(other_domain)
        db.flush()
        foreign = SourceSystem(
            code=uuid4().hex,
            name=uuid4().hex,
            source_type="mysql",
            data_domain_id=other_domain.id,
        )
        unassigned = SourceSystem(
            code=uuid4().hex, name=uuid4().hex, source_type="mysql"
        )
        db.add_all([foreign, unassigned])
        db.flush()
        db.add(
            Asset(
                name="A foreign table",
                asset_type_id=db.get_one(Asset, world.asset_ids[2]).asset_type_id,
                source_system_id=foreign.id,
            )
        )
        db.add(
            Asset(
                name="Another unassigned table",
                asset_type_id=db.get_one(Asset, world.asset_ids[2]).asset_type_id,
                source_system_id=unassigned.id,
            )
        )
        db.commit()
        page = service.available_assets(
            db, world.glossary_id, actor, search="", offset=0, limit=1
        )
        assert page.total == 2
        assert len(page.items) == 1
        second = service.available_assets(
            db, world.glossary_id, actor, search="", offset=1, limit=1
        )
        assert {page.items[0].id, second.items[0].id} == {
            world.asset_ids[0],
            world.asset_ids[2],
        }


def test_database_scope_rejects_foreign_descendants(world):
    # A same-domain Database cannot smuggle an unassigned-source Column into analysis.
    with Session(world.engine) as db:
        actor = db.get_one(User, world.actor_id)
        unassigned = SourceSystem(
            code=uuid4().hex, name=uuid4().hex, source_type="mysql"
        )
        db.add(unassigned)
        db.flush()
        db.get_one(Asset, world.asset_ids[3]).source_system_id = unassigned.id
        db.commit()
        with pytest.raises(HTTPException) as error:
            service.enqueue(db, world.glossary_id, world.asset_ids[0], actor)
        assert error.value.status_code == 422


def test_acceptance_rechecks_source_domain_after_analysis(world, monkeypatch):
    # A previously valid proposal cannot commit after its physical source loses its governing domain.
    result = analyze(world, monkeypatch)
    with Session(world.engine) as db:
        actor = db.get_one(User, world.actor_id)
        asset = db.get_one(Asset, world.asset_ids[3])
        # Exercise the same reassignment operation as Source administration.
        assert asset.source_system_id is not None
        update_source_system(
            asset.source_system_id,
            SourceSystemUpdate(data_domain_id=None),
            db,
            actor,
        )
        with pytest.raises(HTTPException) as error:
            service.decide(
                db,
                world.glossary_id,
                result.id,
                result.suggestions[0].id,
                actor,
                "accepted",
            )
        assert error.value.status_code == 422
        db.rollback()
        assert (
            db.get_one(MappingSuggestion, result.suggestions[0].id).status == "pending"
        )
        assert (
            db.scalar(
                select(func.count())
                .select_from(BusinessTermAssetMapping)
                .where(BusinessTermAssetMapping.business_term_id.in_(world.term_ids))
            )
            == 0
        )


def test_decisions_refresh_and_api(world, monkeypatch):
    # One acceptance and one decline survive refresh, repeat requests and HTTP serialization.
    result = analyze(world, monkeypatch)
    first, second = result.suggestions
    with Session(world.engine, expire_on_commit=False) as db:
        actor = db.get(User, world.actor_id)
        assert actor is not None
        service.decide(db, world.glossary_id, result.id, first.id, actor, "accepted")
        service.decide(db, world.glossary_id, result.id, first.id, actor, "accepted")
        service.decide(db, world.glossary_id, result.id, second.id, actor, "declined")
        refreshed = service.read(db, world.glossary_id, result.id, actor)
        assert [s.status for s in refreshed.suggestions] == ["accepted", "declined"]
        assert (
            db.scalar(
                select(func.count())
                .select_from(BusinessTermAssetMapping)
                .where(BusinessTermAssetMapping.business_term_id.in_(world.term_ids))
            )
            == 1
        )
        assert (
            db.scalar(
                select(func.count())
                .select_from(AuditRecord)
                .where(AuditRecord.actor_id == str(actor.id))
            )
            or 0
        ) > 0
        app.dependency_overrides[get_db] = lambda: db
        app.dependency_overrides[get_current_user] = lambda: actor
        try:
            client = TestClient(app)
            response = client.get(
                f"/glossaries/{world.glossary_id}/ai-mapping-analyses/{result.id}"
            )
            assert response.status_code == 200, response.text
            assert [s["status"] for s in response.json()["suggestions"]] == [
                "accepted",
                "declined",
            ]
            missing = client.post(
                f"/glossaries/{world.glossary_id}/ai-mapping-analyses/{result.id}/suggestions/99999999/accept"
            )
            assert missing.status_code == 404
        finally:
            app.dependency_overrides.clear()


def test_concurrent_acceptance(world, monkeypatch):
    # Two independent transactions accepting the same proposal create exactly one assertion.
    result = analyze(world, monkeypatch)
    barrier = Barrier(2)

    def accept():
        # Separate sessions mirror two reviewers issuing concurrent HTTP requests.
        with Session(world.engine, expire_on_commit=False) as db:
            actor = db.get(User, world.actor_id)
            assert actor is not None
            barrier.wait(timeout=10)
            return service.decide(
                db,
                world.glossary_id,
                result.id,
                result.suggestions[0].id,
                actor,
                "accepted",
            ).status

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(lambda _: accept(), range(2))) == ["accepted", "accepted"]
    with Session(world.engine) as db:
        assert (
            db.scalar(
                select(func.count())
                .select_from(BusinessTermAssetMapping)
                .where(BusinessTermAssetMapping.business_term_id.in_(world.term_ids))
            )
            == 1
        )


def test_permission_changes_are_rechecked(world, monkeypatch):
    # A queued permission snapshot never authorizes a later decision.
    result = analyze(world, monkeypatch)
    with Session(world.engine, expire_on_commit=False) as db:
        actor = db.get(User, world.actor_id)
        assert actor is not None
        actor.role = "guest"
        db.commit()
        with pytest.raises(HTTPException) as error:
            service.decide(
                db,
                world.glossary_id,
                result.id,
                result.suggestions[0].id,
                actor,
                "accepted",
            )
        assert error.value.status_code == 403


def test_atomic_rollback_and_existing_link(world, monkeypatch):
    # A failed decision commit cannot leave a canonical mapping behind.
    result = analyze(world, monkeypatch)
    first = result.suggestions[0]
    with Session(world.engine, expire_on_commit=False) as db:
        actor = db.get(User, world.actor_id)
        assert actor is not None
        original_commit = db.commit

        def fail_commit():
            # A storage failure after canonical insertion exercises the outer transaction.
            raise RuntimeError("simulated commit failure")

        monkeypatch.setattr(db, "commit", fail_commit)
        with pytest.raises(RuntimeError, match="simulated"):
            service.decide(
                db, world.glossary_id, result.id, first.id, actor, "accepted"
            )
        db.rollback()
        monkeypatch.setattr(db, "commit", original_commit)
        assert (
            db.scalar(
                select(func.count())
                .select_from(BusinessTermAssetMapping)
                .where(
                    BusinessTermAssetMapping.business_term_id == first.business_term_id
                )
            )
            == 0
        )
        pending = db.get(MappingSuggestion, first.id)
        assert pending is not None and pending.status == "pending"
        # A link created independently after analysis is an idempotent acceptance.
        from app.business_terms.asset_mapping_service import (
            TermAssetMappingCreate,
            create_mapping,
        )

        create_mapping(
            db,
            actor,
            first.business_term_id,
            TermAssetMappingCreate(asset_id=first.asset_id),
        )
        service.decide(db, world.glossary_id, result.id, first.id, actor, "accepted")
        assert (
            db.scalar(
                select(func.count())
                .select_from(BusinessTermAssetMapping)
                .where(
                    BusinessTermAssetMapping.business_term_id == first.business_term_id
                )
            )
            == 1
        )


def test_worker_transaction_boundary_and_fabricated_ids(world, monkeypatch):
    # The real Session must release its read transaction before the network boundary.
    with Session(world.engine, expire_on_commit=False) as db:
        actor = db.get(User, world.actor_id)
        assert actor is not None
        queued = service.enqueue(db, world.glossary_id, world.asset_ids[2], actor)
        row = db.get(MappingAnalysis, queued.id)
        assert row is not None
        provider = MagicMock()

        def generate(**_kwargs):
            # Return a valid proposal alongside an unrelated Asset from the same Source system.
            assert not db.in_transaction()
            return CandidateBatch(
                suggestions=[
                    Candidate(
                        business_term_id=world.term_ids[0],
                        asset_id=a,
                        reason="Identifier meaning",
                    )
                    for a in world.asset_ids[3:5]
                ]
            )

        provider.generate_structured_with_timeout.side_effect = generate
        monkeypatch.setattr(jobs, "generation_provider", lambda _settings: provider)
        jobs.run_analysis(db, row, lambda: False)
        assert row.status == "incomplete"
        assert row.failure_code == "invalid_candidate_ids"
        proposals = list(
            db.scalars(
                select(MappingSuggestion).where(MappingSuggestion.analysis_id == row.id)
            )
        )
        assert [p.asset_id for p in proposals] == [world.asset_ids[3]]


def test_lost_worker_retains_committed_proposals(world, monkeypatch):
    # Recovery finalizes interrupted work rather than regenerating or deleting review history.
    result = analyze(world, monkeypatch)
    with Session(world.engine) as db:
        row = db.get(MappingAnalysis, result.id)
        assert row is not None
        row.status = "running"
        db.commit()
    assert not jobs.process_next_mapping()
    with Session(world.engine) as db:
        row = db.get(MappingAnalysis, result.id)
        assert row is not None
        assert row.status == "incomplete"
        assert row.failure_code == "worker_lost"
        assert (
            db.scalar(
                select(func.count())
                .select_from(MappingSuggestion)
                .where(MappingSuggestion.analysis_id == row.id)
            )
            == 2
        )


def test_database_scope_crosses_non_candidate_containers(world):
    # A View is context, while its explicitly contained Columns remain mapping candidates.
    with Session(world.engine, expire_on_commit=False) as db:
        actor = db.get(User, world.actor_id)
        selected = db.get(Asset, world.asset_ids[0])
        assert actor is not None and selected is not None
        kinds = {t.code: t.id for t in db.scalars(select(AssetType))}
        view = Asset(
            name="Customer view",
            asset_type_id=kinds["view"],
            source_system_id=selected.source_system_id,
        )
        column = Asset(
            name="View customer identifier",
            asset_type_id=kinds["column"],
            source_system_id=selected.source_system_id,
        )
        db.add_all([view, column])
        db.flush()
        contains = db.scalar(
            select(AssetRelationshipType.id).where(
                AssetRelationshipType.code == "contains"
            )
        )
        db.add_all(
            [
                AssetRelationship(
                    relationship_type_id=contains,
                    source_asset_id=parent,
                    target_asset_id=child,
                )
                for parent, child in [(selected.id, view.id), (view.id, column.id)]
            ]
        )
        db.commit()
        context = build_context(db, world.glossary_id, selected.id, actor)
        assert column.id in context.assets
        assert view.id not in context.assets
        parents = context.assets[column.id]["parents"]
        assert isinstance(parents, list)
        assert view.id in {p["id"] for p in parents}


def test_clear_removes_review_only_and_keeps_other_runs(world, monkeypatch):
    # Accepted assertions survive cleanup; another saved analysis keeps its full independent review.
    first = analyze(world, monkeypatch)
    second = analyze(world, monkeypatch)
    with Session(world.engine, expire_on_commit=False) as db:
        actor = db.get(User, world.actor_id)
        assert actor is not None
        service.decide(
            db, world.glossary_id, first.id, first.suggestions[0].id, actor, "accepted"
        )
        service.decide(
            db, world.glossary_id, first.id, first.suggestions[1].id, actor, "declined"
        )
        receipts_before = db.scalar(select(func.count()).select_from(AuditRecord)) or 0
        service.remove(db, world.glossary_id, first.id, actor)
        assert db.get(MappingAnalysis, first.id) is None
        assert (
            db.scalar(
                select(func.count())
                .select_from(MappingSuggestion)
                .where(MappingSuggestion.analysis_id == first.id)
            )
            == 0
        )
        assert (
            db.scalar(
                select(func.count())
                .select_from(BusinessTermAssetMapping)
                .where(BusinessTermAssetMapping.business_term_id.in_(world.term_ids))
            )
            == 1
        )
        assert (
            len(service.read(db, world.glossary_id, second.id, actor).suggestions) == 2
        )
        assert (
            db.scalar(select(func.count()).select_from(AuditRecord)) or 0
        ) > receipts_before
        with pytest.raises(HTTPException) as missing:
            service.read(db, world.glossary_id, first.id, actor)
        assert missing.value.status_code == 404
        app.dependency_overrides[get_db] = lambda: db
        app.dependency_overrides[get_current_user] = lambda: actor
        try:
            response = TestClient(app).delete(
                f"/glossaries/{world.glossary_id}/ai-mapping-analyses/{second.id}"
            )
            assert response.status_code == 204, response.text
            assert response.content == b""
        finally:
            app.dependency_overrides.clear()


@pytest.mark.parametrize("status", ["queued", "running"])
def test_clear_stops_active_jobs(world, monkeypatch, status):
    # A missing worker must never prevent an authorized reviewer from resetting a run.
    result = analyze(world, monkeypatch)
    with Session(world.engine) as db:
        actor = db.get(User, world.actor_id)
        row = db.get(MappingAnalysis, result.id)
        assert actor is not None and row is not None
        row.status = status
        db.flush()
        service.remove(db, world.glossary_id, result.id, actor)
        assert db.get(MappingAnalysis, result.id) is None


@pytest.mark.parametrize("provider_failure", [False, True])
def test_clear_during_generation_discards_response(
    world, monkeypatch, provider_failure
):
    # Clearing on another connection cannot resurrect proposals or update a deleted run.
    from app.agent.providers import IncompleteGenerationError

    with Session(world.engine, expire_on_commit=False) as db:
        actor = db.get(User, world.actor_id)
        assert actor is not None
        queued = service.enqueue(db, world.glossary_id, world.asset_ids[2], actor)
        row = db.get(MappingAnalysis, queued.id)
        assert row is not None
        jobs.start_analysis(row)
        db.commit()
        provider = MagicMock()

        def generate(**_kwargs):
            assert not db.in_transaction()
            with Session(world.engine) as reviewer:
                user = reviewer.get(User, world.actor_id)
                assert user is not None
                service.remove(reviewer, world.glossary_id, queued.id, user)
            if provider_failure:
                raise IncompleteGenerationError("incomplete")
            return CandidateBatch(
                suggestions=[
                    Candidate(
                        business_term_id=world.term_ids[0],
                        asset_id=world.asset_ids[3],
                        reason="Identifier meaning",
                    )
                ]
            )

        provider.generate_structured_with_timeout.side_effect = generate
        monkeypatch.setattr(jobs, "generation_provider", lambda _settings: provider)
        monkeypatch.setattr(
            jobs,
            "batches",
            lambda *_args: (
                [([world.term_ids[0]], [world.asset_ids[3]], "metadata")] * 2
            ),
        )
        jobs.run_analysis(db, row, lambda: False)
        assert provider.generate_structured_with_timeout.call_count == 1
        assert (
            db.scalar(select(MappingAnalysis.id).where(MappingAnalysis.id == queued.id))
            is None
        )
        assert (
            db.scalar(
                select(MappingSuggestion.id).where(
                    MappingSuggestion.analysis_id == queued.id
                )
            )
            is None
        )


def test_clear_checks_permissions_and_can_remove_archived_scope(world, monkeypatch):
    # Cleanup has current write authority, but does not require an Asset to remain a mapping candidate.
    result = analyze(world, monkeypatch)
    with Session(world.engine, expire_on_commit=False) as db:
        actor = db.get(User, world.actor_id)
        assert actor is not None
        actor.role = "guest"
        db.flush()
        with pytest.raises(HTTPException) as denied:
            service.remove(db, world.glossary_id, result.id, actor)
        assert denied.value.status_code == 403
        db.rollback()
        actor = db.get(User, world.actor_id)
        assert actor is not None
        with pytest.raises(HTTPException) as missing:
            service.remove(db, world.glossary_id, result.id + 9999999, actor)
        assert missing.value.status_code == 404
        asset = db.get(Asset, world.asset_ids[0])
        assert asset is not None
        asset.status = "archived"
        db.commit()
        service.remove(db, world.glossary_id, result.id, actor)
        assert db.get(MappingAnalysis, result.id) is None


def test_clear_rolls_back_proposals_and_analysis_together(world, monkeypatch):
    # A failed storage commit never leaves a partially cleared review behind.
    result = analyze(world, monkeypatch)
    with Session(world.engine, expire_on_commit=False) as db:
        actor = db.get(User, world.actor_id)
        assert actor is not None

        def fail_commit():
            # Simulate storage failure after both child and parent deletions have been staged.
            raise RuntimeError("cleanup commit failed")

        monkeypatch.setattr(db, "commit", fail_commit)
        with pytest.raises(RuntimeError, match="cleanup commit failed"):
            service.remove(db, world.glossary_id, result.id, actor)
        db.rollback()
    with Session(world.engine) as db:
        assert db.get(MappingAnalysis, result.id) is not None
        assert (
            db.scalar(
                select(func.count())
                .select_from(MappingSuggestion)
                .where(MappingSuggestion.analysis_id == result.id)
            )
            == 2
        )
