"""Maintain explicit Term–Asset assertions used by CDE coverage measurements."""

from collections.abc import Iterable, Iterator
from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import exists, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.assets.access import require_asset_management, writable_source_ids
from app.assets.model import Asset, AssetType
from app.audit.service import set_audit_actor
from app.authorization import policy
from app.authorization.contribution_catalogue import ContributionAction as CA
from app.authorization.contributions import (
    contribution_decision,
    require_contribution,
    term_asset_mapping_scope,
)
from app.authorization.principal import AgentPrincipal, Principal
from app.business_terms.asset_mapping import BusinessTermAssetMapping
from app.business_terms.models.term import BusinessTerm
from app.data_quality.model import DataQualityCheck
from app.glossaries.model import Glossary
from app.source_systems.model import SourceSystem
from app.users.model import User


class TermAssetMappingCreate(BaseModel):
    asset_id: int = Field(gt=0)


class TermAssetMappingRead(BaseModel):
    id: int
    business_term_id: int
    asset_id: int


class TermAssetSelection(BaseModel):
    asset_ids: list[Annotated[int, Field(gt=0)]] = Field(min_length=1, max_length=50)


class TermAssetPickerRow(BaseModel):
    id: int
    name: str
    qualified_name: str | None
    asset_type_id: int
    asset_type: str
    asset_type_code: str
    can_remove: bool


class TermAssetPickerPage(BaseModel):
    items: list[TermAssetPickerRow]
    has_more: bool


class LinkedTermAsset(BaseModel):
    id: int
    name: str
    qualified_name: str | None
    asset_type: str
    asset_type_code: str


class LinkedTermAssetPage(BaseModel):
    items: list[LinkedTermAsset]
    total: int


class AssetBusinessTermLink(BaseModel):
    business_term_id: int
    name: str
    can_remove: bool


class AssetBusinessTermSummary(BaseModel):
    business_term_id: int
    name: str
    glossary_name: str
    definition: str


class MappedAssetReference(BaseModel):
    """A directly mapped eligible Asset and configured-check fact, not execution quality."""

    asset_id: int
    entity_type: Literal["data_asset"] = "data_asset"
    name: str
    status: str
    has_active_check: bool


class TermAssetMappingPage(BaseModel):
    items: list[MappedAssetReference]
    total: int
    with_active_checks: int
    offset: int
    limit: int


def require_mapping_domain(
    db: Session, domain_id: int, assets: Iterable[Asset]
) -> None:
    """Every asserted Asset must have the same explicit governance domain as its Terms."""
    selected = list(assets)
    sources = {
        source.id: source
        for source in db.scalars(
            select(SourceSystem)
            .where(
                SourceSystem.id.in_(
                    {
                        asset.source_system_id
                        for asset in selected
                        if asset.source_system_id is not None
                    }
                )
            )
            .order_by(SourceSystem.id)
            .with_for_update(of=SourceSystem)
            .execution_options(populate_existing=True)
        )
    }
    if any(
        asset.source_system_id is None
        or sources.get(asset.source_system_id) is None
        or asset.resolve_domain_id(sources.get(asset.source_system_id)) != domain_id
        for asset in selected
    ):
        raise HTTPException(
            422, "Assets must belong to the same Data Domain as the Business Terms"
        )


def eligible_mapping_pairs():
    """The shared coverage predicate excludes archived Assets and never inherits parent checks."""
    return (
        select(
            BusinessTermAssetMapping.business_term_id.label("term_id"),
            BusinessTermAssetMapping.asset_id.label("asset_id"),
            exists(
                select(DataQualityCheck.id).where(
                    DataQualityCheck.asset_id == BusinessTermAssetMapping.asset_id,
                    DataQualityCheck.status == "active",
                )
            ).label("checked"),
        )
        .join(Asset, Asset.id == BusinessTermAssetMapping.asset_id)
        .where(Asset.status != "archived")
        .distinct()
    )


