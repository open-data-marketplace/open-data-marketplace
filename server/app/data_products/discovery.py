"""Bounded Data Product browsing and catalogue-wide filter counts."""

from collections.abc import Sequence
from decimal import Decimal
from typing import Literal

from fastapi import HTTPException
from sqlalchemy import ColumnElement, cast, func, or_, select
from sqlalchemy.orm import Session

from app.core.database.expressions import catalogue_text
from app.core.database.types import String
from app.data_products.catalog_projection import effective_codes, row_metadata
from app.data_products.model import DataProduct
from app.data_products.okf_assets import DataFormat
from app.data_products.schemas import (
    DataProductCatalogSummary,
    DataProductDiscoveryItem,
    DataProductDiscoveryPage,
    DataProductDomainCount,
    DataProductFacets,
    DataProductFamilyGroup,
    DataProductQualityCounts,
    DataProductQualitySummary,
    DataProductResponse,
)
from app.data_products.status import DataProductStatus
from app.data_quality.schemas import DataQualityProductAssessment
from app.domains.model import Domain
from app.tags.entity_types import TagEntityType
from app.tags.filtering import TagFilter, tag_predicate
from app.users.model import User

DataProductSort = Literal[
    "name-asc", "name-desc", "updated", "quality-high", "quality-low"
]
DataProductQualityStatus = Literal["green", "amber", "red", "unknown"]


