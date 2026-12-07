"""Exercise revision-bound reviews without sending catalogue data to a provider."""

import asyncio
import json
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError
from sqlalchemy import Engine, inspect, select
from sqlalchemy.orm import sessionmaker

from app.agent.settings import AgentSettings
from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.data_products import review, review_worker, service
from app.data_products.review_model import DataProductReview
from app.data_products.schemas import DataProductCreate, DataProductUpdate
from app.domains.model import Domain
from app.main import app
from app.users.model import User


@pytest.mark.parametrize(
    ("assessment", "score"),
    [
        ("unavailable", 5.0),
        ("inapplicable", 5.0),
        ("assessed", None),
        ("partial", None),
    ],
)
def test_review_rejects_inconsistent_assessment_scores(
    assessment: str, score: float | None
) -> None:
    # Provider responses must not invent scores for unavailable evidence or omit assessed scores.
    with pytest.raises(ValidationError):
        review.DimensionFinding.model_validate(
            {
                "motivation": "Review the available evidence.",
                "confidence": "low",
                "criteria": [
                    {
                        "id": "purpose_and_audience",
                        "assessment": assessment,
                        "score": score,
                        "finding": "Evidence availability is recorded.",
                        "evidence_refs": [],
                    }
                ],
                "evidence_gaps": [],
                "suggested_improvements": [],
            }
        )


def test_review_calculates_provisional_score_from_partial_evidence() -> None:
    # Missing evidence retains null findings while Marketplace calculates the provisional dimension score.
    weights = review.RUBRICS["business_context"][1]
    finding = review.DimensionFinding(
        motivation="Only purpose and audience can be assessed.",
        confidence="medium",
        criteria=[
            review.ScoredCriterionFinding(
                id="purpose_and_audience",
                assessment="partial",
                score=8,
                finding="The purpose is clear but audience evidence is incomplete.",
                evidence_refs=["data_product:1"],
            ),
            *[
                review.UnscoredCriterionFinding(
                    id=key,
                    assessment="unavailable",
                    score=None,
                    finding="No evidence was supplied for this criterion.",
                    evidence_refs=[],
                )
                for key in weights
                if key != "purpose_and_audience"
            ],
        ],
        evidence_gaps=["Scope and governed business terms are unavailable."],
        suggested_improvements=[],
    )
    result, score = review.calculate_dimension(
        "business_context", finding, {"data_product:1"}
    )
    assert float(score) == 5.9
    assert result["provisional"] is True and result["confidence"] == "low"


