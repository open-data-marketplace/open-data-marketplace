"""Pure graph safety, deterministic explanations and public request bounds."""

from unittest.mock import MagicMock, patch

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.classifications.definitions import ClassificationTargetType as Kind
from app.classifications.model import Classification, ClassificationAssignment
from app.classifications.schemas import AssignmentPatch, BatchRequest
from app.classifications.schemas import TargetReference as Target
from app.classifications.service import (
    MAX_SOURCES,
    ClassificationService,
    calculate,
    load_graph,
)
from app.users.model import User


def target(identity: int, kind: Kind = Kind.DATA_ASSET) -> Target:
    # Pure graph fixtures do not invent database rows or SQLite substitutes.
    return Target(target_type=kind, target_id=identity)


def decision(identity: int, rank: int) -> ClassificationAssignment:
    # Associate canonical level metadata explicitly, just as the eager repository does.
    row = ClassificationAssignment(
        target_type=Kind.DATA_ASSET.value,
        target_id=identity,
        classification_id=rank,
        created_by=1,
    )
    row.classification = Classification(
        id=rank,
        code=("PUBLIC", "INTERNAL", "CONFIDENTIAL", "HIGHLY_CONFIDENTIAL")[rank - 1],
        name="unused",
        rank=rank,
    )
    return row


def test_corrupt_cycle_fails_safely() -> None:
    # A malformed graph cannot return partial or falsely unclassified results.
    first, second = target(1), target(2)
    with pytest.raises(HTTPException) as error:
        calculate(
            {first, second}, {(first, second), (second, first)}, {first: decision(1, 4)}
        )
    assert error.value.status_code == 409


def test_duplicate_paths_choose_shortest_stable_supported_path() -> None:
    # One highest origin appears once, even when a diamond offers several valid routes.
    source, left, right, leaf = map(target, range(1, 5))
    edges = {(source, left), (source, right), (left, leaf), (right, leaf)}
    for ordered in (
        edges,
        set(reversed(sorted(edges, key=lambda edge: edge[0].target_id))),
    ):
        result = calculate(
            {source, left, right, leaf}, ordered, {source: decision(1, 4)}
        )
        assert result[leaf].paths == {source: (source, left, leaf)}
        assert result[leaf].level.rank == 4


def test_source_count_is_bounded_and_reported() -> None:
    # Highest-source fan-in cannot make the response grow without a visible truncation indicator.
    leaf = target(9999)
    sources = {target(i) for i in range(1, MAX_SOURCES + 3)}
    rows = {source: decision(source.target_id, 4) for source in sources}
    result = calculate(sources | {leaf}, {(source, leaf) for source in sources}, rows)[
        leaf
    ]
    assert result.truncated and len(result.paths) == MAX_SOURCES
    assert list(sorted(row.target_id for row in result.paths)) == list(
        range(1, MAX_SOURCES + 1)
    )


def test_frontier_limits_fail_before_partial_results() -> None:
    # Explicit graph limits apply even when called outside the HTTP request layer.
    db = MagicMock(spec=Session)
    first, second = target(1), target(2)
    with (
        patch("app.classifications.repository.MAX_NODES", 1),
        patch(
            "app.classifications.repository.inheritance_edges",
            return_value=[(second, first)],
        ),
    ):
        with pytest.raises(HTTPException) as error:
            load_graph(db, {first}, reverse=True)
    assert error.value.status_code == 413


@pytest.mark.parametrize(
    "operation",
    [
        "assign_classification",
        "update_classification",
        "remove_classification",
        "impact_preview",
    ],
)
def test_service_entry_points_require_administrator(operation: str) -> None:
    # Domain services cannot be used as an alternate bypass around route dependencies.
    db = MagicMock(spec=Session)
    actor = User(
        id=1,
        username="reader",
        password="unused",
        email="reader@example.test",
        role="guest",
    )
    service = ClassificationService(db, actor)
    arguments = {
        "assign_classification": (MagicMock(),),
        "update_classification": (1, MagicMock(), 1),
        "remove_classification": (1, 1),
        "impact_preview": (MagicMock(),),
    }
    with pytest.raises(HTTPException) as error:
        getattr(service, operation)(*arguments[operation])
    assert error.value.status_code == 403
    assert db.mock_calls == []


def test_disabled_users_and_unbounded_service_batches_rejected() -> None:
    # Checked contexts reject suspension, and the service enforces bounds independently of Pydantic.
    db = MagicMock(spec=Session)
    actor = User(
        id=1,
        username="admin",
        password="unused",
        email="admin@example.test",
        role="admin",
        is_disabled=True,
    )
    with pytest.raises(HTTPException) as error:
        ClassificationService(db, actor)
    assert error.value.status_code == 403
    actor.is_disabled = False
    service = ClassificationService(db, actor)
    with pytest.raises(HTTPException) as error:
        service.get_effective_classifications([target(1)] * 101)
    assert error.value.status_code == 422
    assert db.mock_calls == []


def test_schema_immutability_and_batch_bounds() -> None:
    # PATCH cannot change the target, creator or version; malformed large batches fail before SQL.
    for fields in (
        {"classification_id": 1, "target_id": 2},
        {"classification_id": None},
        {"classification_id": 1, "created_by": 2},
    ):
        with pytest.raises(ValidationError):
            AssignmentPatch.model_validate(fields)
    with pytest.raises(ValidationError):
        BatchRequest(targets=[target(1)] * 101)


@pytest.mark.parametrize(
    "method,path,body",
    [
        ("GET", "/api/classifications", None),
        ("GET", "/api/classification-assignments", None),
        (
            "POST",
            "/api/classification-assignments",
            {"target_type": "TAG", "target_id": 1, "classification_id": 1},
        ),
        ("PATCH", "/api/classification-assignments/1", {"classification_id": 1}),
        ("DELETE", "/api/classification-assignments/1", None),
        ("GET", "/api/classifications/effective/TAG/1", None),
        (
            "POST",
            "/api/classifications/effective/batch",
            {"targets": [{"target_type": "TAG", "target_id": 1}]},
        ),
        (
            "POST",
            "/api/classifications/impact-preview",
            {"target_type": "TAG", "target_id": 1, "classification_id": 1},
        ),
    ],
)
def test_anonymous_classification_requests_are_denied(
    method: str, path: str, body: dict | None
) -> None:
    # Every endpoint shares existing authentication; no read-only classification endpoint is public.
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as client:
        response = client.request(method, path, json=body)
    assert response.status_code == 401
