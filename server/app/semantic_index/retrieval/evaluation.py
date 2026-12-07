"""Offline synthetic plumbing comparison, not a production semantic-quality claim."""

import argparse
import asyncio
import json
import math
from pathlib import Path
from statistics import mean
from typing import Literal

from pydantic import Field

from app.semantic_index.model import SemanticEntityType as Entity

from .fakes import synthetic_service
from .repository import Identity, Link
from .schemas import (
    Contract,
    Id,
    LoadedEntity,
    Mode,
    RelationshipEvidence,
    RetrievalContext,
    RetrievalRequest,
)
from .settings import RetrievalSettings

DEFAULT_DATASET = (
    Path(__file__).resolve().parents[3] / "tests/fixtures/retrieval-evaluation.json"
)
DEFAULT_OUTPUT = (
    Path(__file__).resolve().parents[3] / "test-results/retrieval-evaluation.json"
)


class ExpectedRelevance(Contract):
    entity_type: Entity
    entity_id: Id
    grade: int = Field(ge=0, le=3)


class EvaluationCase(Contract):
    case_id: str
    query: str
    allowed_entity_types: tuple[Entity, ...]
    authorization_scenario: Literal["public", "private_hidden"]
    relevant_entities: tuple[ExpectedRelevance, ...]
    notes: str | None = None


class HiddenIdentity(Contract):
    entity_type: Entity
    entity_id: Id


class DatasetLink(Contract):
    source_type: Entity
    source_id: Id
    target_type: Entity
    target_id: Id
    relationship_type: str
    direction: Literal["outgoing", "incoming"]


class Dataset(Contract):
    dataset_id: str
    entities: tuple[LoadedEntity, ...]
    hidden_entities: tuple[HiddenIdentity, ...]
    links: tuple[DatasetLink, ...]
    cases: tuple[EvaluationCase, ...]


def load_dataset(path: Path = DEFAULT_DATASET) -> Dataset:
    return Dataset.model_validate_json(path.read_text())


def relevance_metrics(
    actual: tuple[Identity, ...], expected: tuple[ExpectedRelevance, ...]
) -> dict[str, float | None]:
    """Recall counts positive grades; nDCG uses exponential gain and log2 discount."""
    grades = {(item.entity_type, item.entity_id): item.grade for item in expected}
    relevant = {identity for identity, grade in grades.items() if grade > 0}
    selected = actual[:10]
    dcg = sum(
        (2 ** grades.get(identity, 0) - 1) / math.log2(rank + 1)
        for rank, identity in enumerate(selected, 1)
    )
    ideal = sum(
        (2**grade - 1) / math.log2(rank + 1)
        for rank, grade in enumerate(sorted(grades.values(), reverse=True)[:10], 1)
    )
    return {
        "recall_at_10": len(set(selected) & relevant) / len(relevant)
        if relevant
        else None,
        "ndcg_at_10": dcg / ideal if ideal else None,
        "mrr": next(
            (
                1 / rank
                for rank, identity in enumerate(selected, 1)
                if identity in relevant
            ),
            0.0,
        )
        if relevant
        else None,
    }


async def service_for_dataset(dataset: Dataset, settings: RetrievalSettings):
    hidden = frozenset(
        (item.entity_type, item.entity_id) for item in dataset.hidden_entities
    )
    links = tuple(
        Link(
            (item.target_type, item.target_id),
            RelationshipEvidence(
                source_entity_type=item.source_type,
                source_entity_id=item.source_id,
                relationship_type=item.relationship_type,
                direction=item.direction,
                seed_rank=1,
                weight=1,
            ),
        )
        for item in dataset.links
    )
    return await synthetic_service(
        dataset.entities, links, hidden=hidden, settings=settings
    )


async def run_evaluation(
    dataset: Dataset, settings: RetrievalSettings | None = None
) -> dict[str, object]:
    settings = settings or RetrievalSettings()
    service = await service_for_dataset(dataset, settings)
    hidden = frozenset(
        (item.entity_type, item.entity_id) for item in dataset.hidden_entities
    )
    report: dict[str, object] = {
        "dataset_id": dataset.dataset_id,
        "scoring_policy_version": settings.policy_version,
        "provider": "deterministic synthetic token-hash vectors; not Qwen quality",
        "case_count": len(dataset.cases),
        "skipped_cases": [],
    }
    comparisons = {}
    for label, mode, relationships in (
        ("keyword_only", Mode.KEYWORD, False),
        ("vector_only", Mode.VECTOR, False),
        ("hybrid", Mode.HYBRID, False),
        ("hybrid_relationships", Mode.HYBRID, True),
    ):
        metrics: dict[str, list[float]] = {
            "recall_at_10": [],
            "ndcg_at_10": [],
            "mrr": [],
        }
        stages: dict[str, list[float]] = {}
        leakage = empty = 0
        elapsed: list[float] = []
        for case in dataset.cases:
            response = await service.search(
                RetrievalRequest(
                    query=case.query,
                    entity_types=case.allowed_entity_types,
                    search_mode=mode,
                    include_relationship_expansion=relationships,
                    limit=10,
                ),
                RetrievalContext(
                    principal_id=1,
                    allowed_entity_types=frozenset(case.allowed_entity_types),
                    is_administrator=True,
                ),
            )
            actual = tuple(
                (item.entity_type, item.entity_id) for item in response.results
            )
            leakage += len(set(actual) & hidden) + sum(
                identity[0] not in case.allowed_entity_types for identity in actual
            )
            empty += not actual
            for name, value in relevance_metrics(
                actual, case.relevant_entities
            ).items():
                if value is not None:
                    metrics[name].append(value)
            for name, value in response.stage_elapsed_ms.items():
                stages.setdefault(name, []).append(value)
            elapsed.append(response.elapsed_ms)
        comparisons[label] = {
            **{
                name: mean(values) if values else None
                for name, values in metrics.items()
            },
            "relevance_case_count": len(metrics["mrr"]),
            "unauthorized_leakage_count": leakage,
            "empty_result_rate": empty / len(dataset.cases) if dataset.cases else None,
            "average_elapsed_ms": mean(elapsed) if elapsed else None,
            "average_stage_latency_ms": {
                name: mean(values) for name, values in stages.items()
            },
        }
    report["comparisons"] = comparisons
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["run"])
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    report = asyncio.run(run_evaluation(load_dataset(args.dataset)))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
