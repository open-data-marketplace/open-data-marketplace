"""Enforce application-wide availability at guest-facing API entry points."""

from fastapi import HTTPException, Request
from sqlalchemy import and_, or_, true
from sqlalchemy.orm import Session
from sqlalchemy.sql import ColumnElement

from app.authorization.contribution_capabilities import application_group_enabled
from app.authorization.contribution_catalogue import ContributionGroup as Group
from app.business_terms.models.term import BusinessTerm
from app.core.database.session import SessionLocal
from app.core.dependencies import SESSION_COOKIE, get_optional_user
from app.domains.feature_scope import application_scope
from app.glossaries.model import Glossary

# Nested quality endpoints are selected before the enclosing Asset or Product family.
_API_GROUPS = {
    "domains": Group.CATALOGUE_FOUNDATION,
    "application-domains": Group.CATALOGUE_FOUNDATION,
    "source-systems": Group.CATALOGUE_FOUNDATION,
    "assets": Group.CATALOGUE_FOUNDATION,
    "asset-types": Group.CATALOGUE_FOUNDATION,
    "classifications": Group.CATALOGUE_FOUNDATION,
    "classification-assignments": Group.CATALOGUE_FOUNDATION,
    "tags": Group.CATALOGUE_FOUNDATION,
    "glossaries": Group.GLOSSARY_BUSINESS_TERMS,
    "business-terms": Group.GLOSSARY_BUSINESS_TERMS,
    "logical-data-models": Group.BUSINESS_LOGICAL_MODELLING,
    "logical-models": Group.BUSINESS_LOGICAL_MODELLING,
    "logical-entities": Group.BUSINESS_LOGICAL_MODELLING,
    "logical-attributes": Group.BUSINESS_LOGICAL_MODELLING,
    "critical-data-elements": Group.BUSINESS_LOGICAL_MODELLING,
    "data-products": Group.DELIVERY_CONSUMPTION,
    "use-cases": Group.DELIVERY_CONSUMPTION,
    "data-use-contracts": Group.DELIVERY_CONSUMPTION,
    "access-requests": Group.DELIVERY_CONSUMPTION,
    "business-values": Group.DELIVERY_CONSUMPTION,
    "data-quality": Group.QUALITY_REMEDIATION,
    "data-issues": Group.QUALITY_REMEDIATION,
    "business-rules": Group.QUALITY_REMEDIATION,
}


_CATALOGUE_GROUPS = {
    "domain": Group.CATALOGUE_FOUNDATION,
    "data_domain": Group.CATALOGUE_FOUNDATION,
    "application_domain": Group.CATALOGUE_FOUNDATION,
    "source_system": Group.CATALOGUE_FOUNDATION,
    "data_asset": Group.CATALOGUE_FOUNDATION,
    "tag": Group.CATALOGUE_FOUNDATION,
    "classification": Group.CATALOGUE_FOUNDATION,
    "data_product": Group.DELIVERY_CONSUMPTION,
    "use_case": Group.DELIVERY_CONSUMPTION,
    "critical_data_element": Group.BUSINESS_LOGICAL_MODELLING,
    "logical_data_model": Group.BUSINESS_LOGICAL_MODELLING,
    "logical_entity": Group.BUSINESS_LOGICAL_MODELLING,
    "logical_attribute": Group.BUSINESS_LOGICAL_MODELLING,
    "business_rule": Group.QUALITY_REMEDIATION,
    "data_issue": Group.QUALITY_REMEDIATION,
    "data_quality_check": Group.QUALITY_REMEDIATION,
    "data_quality_result": Group.QUALITY_REMEDIATION,
    "data_quality_assessment": Group.QUALITY_REMEDIATION,
    "data_quality_execution": Group.QUALITY_REMEDIATION,
    "logical_data_type": Group.BUSINESS_LOGICAL_MODELLING,
    "logical_relationship": Group.BUSINESS_LOGICAL_MODELLING,
    "logical_relationship_attribute_pair": Group.BUSINESS_LOGICAL_MODELLING,
    "use_case_activity": Group.DELIVERY_CONSUMPTION,
    "data_use_contract": Group.DELIVERY_CONSUMPTION,
}


