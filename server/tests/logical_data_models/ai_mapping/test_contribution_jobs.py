"""Queued and in-flight authoring recheck domain settings at the worker's commit boundary."""

from unittest.mock import MagicMock

from sqlalchemy import func, select

from app.domains.feature_scope import DomainFeatureScope
from app.glossaries.ai_mapping import jobs as worker
from app.logical_data_models.ai_mapping import jobs
from app.logical_data_models.ai_mapping.model import (
    PhysicalMappingAnalysis,
    PhysicalMappingSuggestion,
)
from app.logical_data_models.ai_mapping.schemas import PhysicalCandidateBatch
from app.logical_data_models.model import LogicalEntityAssetMapping
from tests.logical_data_models.ai_mapping.test_physical_mapping_mysql import (
    World,
    analyze,
)
from tests.logical_data_models.ai_mapping.test_physical_mapping_mysql import (
    pytestmark as pytestmark,
)
from tests.logical_data_models.ai_mapping.test_physical_mapping_mysql import (
    world as world,
)


def pause(world: World) -> None:
    # A setting change commits independently while the worker has released its provider-call transaction.
    world.db.add(
        DomainFeatureScope(
            domain_id=world.model.data_domain_id,
            business_logical_modelling_enabled=False,
        )
    )
    world.db.commit()


def test_queued_authoring_stops_before_provider_use(world, monkeypatch):
    # Earlier admission is not a grant to author after an administrator pauses contributions.
    response = world.client.post(world.root, json={"asset_id": world.assets[0].id})
    assert response.status_code == 202
    pause(world)
    provider = MagicMock()
    monkeypatch.setattr(jobs, "generation_provider", lambda _settings: provider)
    assert worker.process_next_mapping()
    provider.generate_structured_with_timeout.assert_not_called()
    result = world.client.get(f"{world.root}/{response.json()['id']}")
    assert result.status_code == 200
    assert result.json()["status"] == "failed"
    assert result.json()["failure_code"] == "authorization_changed"
    assert result.json()["suggestions"] == []


def test_in_flight_result_cannot_commit_after_pause(world, monkeypatch):
    # A completed provider response must not persist proposals or mark the batch completed after a restriction.
    response = world.client.post(world.root, json={"asset_id": world.assets[0].id})
    assert response.status_code == 202
    provider = MagicMock()

    def generate(**_kwargs):
        # The catalogue may change during external generation, so final persistence rechecks its scopes.
        pause(world)
        return PhysicalCandidateBatch.model_validate(
            {
                "suggestions": [
                    {
                        "logical_kind": "logical_entity",
                        "logical_id": world.entity.id,
                        "asset_id": world.assets[1].id,
                        "reason": "Same meaning",
                    }
                ]
            }
        )

    provider.generate_structured_with_timeout.side_effect = generate
    monkeypatch.setattr(jobs, "generation_provider", lambda _settings: provider)
    assert worker.process_next_mapping()
    world.db.expire_all()
    row = world.db.get(PhysicalMappingAnalysis, response.json()["id"])
    assert row.status == "failed"
    assert row.failure_code == "authorization_changed"
    assert row.completed_batches == 0
    assert (
        world.db.scalar(
            select(func.count())
            .select_from(PhysicalMappingSuggestion)
            .where(PhysicalMappingSuggestion.analysis_id == row.id)
        )
        == 0
    )
    assert not world.db.scalar(
        select(LogicalEntityAssetMapping.id).where(
            LogicalEntityAssetMapping.logical_entity_id == world.entity.id
        )
    )


def test_existing_review_can_be_declined_but_cannot_be_accepted(world, monkeypatch):
    # Safe-stop decline changes no canonical mappings, and readable proposal evidence remains available.
    root, result = analyze(world, monkeypatch)
    pause(world)
    identity = result["suggestions"][0]["id"]
    denied = world.client.post(f"{root}/suggestions/{identity}/accept")
    assert denied.status_code == 403, denied.text
    retained = world.client.get(root).json()
    assert retained["suggestions"][0]["status"] == "pending"
    declined = world.client.post(f"{root}/suggestions/{identity}/decline")
    assert declined.status_code == 200, declined.text
    assert declined.json()["status"] == "declined"