def list_linked_term_assets(
    db: Session, actor: User | None, term_id: int, *, offset: int, limit: int
) -> LinkedTermAssetPage:
    """Expose mapped Asset metadata under catalogue read permissions."""
    from app.business_terms.service import readable_term
    from app.discovery.catalogue import PublicCatalogue

    # Explicit links remain readable outside scan discovery for authenticated catalogue readers.
    assets = (
        select(
            Asset.id,
            Asset.name,
            Asset.display_name,
            Asset.external_qualified_name,
            AssetType.name.label("asset_type"),
            AssetType.code.label("asset_type_code"),
        )
        .join(BusinessTermAssetMapping, BusinessTermAssetMapping.asset_id == Asset.id)
        .join(AssetType, Asset.asset_type_id == AssetType.id)
        .where(
            BusinessTermAssetMapping.business_term_id == term_id,
            Asset.status != "archived",
        )
    )
    if actor is None:
        catalogue = PublicCatalogue(db)
        catalogue.require("business_term", term_id)
        assets = assets.where(
            catalogue.visibility.clause("data_asset"), Asset.scan_eligible.is_(True)
        )
    else:
        readable_term(db, term_id, actor)
    options = {"include_excluded_assets": actor is not None}
    total = (
        db.scalar(
            select(func.count())
            .select_from(assets.subquery())
            .execution_options(**options)
        )
        or 0
    )
    rows = db.execute(
        assets.order_by(Asset.name, Asset.id)
        .offset(offset)
        .limit(limit)
        .execution_options(**options)
    )
    return LinkedTermAssetPage(
        items=[
            LinkedTermAsset(
                id=row.id,
                name=row.display_name or row.name,
                qualified_name=row.external_qualified_name,
                asset_type=row.asset_type,
                asset_type_code=row.asset_type_code,
            )
            for row in rows
        ],
        total=total,
    )


def list_mapping_page(
    db: Session, actor: Principal, term_id: int, *, offset: int, limit: int
) -> TermAssetMappingPage:
    """Check the Term and Asset-read capability before paging explicit mappings."""
    from app.business_terms.service import readable_term

    if offset < 0 or not 1 <= limit <= 50:
        raise HTTPException(422, "Invalid mapping page")
    readable_term(db, term_id, actor)
    if isinstance(actor, AgentPrincipal) and "data_asset_get" not in actor.permissions:
        raise HTTPException(
            403, "Asset read permission is required for mapped Asset navigation"
        )
    pairs = (
        eligible_mapping_pairs()
        .where(BusinessTermAssetMapping.business_term_id == term_id)
        .subquery()
    )
    # Explicit reviewed mappings remain readable even when their Assets leave scan discovery.
    total = int(
        db.scalar(
            select(func.count())
            .select_from(pairs)
            .execution_options(include_excluded_assets=True)
        )
        or 0
    )
    checked = int(
        db.scalar(
            select(func.count())
            .select_from(pairs)
            .where(pairs.c.checked.is_(True))
            .execution_options(include_excluded_assets=True)
        )
        or 0
    )
    rows = db.execute(
        select(Asset.id, Asset.name, Asset.display_name, Asset.status, pairs.c.checked)
        .join(pairs, pairs.c.asset_id == Asset.id)
        .order_by(Asset.id)
        .offset(offset)
        .limit(limit)
        .execution_options(include_excluded_assets=True)
    )
    return TermAssetMappingPage(
        items=[
            MappedAssetReference(
                asset_id=row.id,
                name=row.display_name or row.name,
                status=row.status,
                has_active_check=bool(row.checked),
            )
            for row in rows
        ],
        total=total,
        with_active_checks=checked,
        offset=offset,
        limit=limit,
    )


def _term(db: Session, term_id: int, *, lock: bool = False) -> BusinessTerm:
    """Resolve the stable Term identity before revealing or changing mappings."""
    term = (
        db.get(
            BusinessTerm,
            term_id,
            with_for_update={"of": BusinessTerm},
            populate_existing=True,
        )
        if lock
        else db.get(BusinessTerm, term_id)
    )
    if term is None or term.archived:
        raise HTTPException(404, "Business Term not found")
    return term


def list_mappings(db: Session, actor: User, term_id: int) -> list[TermAssetMappingRead]:
    """Show explicit Asset mappings only to people allowed to read the Term."""
    from app.business_terms.service import readable_term

    readable_term(db, term_id, actor)
    rows = db.scalars(
        select(BusinessTermAssetMapping)
        .where(BusinessTermAssetMapping.business_term_id == term_id)
        .order_by(BusinessTermAssetMapping.asset_id)
    )
    return [
        TermAssetMappingRead(id=row.id, business_term_id=term_id, asset_id=row.asset_id)
        for row in rows
    ]


def _require_direct_asset_mapping_kind(term: BusinessTerm) -> None:
    # Business Objects and Attributes reach physical Assets through their logical representation.
    if term.kind != "business_term":
        raise HTTPException(
            422,
            "Only Business Terms can link directly to Data Assets. "
            "Map Business Objects and Business Attributes through a logical representation.",
        )