def test_submission_and_worker_preserve_revision_history(
    committed_catalogue: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Wire the actual worker to the same isolated PostgreSQL catalogue as submissions.
    sessions = sessionmaker(committed_catalogue, expire_on_commit=False)
    monkeypatch.setattr(review, "SessionLocal", sessions)
    monkeypatch.setattr(
        review, "agent_settings", lambda: AgentSettings(api_key=SecretStr("test"))
    )
    provider = Mock()
    monkeypatch.setattr(review, "generation_provider", lambda _: provider)
    dimensions = tuple(review.RUBRICS)
    observed: list[tuple[str, str]] = []

    def generate(**kwargs: str) -> review.DimensionFinding:
        # Each call receives the original revision and only its dimension's evidence.
        payload = json.loads(kwargs["input"])
        assert (
            f"Allowed evidence_refs: {json.dumps(sorted(review.evidence_refs(payload)))}"
            in kwargs["instructions"]
        )
        dimension = next(key for key in dimensions if key in payload)
        observed.append((dimension, payload["product"]["definition"]))
        assert set(payload) == {"snapshot_at", "product", "linked_assets", dimension}
        return review.DimensionFinding(
            motivation="The proposed Product has useful evidence.",
            confidence="high",
            criteria=[
                review.ScoredCriterionFinding(
                    id=key,
                    assessment="assessed",
                    score=float(4 + dimensions.index(dimension)),
                    finding="Evidence is recorded.",
                    evidence_refs=[payload["product"]["ref"]],
                )
                for key in review.RUBRICS[dimension][1]
            ],
            evidence_gaps=[],
            suggested_improvements=[],
        )

    provider.generate_structured_with_timeout.side_effect = generate
    with sessions() as db:
        key = uuid4().hex
        owner = User(
            username=key, email=f"{key}@example.test", password="unused", role="admin"
        )
        proposer = User(
            username=f"proposer-{key}",
            email=f"proposer-{key}@example.test",
            password="unused",
            role="admin",
        )
        db.add_all([owner, proposer])
        db.flush()
        proposer_id = proposer.id
        owner_id = owner.id
        domain = Domain(name=key, description="", functional_owner_id=owner.id)
        db.add(domain)
        db.flush()
        product = service.create_data_product(
            DataProductCreate(
                name="Customer product",
                definition="Initial purpose",
                type="subject-oriented",
                update_frequency="daily",
                status="ideation",
                domain_id=domain.id,
                data_product_owner_id=owner.id,
                certification_status=False,
            ),
            db,
            owner,
        )
        assert db.scalar(select(DataProductReview.id)) is None
        service.update_data_product(
            product.id, DataProductUpdate(status="design"), db, owner
        )
        first_revision = product.last_updated
        service.update_data_product(
            product.id,
            DataProductUpdate(definition="Revised purpose", status="build"),
            db,
            proposer,
        )
        second_revision = product.last_updated
        service.update_data_product(
            product.id, DataProductUpdate(definition="Revised purpose"), db, owner
        )
        service.update_data_product(
            product.id,
            DataProductUpdate(definition="Rolled back"),
            db,
            owner,
            commit=False,
        )
        db.rollback()
    assert not observed
    for _ in range(10):
        assert review.process_next_review()
    assert not review.process_next_review()
    assert observed == [
        (dimension, definition)
        for definition in ("Initial purpose", "Revised purpose")
        for dimension in dimensions
    ]
    with sessions() as db:
        history = list(
            db.scalars(select(DataProductReview).order_by(DataProductReview.id))
        )
        assert [job.product_revision for job in history] == [
            first_revision,
            second_revision,
        ]
        assert [job.product_status for job in history] == ["design", "build"]
        assert [job.submitted_by_user_id for job in history] == [owner_id, proposer_id]
        assert all(
            job.status == "completed" and job.average_score == 6 and job.completed_at
            for job in history
        )
        # The read API exposes explanations and scoped history without returning frozen catalogue inputs.
        product_id = history[0].data_product_id
        url = f"/data-products/{product_id}/reviews"
        client = TestClient(app)
        assert client.get(url).status_code == 401
        monkeypatch.setitem(app.dependency_overrides, get_db, lambda: db)
        monkeypatch.setitem(
            app.dependency_overrides,
            get_current_user,
            lambda: db.get_one(User, owner_id),
        )
        # The Product detail adds a number for its own revision while catalogue reads keep their contract.
        detail_url = f"/data-products/{product_id}"
        assert client.get(detail_url).json()["review_score"] == 6
        response = client.get(url, params={"review_id": history[0].id, "limit": 1})
        assert response.status_code == 200, response.text
        data = response.json()
        assert data["total"] == 2
        assert data["selected"]["id"] == history[0].id
        assert data["history"][0]["id"] == history[1].id
        assert data["history"][0]["scores"] == {
            dimension: {
                "score": 4 + index,
                "motivation": "The proposed Product has useful evidence.",
                "provisional": False,
            }
            for index, dimension in enumerate(dimensions)
        }
        assert data["latest_completed"]["id"] == history[1].id
        assert len(data["dimensions"]) == 5
        assert (
            data["dimensions"][0]["criteria"][0]["finding"] == "Evidence is recorded."
        )
        assert "evidence" not in data["selected"]
        assert "evidence_refs" not in data["dimensions"][0]["criteria"][0]
        summary = client.get(url, params={"summary_only": "true"}).json()
        assert summary["latest_completed"]["average_score"] == 6
        assert summary["dimensions"] == [] and summary["history"] == []
        assert (
            client.get(url, params={"review_id": history[1].id + 1}).status_code == 404
        )

        # Progress lookup stays pinned even after a newer submission and returns no findings.
        older = client.get(
            url,
            params={
                "summary_only": "true",
                "submitted_revision": first_revision.isoformat() + "Z",
            },
        ).json()
        assert older["selected"]["id"] == history[0].id
        assert older["selected"]["dimensions_completed"] == 5
        assert older["dimensions"] == []
        polling = client.get(
            url, params={"summary_only": "true", "review_id": history[0].id}
        ).json()
        assert polling["selected"] == older["selected"]
        unmatched = client.get(
            url, params={"summary_only": "true", "published_version": "9.0.0"}
        ).json()
        assert unmatched["selected"] is None

        # A failed provider response preserves completed dimensions and leaves the average unset.
        failed_job = history[1]
        failed_job.status = "running"
        failed_job.results = failed_job.results[:2]
        failed_job.average_score = None
        failed_job.completed_at = None
        db.commit()
    provider.generate_structured_with_timeout.side_effect = TimeoutError()
    assert review.process_next_review()
    with sessions() as db:
        job = db.get_one(DataProductReview, failed_job.id)
        assert (job.status, job.error_code, job.average_score, len(job.results)) == (
            "failed",
            "provider_unavailable",
            None,
            2,
        )

        assert client.get(detail_url).json()["review_score"] is None
        # Exercise each allowed identity separately, with a non-admin owner and proposer.
        db.get_one(User, owner_id).role = "guest"
        db.get_one(User, proposer_id).role = "guest"
        key = uuid4().hex
        admin = User(
            username=f"admin-{key}",
            email=f"admin-{key}@example.test",
            password="unused",
            role="admin",
        )
        outsider = User(
            username=f"reader-{key}",
            email=f"reader-{key}@example.test",
            password="unused",
            role="guest",
        )
        db.add_all([admin, outsider])
        db.commit()
        monkeypatch.setitem(app.dependency_overrides, get_db, lambda: db)
        findings, evidence = job.results, job.evidence
        retry_url = f"{url}/{job.id}/retry"
        for actor_id, authorized in [
            (outsider.id, False),
            (admin.id, True),
            (owner_id, True),
            (proposer_id, True),
        ]:
            monkeypatch.setitem(
                app.dependency_overrides,
                get_current_user,
                lambda identity=actor_id: db.get_one(User, identity),
            )
            assert (
                client.get(url, params={"review_id": job.id}).json()["can_retry"]
                is authorized
            )
            response = client.post(retry_url)
            assert response.status_code == (204 if authorized else 403), response.text
            if authorized:
                assert client.post(retry_url).status_code == 409
                assert job.results == findings and job.evidence == evidence
                assert client.get(detail_url).json()["review_score"] is None
                assert job.error_code is None and job.status == "queued"
                if actor_id != proposer_id:
                    job.status = "failed"
                    db.commit()
        # The retry uses the original evidence and starts at the first unfinished dimension.
        assert (
            client.post(
                f"/data-products/{product_id + 1000}/reviews/{job.id}/retry"
            ).status_code
            == 404
        )
    provider.generate_structured_with_timeout.side_effect = generate
    observed.clear()
    for _ in range(3):
        assert review.process_next_review()
    assert observed == [(dimension, "Revised purpose") for dimension in dimensions[2:]]
    with sessions() as db:
        job = db.get_one(DataProductReview, failed_job.id)
        assert job.status == "completed" and job.average_score == 6
        assert client.get(detail_url).json()["review_score"] == 6
        assert job.results[:2] == findings and job.evidence == evidence


def test_review_table_identity_and_submitter_constraints(migration_catalogue) -> None:
    # A reviewed revision is unique, and deleting its submitter keeps the review.
    engine, _config = migration_catalogue
    assert any(
        constraint["column_names"] == ["data_product_id", "product_revision"]
        for constraint in inspect(engine).get_unique_constraints("data_product_review")
    )

    assert any(
        fk["constrained_columns"] == ["submitted_by_user_id"]
        and fk["referred_table"] == "users"
        and fk["options"].get("ondelete") == "SET NULL"
        for fk in inspect(engine).get_foreign_keys("data_product_review")
    )


def test_review_worker_lifespan_supervises_configured_provider(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The API owns an independent review worker only when generation and autostart are available.
    start, close = AsyncMock(), AsyncMock()
    supervisor = Mock(return_value=Mock(start=start, close=close))
    monkeypatch.setattr(review_worker, "WorkerSupervisor", supervisor)

    async def exercise() -> None:
        monkeypatch.setattr(review_worker, "agent_settings", lambda: AgentSettings())
        monkeypatch.setenv("PRODUCT_REVIEW_WORKER_AUTOSTART", "true")
        async with review_worker.product_review_worker_lifespan():
            supervisor.assert_not_called()
        monkeypatch.setattr(
            review_worker,
            "agent_settings",
            lambda: AgentSettings(api_key=SecretStr("test")),
        )
        async with review_worker.product_review_worker_lifespan():
            start.assert_awaited_once()
            close.assert_not_called()
        assert supervisor.call_args.args == ("scripts.product_review_worker",)
        close.assert_awaited_once()

    asyncio.run(exercise())
