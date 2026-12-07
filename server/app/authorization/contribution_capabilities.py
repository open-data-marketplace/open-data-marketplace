"""Contribution availability for action projections and destination pickers, without changing discovery."""

from sqlalchemy import ColumnElement, exists, or_, select
from sqlalchemy.orm import Session

from app.authorization.contribution_catalogue import (
    CONTRIBUTION_RULES,
    ContributionAction,
    ContributionGroup,
    ContributionSubject,
)
from app.authorization.contributions import (
    ContributionDecision,
    ContributionScope,
    contribution_decision,
)
from app.authorization.principal import PublicationPrincipal
from app.domains.feature_scope import ApplicationFeatureScope, DomainFeatureScope


def contributing_domains(
    subject: ContributionSubject, domain: ColumnElement[int] | ColumnElement[int | None]
) -> ColumnElement[bool]:
    # Only an explicit false on this exact domain excludes a destination; parent settings never inherit.
    group = CONTRIBUTION_RULES[subject].group
    disabled = exists(
        select(DomainFeatureScope.domain_id).where(
            DomainFeatureScope.domain_id == domain,
            getattr(DomainFeatureScope, f"{group.value}_enabled").is_(False),
        )
    )
    return application_group_enabled(group) & or_(domain.is_(None), ~disabled)


def application_group_enabled(group: ContributionGroup) -> ColumnElement[bool]:
    # Scope discovery before counts and pagination so disabled experiences cannot leak through filters.
    return ~exists(
        select(ApplicationFeatureScope.id).where(
            getattr(ApplicationFeatureScope, f"{group.value}_enabled").is_(False)
        )
    )


def availability_action(subject: ContributionSubject) -> ContributionAction:
    # Pick the supported write action represented in the editor's availability explanation.
    writes = CONTRIBUTION_RULES[subject].writes
    return (
        ContributionAction.CREATE
        if ContributionAction.CREATE in writes
        else sorted(writes)[0]
    )


def availability(
    db: Session,
    actor: PublicationPrincipal,
    subject: ContributionSubject,
    domain_id: int | None,
) -> ContributionDecision:
    # This supplements an independently established permission; it never grants an actor authority.
    return contribution_decision(
        db,
        actor,
        authorized=True,
        action=availability_action(subject),
        scopes=[ContributionScope(subject, domain_id)],
    )