def enabled_catalogue_kind(kind: str, disabled: set[Group]) -> bool:
    # Shared glossary categories stay available while either of their experiences is enabled.
    if kind in {"glossary", "business_term"}:
        return (
            not {Group.GLOSSARY_BUSINESS_TERMS, Group.BUSINESS_LOGICAL_MODELLING}
            <= disabled
        )
    return _CATALOGUE_GROUPS.get(kind) not in disabled


def disabled_experience_groups(db: Session) -> set[Group]:
    # Read the saved application switches, independent of filters or caller identity.
    scope = application_scope(db)
    return {
        group
        for group in Group
        if getattr(scope, f"{group.value}_enabled", None) is False
    }


def guest_catalogue_available(kind: str) -> ColumnElement[bool]:
    # Reuse the same switch for list, search, graph and related catalogue projections.
    if kind in {"glossary", "business_term"}:
        # Ordinary vocabulary and Business layer concepts use different application switches.
        modelling = (
            Glossary.is_collection.is_(True)
            if kind == "glossary"
            else BusinessTerm.kind != "business_term"
        )
        return or_(
            and_(
                modelling, application_group_enabled(Group.BUSINESS_LOGICAL_MODELLING)
            ),
            and_(~modelling, application_group_enabled(Group.GLOSSARY_BUSINESS_TERMS)),
        )
    group = _CATALOGUE_GROUPS.get(kind)
    return application_group_enabled(group) if group is not None else true()


def require_guest_experience(request: Request) -> None:
    # Both public projections and signed-in Guest routes share this direct-access fence.
    parts = request.url.path.strip("/").split("/")
    while parts and parts[0] in {"api", "public"}:
        parts.pop(0)
    if not parts or parts[0] not in _API_GROUPS:
        return
    # Read the switches only on catalogue routes and release the session before serving the route.
    with SessionLocal() as db:
        _check_guest_experience(request, db, parts)


def _check_guest_experience(request: Request, db: Session, parts: list[str]) -> None:
    # Resolve which experience governs access to the requested catalogue content.
    family = parts[0]
    group = _API_GROUPS[family]
    if family in {"assets", "domains", "data-products"} and "data-quality" in parts[2:]:
        group = Group.QUALITY_REMEDIATION
    disabled = disabled_experience_groups(db)
    request.state.disabled_experience_groups = disabled
    if not disabled:
        return
    if family in {"glossaries", "business-terms"}:
        # Content families share storage, so select the actual experience for direct identities.
        if (
            len(parts) > 1
            and parts[1].isascii()
            and parts[1].isdigit()
            and len(parts[1]) <= 18
        ):
            if family == "glossaries":
                glossary = db.get(Glossary, int(parts[1]))
                if glossary is not None and glossary.is_collection:
                    group = Group.BUSINESS_LOGICAL_MODELLING
            else:
                term = db.get(BusinessTerm, int(parts[1]))
                if term is not None and term.kind != "business_term":
                    group = Group.BUSINESS_LOGICAL_MODELLING
        elif (
            request.query_params.get("scope")
            in {"collections", "collection_management"}
            or (kinds := request.query_params.getlist("kinds"))
            and "business_term" not in kinds
        ):
            group = Group.BUSINESS_LOGICAL_MODELLING
    if group not in disabled:
        return
    actor = get_optional_user(
        db, request.cookies.get(SESSION_COOKIE), request.headers.get("authorization")
    )
    if actor is None or actor.role == "guest":
        raise HTTPException(404, "Page not found")


def request_allows_experience(request: Request, group: Group) -> bool:
    # Mixed catalogue pages can omit evidence using the request's existing availability lookup.
    return group not in getattr(request.state, "disabled_experience_groups", ())