def discover_data_products(
    db: Session,
    *,
    search: str = "",
    name_definition_only: bool = False,
    sort: DataProductSort = "name-asc",
    offset: int = 0,
    limit: int = 20,
    domain_ids: list[int] | None = None,
    statuses: list[DataProductStatus] | None = None,
    data_format: DataFormat | None = None,
    for_consumption: bool = False,
    types: Sequence[str] | None = None,
    certifications: list[bool] | None = None,
    quality_statuses: Sequence[DataProductQualityStatus] | None = None,
    tag_filter: TagFilter | None = None,
    visibility: ColumnElement[bool] | None = None,
    owner_id: int | None = None,
    include_quality: bool = True,
    publication_methods: Sequence[str] | None = None,
    classifications: Sequence[str] | None = None,
    version_scope: Literal["all", "latest_published"] = "all",
    grouped: bool = False,
    actor: User | None = None,
) -> DataProductDiscoveryPage:
    """All authenticated users retain the existing catalogue read visibility."""
    if quality_statuses and not include_quality:
        raise HTTPException(
            status_code=422,
            detail="Quality filtering is not available in this catalogue view",
        )
    if sort in {"quality-high", "quality-low"} and not include_quality:
        raise HTTPException(
            status_code=422,
            detail="Quality sorting is not available in this catalogue view",
        )
    approved = [visibility] if visibility is not None else []
    conditions = list(approved)
    if data_format is not None:
        conditions.append(DataProduct.data_format == data_format)
    if for_consumption:
        conditions.append(
            or_(
                DataProduct.data_format == "structured",
                (DataProduct.status == "published")
                & DataProduct.current_published_version.is_not(None),
            )
        )
    # Highest published major is selected among visible entries before ordinary row filters.
    # Publication history remains eligible after containment/retirement; a working successor has no release.
    if version_scope == "latest_published":
        latest = (
            select(
                DataProduct.family_id.label("family"),
                DataProduct.environment.label("environment"),
                func.max(DataProduct.major_version).label("major"),
            )
            .where(*approved, DataProduct.current_published_version.is_not(None))
            .group_by(DataProduct.family_id, DataProduct.environment)
            .subquery()
        )
        conditions.append(
            DataProduct.id.in_(
                select(DataProduct.id).join(
                    latest,
                    (DataProduct.family_id == latest.c.family)
                    & (DataProduct.environment == latest.c.environment)
                    & (DataProduct.major_version == latest.c.major),
                )
            )
        )
    if publication_methods:
        conditions.extend(
            [
                DataProduct.publication_method.in_(publication_methods),
                DataProduct.creation_method_known.is_(True),
            ]
        )
    # Personal browsing uses the assigned Data Product Owner, not favorites or domain roles.
    if owner_id is not None:
        conditions.append(DataProduct.data_product_owner_id == owner_id)
    # Narrow page rows and totals while preserving catalogue-wide facet semantics.
    if tag_filter and tag_filter.ids:
        conditions.append(
            tag_predicate(
                TagEntityType.DATA_PRODUCT, DataProduct.id.expression, tag_filter
            )
        )
    if domain_ids:
        conditions.append(DataProduct.domain_id.in_(domain_ids))
    if statuses:
        conditions.append(DataProduct.status.in_(statuses))
    if types:
        conditions.append(DataProduct.type.in_(types))
    if certifications:
        conditions.append(DataProduct.certification_status.in_(certifications))
    term = search.strip()
    if term:
        matches = [
            DataProduct.name.icontains(term, autoescape=True),
            DataProduct.definition.icontains(term, autoescape=True),
        ]
        if not name_definition_only:
            # Catalogue browsing can match metadata that selection forms do not search.
            matches.extend(
                [
                    cast(DataProduct.type, String).icontains(term, autoescape=True),
                    Domain.name.icontains(term, autoescape=True),
                    User.username.icontains(term, autoescape=True),
                    catalogue_text(
                        func.concat(User.firstname, " ", User.lastname)
                    ).icontains(term, autoescape=True),
                ]
            )
        conditions.append(or_(*matches))
    statement = (
        select(DataProduct, Domain.name, User.username, User.firstname, User.lastname)
        .join(Domain, DataProduct.domain_id == Domain.id)
        .join(User, DataProduct.data_product_owner_id == User.id)
        .where(*conditions)
    )
    # Every sort has a stable tie-breaker so consecutive pages do not repeat equal names.
    if sort == "name-desc":
        statement = statement.order_by(DataProduct.name.desc(), DataProduct.id.asc())
    elif sort == "updated":
        statement = statement.order_by(
            DataProduct.last_updated.desc(),
            DataProduct.name.asc(),
            DataProduct.id.asc(),
        )
    else:
        statement = statement.order_by(DataProduct.name.asc(), DataProduct.id.asc())
    candidate_rows: list[tuple[int, str]] = []
    models: dict[int, DataProduct] = {}
    product_details: dict[int, tuple[DataProductResponse, str, str]] = {}
    for product, domain_name, username, firstname, lastname in db.execute(
        statement
    ).all():
        models[product.id] = product
        candidate_rows.append((product.id, product.name))
        product_details[product.id] = (
            DataProductResponse.model_validate(product),
            domain_name,
            " ".join(part for part in (firstname, lastname) if part) or username,
        )

    # Detail and discovery use the same Asset scoring state and product-level policy.
    assessments: dict[int, DataQualityProductAssessment] = {}
    if include_quality:
        from app.data_quality.service import read_product_assessments

        assessments = read_product_assessments(db, list(product_details))
    codes = effective_codes(db, list(models)) if classifications else {}
    quality_counts = {"green": 0, "amber": 0, "red": 0, "unknown": 0}
    # Quality options exclude only their own selection, retaining the effective-classification scope.
    for product_id, assessment in assessments.items():
        if not classifications or codes[product_id] in classifications:
            quality_counts[assessment.rag_status] += 1

    filtered_rows = [
        (product_id, name)
        for product_id, name in candidate_rows
        if (
            not quality_statuses
            or assessments[product_id].rag_status in quality_statuses
        )
        and (not classifications or codes[product_id] in classifications)
    ]
    if sort in {"quality-high", "quality-low"}:
        descending = sort == "quality-high"

        def quality_order(row: tuple[int, str]) -> tuple[bool, Decimal, str, int]:
            product_id, name = row
            score = assessments[product_id].score
            return (
                score is None,
                -(score or Decimal("0")) if descending else score or Decimal("0"),
                name.casefold(),
                product_id,
            )

        filtered_rows.sort(key=quality_order)
    total = len(filtered_rows)
    # Families are paginated as whole matching groups; grouping never changes summary scope.
    families: dict[tuple[int, str], list[tuple[int, str]]] = {}
    for row in filtered_rows:
        model = models[row[0]]
        families.setdefault((model.family_id, model.environment), []).append(row)
    groups: list[DataProductFamilyGroup] = []
    if grouped:
        page_rows = []
        for (family_id, environment), children in list(families.items())[
            offset : offset + limit
        ]:
            children.sort(key=lambda row: (-models[row[0]].major_version, row[0]))
            page_rows.extend(children)
            groups.append(
                DataProductFamilyGroup(
                    family_id=family_id,
                    environment=environment,
                    label=children[0][1],
                    matching_entries=len(children),
                )
            )
    else:
        page_rows = filtered_rows[offset : offset + limit]
    # Only predecessor references on this response need a visibility lookup, never the entire catalogue.
    predecessor_ids = {
        models[row[0]].predecessor_id
        for row in page_rows
        if models[row[0]].predecessor_id is not None
    }
    visible_ids = set(
        db.scalars(
            select(DataProduct.id).where(*approved, DataProduct.id.in_(predecessor_ids))
        )
    )
    metadata = row_metadata(
        db, [models[row[0]] for row in page_rows], visible_ids, actor
    )
    codes.update(
        effective_codes(db, [row[0] for row in page_rows if row[0] not in codes])
    )
    summary = DataProductCatalogSummary(
        entries=total,
        published=sum(models[row[0]].status == "published" for row in filtered_rows),
        steward_created=sum(
            models[row[0]].creation_method_known
            and models[row[0]].publication_method == "steward_ui"
            for row in filtered_rows
        ),
        programmatic_created=sum(
            models[row[0]].creation_method_known
            and models[row[0]].publication_method == "programmatic"
            for row in filtered_rows
        ),
    )
    items = []
    for product_id, _name in page_rows:
        product_response, domain_name, owner_name = product_details[product_id]
        assessment = assessments.get(product_id)
        items.append(
            DataProductDiscoveryItem.model_validate(
                dict(
                    **product_response.model_dump(exclude={"predecessor_id"}),
                    domain_name=domain_name,
                    owner_name=owner_name,
                    classification_code=codes[product_id],
                    **metadata[product_id],
                    data_quality=(
                        DataProductQualitySummary(
                            score=assessment.score,
                            rag_status=assessment.rag_status,
                            total_assets=assessment.total_assets,
                            assessed_assets=assessment.assets_with_valid_assessments,
                            unassessed_assets=(
                                assessment.total_assets
                                - assessment.assets_with_valid_assessments
                            ),
                            asset_coverage=assessment.asset_coverage,
                            coverage=assessment.coverage,
                            total_checks=assessment.total_checks,
                            passed_checks=assessment.passed_checks,
                            warned_checks=assessment.warned_checks,
                            failed_checks=assessment.failed_checks,
                            error_checks=assessment.error_checks,
                            last_assessed_at=assessment.assessed_at,
                        )
                        if assessment is not None
                        else None
                    ),
                )
            )
        )

    # Group in MySQL rather than transferring every product to calculate filter badges.
    domains = [
        DataProductDomainCount(id=identifier, name=name, count=count)
        for identifier, name, count in db.execute(
            select(Domain.id, Domain.name, func.count(DataProduct.id))
            .outerjoin(DataProduct, DataProduct.domain_id == Domain.id)
            .where(*approved)
            .group_by(Domain.id, Domain.name)
            .order_by(Domain.name, Domain.id)
        )
    ]
    statuses_count: dict[str, int] = {
        str(value): count
        for value, count in db.execute(
            select(DataProduct.status, func.count())
            .where(*approved)
            .group_by(DataProduct.status)
        )
    }
    types_count: dict[str, int] = {
        str(value): count
        for value, count in db.execute(
            select(DataProduct.type, func.count())
            .where(*approved)
            .group_by(DataProduct.type)
        )
    }
    certifications_count = {
        str(bool(value)).lower(): count
        for value, count in db.execute(
            select(DataProduct.certification_status, func.count())
            .where(*approved)
            .group_by(DataProduct.certification_status)
        )
    }
    return DataProductDiscoveryPage(
        items=items,
        total=total,
        summary=summary,
        family_count=len(families),
        groups=groups,
        pagination_total=len(families) if grouped else total,
        pagination_unit="families" if grouped else "entries",
        catalogue_total=sum(statuses_count.values()),
        facets=DataProductFacets(
            domains=domains,
            statuses=statuses_count,
            types=types_count,
            certifications=certifications_count,
        ),
        quality_counts=(
            DataProductQualityCounts(**quality_counts) if include_quality else None
        ),
    )