def list_picker_assets(
    db: Session,
    actor: User,
    term_id: int,
    *,
    linked: bool,
    search: str,
    asset_type_id: int | None,
    offset: int,
    limit: int,
) -> TermAssetPickerPage:
    """Page linked Assets or eligible candidates before applying the page limit."""
    from app.business_terms.service import readable_term

    term = readable_term(db, term_id, actor)
    if term.archived or not policy.can_manage_business_term(db, term, actor):
        raise HTTPException(403, "You cannot manage this Business Term")
    # Existing links remain available for inspection and removal.
    if not linked:
        _require_direct_asset_mapping_kind(term)
    scope = term_asset_mapping_scope(db, term)
    decision = contribution_decision(
        db, actor, authorized=True, action=CA.RELATIONSHIPS, scopes=[scope]
    )
    if not linked and decision.denial is not None:
        raise HTTPException(
            403, decision.denial.model_dump(mode="json", exclude_none=True)
        )
    sources = writable_source_ids(db, actor)
    mapping = exists().where(
        BusinessTermAssetMapping.business_term_id == term_id,
        BusinessTermAssetMapping.asset_id == Asset.id,
    )
    query = select(Asset, AssetType).join(
        AssetType, Asset.asset_type_id == AssetType.id
    )
    if linked:
        query = query.where(mapping)
    else:
        if scope.domain_id is None:
            return TermAssetPickerPage(items=[], has_more=False)
        query = query.where(
            ~mapping,
            Asset.status != "archived",
            Asset.source_system_id.is_not(None),
            Asset.effective_domain_id == scope.domain_id,
        )
        if sources is not None:
            query = query.where(Asset.source_system_id.in_(sources))
    if asset_type_id is not None:
        query = query.where(Asset.asset_type_id == asset_type_id)
    if name := search.strip():
        query = query.where(
            or_(
                Asset.name.icontains(name, autoescape=True),
                Asset.display_name.icontains(name, autoescape=True),
            )
        )
    rows = db.execute(
        query.order_by(Asset.name, Asset.id).offset(offset).limit(limit + 1)
    ).all()
    return TermAssetPickerPage(
        items=[
            TermAssetPickerRow(
                id=asset.id,
                name=asset.display_name or asset.name,
                qualified_name=asset.external_qualified_name,
                asset_type_id=kind.id,
                asset_type=kind.name,
                asset_type_code=kind.code,
                can_remove=linked
                and decision.allowed
                and (sources is None or asset.source_system_id in sources),
            )
            for asset, kind in rows[:limit]
        ],
        has_more=len(rows) > limit,
    )


def create_picker_mappings(
    db: Session, actor: User, term_id: int, selection: TermAssetSelection
) -> list[TermAssetMappingRead]:
    """Apply the existing mapping rules to all selected Assets in one transaction."""
    try:
        # A stable lock order keeps multiple selections from acquiring Assets in opposite orders.
        rows = [
            create_mapping(
                db,
                actor,
                term_id,
                TermAssetMappingCreate(asset_id=asset_id),
                commit=False,
            )
            for asset_id in sorted(set(selection.asset_ids))
        ]
        db.commit()
    except Exception:
        db.rollback()
        raise
    return rows


def _asset_term_ids(asset_id: int):
    # Both Asset surfaces read the same explicit mappings.
    return select(BusinessTermAssetMapping.business_term_id).where(
        BusinessTermAssetMapping.asset_id == asset_id
    )


def _readable_asset_terms(
    db: Session, actor: User, asset_id: int
) -> Iterator[BusinessTerm]:
    from app.business_terms.service import readable_term

    for term_id in db.scalars(
        _asset_term_ids(asset_id).order_by(BusinessTermAssetMapping.business_term_id)
    ).all():
        # Keep private Glossaries and imported meanings under the regular Term read policy.
        try:
            yield readable_term(db, term_id, actor)
        except HTTPException as error:
            if error.status_code not in (403, 404):
                raise


def list_asset_business_term_links(
    db: Session, actor: User, asset_id: int
) -> list[AssetBusinessTermLink]:
    """Expose the readable Business Terms that are explicitly linked to this Asset."""
    from app.assets.service import read_asset

    require_asset_management(db, actor, read_asset(asset_id, db))
    return [
        AssetBusinessTermLink(
            business_term_id=term.id,
            name=term.name,
            can_remove=not term.archived
            and policy.can_manage_business_term(db, term, actor),
        )
        for term in _readable_asset_terms(db, actor, asset_id)
    ]


