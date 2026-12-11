"""Read advisory scores and explanations for a single Data Product."""

from datetime import UTC, datetime
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session, defer

from app.data_products.model import DataProduct
from app.data_products.review import RUBRIC_VERSION, can_retry_data_product_review
from app.data_products.review_evidence import review_glossary_visibility
from app.data_products.review_model import DataProductReview
from app.users.model import User

ReviewStatus = Literal["queued", "running", "completed", "failed"]


class ProductReviewCriterion(BaseModel):
    """One criterion's assessment and the reasoning behind it."""

    id: str
    assessment: Literal["assessed", "partial", "unavailable", "inapplicable"]
    score: float | None
    finding: str


class ProductReviewDimension(BaseModel):
    """The explanation shown when a reader expands a dimension."""

    dimension: str
    score: float
    motivation: str
    confidence: Literal["high", "medium", "low"]
    provisional: bool
    criteria: list[ProductReviewCriterion]
    evidence_gaps: list[str]
    suggested_improvements: list[str]


class ProductReviewSummary(BaseModel):
    """Identify the submitted revision so an older score remains attributable."""

    id: int
    product_revision: datetime
    product_status: str
    published_version: str | None
    status: ReviewStatus
    average_score: float | None
    completed_at: datetime | None
    dimensions_completed: int
    provisional: bool


class ProductReviewHistoryScore(BaseModel):
    """The score and concise rationale preserved for this dimension."""

    score: float
    motivation: str
    provisional: bool


class ProductReviewHistoryRow(ProductReviewSummary):
    """One revision's results for comparison without the full findings payload."""

    scores: dict[str, ProductReviewHistoryScore]


class ProductReviewPage(BaseModel):
    """Combine the sidebar summary, bounded history, and selected explanation."""

    product_name: str
    product_revision: datetime
    latest_submission: ProductReviewSummary | None
    latest_completed: ProductReviewSummary | None
    history: list[ProductReviewHistoryRow]
    total: int
    selected: ProductReviewSummary | None
    dimensions: list[ProductReviewDimension]
    can_retry: bool


def read_current_review_score(
    db: Session, product_id: int, revision: datetime
) -> float | None:
    # A detail score must describe the returned revision, even if an older review finished later.
    score = db.scalar(
        select(DataProductReview.average_score).where(
            DataProductReview.data_product_id == product_id,
            DataProductReview.product_revision == revision,
            DataProductReview.status == "completed",
        )
    )
    return float(score) if score is not None else None


def summarize(review: DataProductReview | None) -> ProductReviewSummary | None:
    # The public read model exposes findings separately from the private evidence snapshot.
    if review is None:
        return None
    return ProductReviewSummary.model_validate(
        {
            "id": review.id,
            "product_revision": review.product_revision,
            "product_status": review.product_status,
            "published_version": review.published_version,
            "status": review.status,
            "average_score": review.average_score,
            "completed_at": review.completed_at,
            "dimensions_completed": len(review.results),
            "provisional": any(
                isinstance(item, dict) and item.get("provisional") is True
                for item in review.results
            ),
        }
    )


def summarize_history(
    review: DataProductReview, *, narratives_visible: bool = True
) -> ProductReviewHistoryRow:
    # Expose only recorded scores and motivations; older findings remain independent of current evidence.
    summary = summarize(review)
    assert summary is not None
    return ProductReviewHistoryRow(
        **summary.model_dump(),
        scores={
            dimension: ProductReviewHistoryScore.model_validate(item)
            for item in review.results
            if narratives_visible
            and review.rubric_version == RUBRIC_VERSION
            and isinstance(item, dict)
            and isinstance(dimension := item.get("dimension"), str)
        },
    )


def read_reviews(
    db: Session,
    product: DataProduct,
    *,
    offset: int,
    limit: int,
    review_id: int | None,
    summary_only: bool,
    actor: User | None = None,
    submitted_revision: datetime | None = None,
    published_version: str | None = None,
) -> ProductReviewPage:
    # All reads stay within the authorized Product and order by submission, regardless of completion order.
    scope = DataProductReview.data_product_id == product.id
    ordered = (
        select(DataProductReview)
        .where(scope)
        .options(defer(DataProductReview.evidence))
        .order_by(
            DataProductReview.product_revision.desc(), DataProductReview.id.desc()
        )
    )
    if summary_only and (
        review_id is not None
        or submitted_revision is not None
        or published_version is not None
    ):
        # Poll the exact submission even after a later edit or another publisher advances the Product.
        if review_id is not None:
            ordered = ordered.where(DataProductReview.id == review_id)
        if submitted_revision is not None:
            revision = (
                submitted_revision.astimezone(UTC).replace(tzinfo=None)
                if submitted_revision.tzinfo is not None
                else submitted_revision
            )
            ordered = ordered.where(DataProductReview.product_revision == revision)
        if published_version is not None:
            # Later edits can share the release version; its first review belongs to publication.
            ordered = (
                ordered.where(DataProductReview.published_version == published_version)
                .order_by(None)
                .order_by(DataProductReview.id)
            )
        return ProductReviewPage(
            product_name=product.name,
            product_revision=product.last_updated,
            latest_submission=None,
            latest_completed=None,
            history=[],
            total=0,
            selected=summarize(db.scalar(ordered.limit(1))),
            dimensions=[],
            can_retry=False,
        )

    latest = db.scalar(ordered.limit(1))
    completed = db.scalar(
        ordered.where(DataProductReview.status == "completed").limit(1)
    )
    selected = None
    history_rows: list[DataProductReview] = []
    total = 0
    if not summary_only:
        selected = completed or latest
        if review_id is not None:
            selected = db.scalar(ordered.where(DataProductReview.id == review_id))
            if selected is None:
                raise HTTPException(404, "Data Product review not found")
        total = (
            db.scalar(select(func.count()).select_from(DataProductReview).where(scope))
            or 0
        )
        history_rows = list(db.scalars(ordered.offset(offset).limit(limit)))
    # Fetch only policy references, not whole frozen documents, and share one visibility query across this page.
    current_ids = {
        item.id
        for item in [*history_rows, *([selected] if selected else [])]
        if item.rubric_version == RUBRIC_VERSION
    }
    references = (
        list(
            db.execute(
                select(
                    DataProductReview.id,
                    DataProductReview.evidence["public_glossary_ids"],
                ).where(DataProductReview.id.in_(current_ids))
            )
        )
        if current_ids
        else []
    )
    visibility = review_glossary_visibility(
        db, [identities for _, identities in references]
    )
    visible_ids = {
        row[0] for row, visible in zip(references, visibility, strict=True) if visible
    }
    return ProductReviewPage(
        product_name=product.name,
        product_revision=product.last_updated,
        latest_submission=summarize(latest),
        latest_completed=summarize(completed),
        history=[
            summarize_history(item, narratives_visible=item.id in visible_ids)
            for item in history_rows
        ],
        total=total,
        can_retry=(
            selected is not None
            and actor is not None
            and selected.status == "failed"
            and selected.rubric_version == RUBRIC_VERSION
            and can_retry_data_product_review(
                actor, product, selected.submitted_by_user_id
            )
        ),
        selected=summarize(selected),
        dimensions=[
            ProductReviewDimension.model_validate(item) for item in selected.results
        ]
        if selected and selected.id in visible_ids
        else [],
    )