def list_asset_business_term_summaries(
    db: Session, actor: User | None, asset_id: int
) -> list[AssetBusinessTermSummary]:
    """Show linked meanings that are readable from the Asset Overview."""
    from app.assets.service import read_asset
    from app.discovery.catalogue import PublicCatalogue

    if actor is None:
        # Anonymous readers see only published Term content and public Glossaries.
        catalogue = PublicCatalogue(db)
        catalogue.require("data_asset", asset_id)
        terms = db.scalars(
            catalogue.query("business_term").where(
                BusinessTerm.id.in_(_asset_term_ids(asset_id))
            )
        ).all()
        summaries = [(term.glossary_id, catalogue.term(term)) for term in terms]
    else:
        read_asset(asset_id, db)
        summaries = [
            (term.glossary_id, term)
            for term in _readable_asset_terms(db, actor, asset_id)
        ]

    glossary_ids = {glossary_id for glossary_id, _ in summaries}
    if not glossary_ids:
        return []
    names = {
        glossary_id: name
        for glossary_id, name in db.execute(
            select(Glossary.id, Glossary.name).where(Glossary.id.in_(glossary_ids))
        )
    }
    return sorted(
        (
            AssetBusinessTermSummary(
                business_term_id=term.id,
                name=term.name,
                glossary_name=names[glossary_id],
                definition=term.definition,
            )
            for glossary_id, term in summaries
            if glossary_id in names
        ),
        key=lambda summary: (summary.name.casefold(), summary.business_term_id),
    )


def create_mapping(
    db: Session,
    actor: User,
    term_id: int,
    data: TermAssetMappingCreate,
    *,
    commit: bool = True,
    allow_existing: bool = False,
) -> TermAssetMappingRead:
    """Record a governed assertion, never infer it from a Product association."""
    # Serialize assertions on the stable Term so concurrent reviews cannot duplicate links.
    term = db.scalar(
        select(BusinessTerm)
        .where(BusinessTerm.id == term_id)
        .with_for_update(of=BusinessTerm)
        .execution_options(populate_existing=True)
    )
    if term is None or term.archived:
        raise HTTPException(404, "Business Term not found")
    if not policy.can_manage_business_term(db, term, actor):
        raise HTTPException(403, "You cannot manage this Business Term")
    _require_direct_asset_mapping_kind(term)
    asset = db.scalar(
        select(Asset)
        .where(Asset.id == data.asset_id)
        .with_for_update(of=Asset)
        .execution_options(populate_existing=True)
    )
    if asset is None or asset.status == "archived":
        raise HTTPException(404, "Eligible Data Asset not found")
    require_asset_management(db, actor, asset)
    require_contribution(
        db,
        actor,
        authorized=True,
        action=CA.RELATIONSHIPS,
        scopes=[term_asset_mapping_scope(db, term, fresh=True)],
    )
    # Keep Glossary and Source governance stable until this exact assertion commits.
    glossary = db.get(
        Glossary, term.glossary_id, with_for_update=True, populate_existing=True
    )
    if glossary is None:
        raise HTTPException(404, "Glossary not found")
    require_mapping_domain(db, glossary.domain_id, [asset])
    set_audit_actor(db, actor)
    existing = db.scalar(
        select(BusinessTermAssetMapping)
        .where(
            BusinessTermAssetMapping.business_term_id == term_id,
            BusinessTermAssetMapping.asset_id == data.asset_id,
        )
        .with_for_update()
    )
    if existing is not None:
        if allow_existing:
            return TermAssetMappingRead(
                id=existing.id, business_term_id=term_id, asset_id=data.asset_id
            )
        raise HTTPException(409, "Business Term–Asset mapping already exists")
    row = BusinessTermAssetMapping(business_term_id=term_id, asset_id=data.asset_id)
    db.add(row)
    try:
        db.flush()
        if commit:
            db.commit()
    except IntegrityError:
        if commit:
            db.rollback()
        raise HTTPException(409, "Business Term–Asset mapping already exists") from None
    return TermAssetMappingRead(
        id=row.id, business_term_id=term_id, asset_id=data.asset_id
    )


def remove_mapping(db: Session, actor: User, term_id: int, asset_id: int) -> None:
    """Remove one exact mapping while leaving the Term and Asset intact."""
    term = _term(db, term_id, lock=True)
    if not policy.can_manage_business_term(db, term, actor):
        raise HTTPException(403, "You cannot manage this Business Term")
    row = db.scalar(
        select(BusinessTermAssetMapping).where(
            BusinessTermAssetMapping.business_term_id == term_id,
            BusinessTermAssetMapping.asset_id == asset_id,
        )
    )
    if row is None:
        raise HTTPException(404, "Business Term–Asset mapping not found")
    asset = db.get(Asset, asset_id)
    if asset is None:
        raise HTTPException(404, "Data Asset not found")
    require_asset_management(db, actor, asset)
    require_contribution(
        db,
        actor,
        authorized=True,
        action=CA.RELATIONSHIPS,
        scopes=[term_asset_mapping_scope(db, term, fresh=True)],
    )
    db.delete(row)
    db.commit()
