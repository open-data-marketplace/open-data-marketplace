"""Domain-governed, atomic creation of complete immutable Business Rule versions."""

from typing import NoReturn

from fastapi import HTTPException
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session, aliased

from app.audit.service import set_audit_actor
from app.authorization import domain_scope, policy
from app.authorization.contribution_capabilities import (
    availability,
    contributing_domains,
)
from app.authorization.contribution_catalogue import ContributionAction as CA
from app.authorization.contribution_catalogue import ContributionSubject
from app.authorization.contribution_catalogue import ContributionSubject as CS
from app.authorization.contributions import (
    ContributionScope,
    contribution_decision,
    require_contribution,
    require_resource_contribution,
    resource_contribution_scope,
)
from app.business_rules import repository
from app.business_rules.model import BusinessRule
from app.business_rules.schemas import (
    BusinessRuleCreate,
    BusinessRuleDetail,
    BusinessRuleFilters,
    BusinessRuleListItem,
    BusinessRulePage,
    BusinessRuleVersionCreate,
    BusinessRuleVersionListItem,
    BusinessRuleVersionPage,
    CheckBusinessRuleChange,
    CheckBusinessRuleItem,
    CheckBusinessRulePage,
)
from app.business_terms.schemas import RevisionEditor
from app.core.database.errors import RETRYABLE_TRANSACTION_STATES, sqlstate
from app.data_quality.model import DataQualityCheck
from app.domains.model import Domain
from app.tags.authorization import require_enabled_user
from app.users.model import User
from app.users.schemas import UserDomainReference

SNAPSHOT_FIELDS = (
    "name",
    "code",
    "description",
    "rule_type",
    "expression",
    "expression_language",
    "status",
    "severity",
    "data_domain_id",
    "owner_id",
    "steward_id",
    "change_reason",
)


def _person(user: User | None) -> RevisionEditor | None:
    if user is None:
        return None
    name = (
        " ".join(
            part.strip()
            for part in (user.firstname, user.lastname)
            if part and part.strip()
        )
        or user.display_name
        or user.username
    )
    return RevisionEditor(id=user.id, display_name=name)


def _require_rule(db: Session, identity: int, *, lock: bool = False) -> BusinessRule:
    row = repository.get(db, identity, lock=lock)
    if row is None:
        raise HTTPException(404, "Business Rule not found")
    return row


def require_business_rule_management(db: Session, actor: User, domain_id: int) -> None:
    if db.get(Domain, domain_id) is None:
        raise HTTPException(404, "Data Domain not found")
    if not policy.can_manage_business_rule(db, actor, domain_id):
        raise HTTPException(403, "You cannot manage Business Rules in this Data Domain")


def _validate_users(db: Session, values: dict[str, object]) -> None:
    identities = {
        identity
        for field in ("owner_id", "steward_id")
        if isinstance(identity := values.get(field), int)
    }
    if not identities:
        return
    users = db.execute(
        select(User.id, User.is_disabled).where(User.id.in_(identities))
    ).all()
    if {identity for identity, _ in users} != identities:
        raise HTTPException(404, "Owner or steward User not found")
    if any(disabled for _, disabled in users):
        raise HTTPException(422, "Owner and steward must be enabled Users")


def _validate_links(db: Session, links: dict[str, list[int]]) -> None:
    for name, identities in links.items():
        if repository.reference_ids(db, name, identities) != set(identities):
            label = {
                "logical_entity_ids": "Logical Entity",
                "logical_attribute_ids": "Logical Attribute",
                "data_quality_check_ids": "Data Quality Check",
            }[name]
            raise HTTPException(
                404,
                f"{label} not found or not browseable. Remove unavailable links explicitly before saving.",
            )


def _check_link_scopes(db: Session, check_ids: set[int]) -> list[ContributionScope]:
    # The check's Asset domain and the Business Rule's domain can differ.
    return (
        [
            resource_contribution_scope(db, check, fresh=True)
            for check in db.scalars(
                select(DataQualityCheck)
                .where(DataQualityCheck.id.in_(check_ids))
                .execution_options(populate_existing=True)
            )
        ]
        if check_ids
        else []
    )


def read(db: Session, actor: User, identity: int) -> BusinessRuleDetail:
    require_enabled_user(actor)
    row = _require_rule(db, identity)
    latest_id, latest_version = repository.latest(db, row.rule_key)
    entities, attributes, checks = repository.direct_relationships(db, identity)
    creator = _person(row.created_by)
    assert creator is not None
    return BusinessRuleDetail(
        **{
            field: getattr(row, field)
            for field in SNAPSHOT_FIELDS
            if field
            not in {
                "data_domain_id",
                "owner_id",
                "steward_id",
            }
        },
        id=row.id,
        rule_key=row.rule_key,
        version=row.version,
        previous_version_id=row.previous_version_id,
        data_domain=UserDomainReference.model_validate(row.data_domain),
        owner=_person(row.owner),
        steward=_person(row.steward),
        created_by=creator,
        logical_entities=entities,
        logical_attributes=attributes,
        data_quality_checks=checks,
        is_latest_version=row.id == latest_id,
        latest_version_id=latest_id,
        latest_version=latest_version,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def list_rules(
    db: Session, actor: User, filters: BusinessRuleFilters
) -> BusinessRulePage:
    require_enabled_user(actor)
    rows, total, summary = repository.list_rules(db, filters)
    deletable = _deletable_ids(
        db, actor, [row.id for row, *_counts in rows if row.status == "draft"]
    )
    items = []
    for row, entity_count, attribute_count, check_count in rows:
        owner, steward = _person(row.owner), _person(row.steward)
        items.append(
            BusinessRuleListItem(
                **{
                    field: getattr(row, field)
                    for field in (
                        "id",
                        "rule_key",
                        "version",
                        "name",
                        "code",
                        "description",
                        "rule_type",
                        "status",
                        "severity",
                        "data_domain_id",
                        "owner_id",
                        "steward_id",
                        "created_at",
                        "updated_at",
                    )
                },
                data_domain_name=row.data_domain.name,
                owner_name=owner.display_name if owner else None,
                steward_name=steward.display_name if steward else None,
                logical_entity_count=entity_count,
                logical_attribute_count=attribute_count,
                data_quality_check_count=check_count,
                can_delete=row.id in deletable,
            )
        )
    return BusinessRulePage(
        items=items,
        total=total,
        offset=filters.offset,
        limit=filters.limit,
        summary=summary,
    )


def _deletable_ids(db: Session, actor: User, identities: list[int]) -> set[int]:
    """One bounded eligibility query protects published history and every historical Domain."""
    if not identities:
        return set()
    historical = aliased(BusinessRule)
    blocked = [
        ~contributing_domains(
            ContributionSubject.BUSINESS_RULE, historical.data_domain_id.expression
        ),
        historical.status == "published",
        historical.version > BusinessRule.version,
    ]
    if not policy.is_admin(actor):
        blocked.append(
            ~domain_scope.responsibility_in_domain(
                actor, historical.data_domain_id.expression
            )
        )
    unavailable = (
        select(historical.id)
        .where(
            historical.rule_key == BusinessRule.rule_key,
            or_(*blocked),
        )
        .correlate(BusinessRule)
        .exists()
    )
    return set(
        db.scalars(
            select(BusinessRule.id).where(
                BusinessRule.id.in_(identities),
                BusinessRule.status == "draft",
                ~unavailable,
            )
        )
    )


def delete_rule(db: Session, actor: User, identity: int) -> None:
    """Permanently remove only never-published drafts, without deleting their linked records."""
    require_enabled_user(actor)
    try:
        source = _require_rule(db, identity, lock=True)
        require_business_rule_management(db, actor, source.data_domain_id)
        latest_id, _ = repository.latest(db, source.rule_key, lock=True)
        if latest_id != source.id:
            raise HTTPException(
                409, "Business Rule version is stale; reload before deleting"
            )
        rows = repository.deletion_history(db, source.rule_key)
        if source.status != "draft" or any(row.status == "published" for row in rows):
            raise HTTPException(
                409,
                "Only draft Business Rules that have never been published can be deleted. Retire published rules instead.",
            )
        for domain_id in {row.data_domain_id for row in rows}:
            require_business_rule_management(db, actor, domain_id)
            require_contribution(
                db,
                actor,
                authorized=True,
                action=CA.DELETE,
                scopes=[ContributionScope(CS.BUSINESS_RULE, domain_id)],
            )
        set_audit_actor(db, actor)
        repository.delete_history(db, rows)
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            409, "Business Rule is still referenced and cannot be deleted"
        ) from None
    except OperationalError as error:
        db.rollback()
        if sqlstate(error) not in RETRYABLE_TRANSACTION_STATES:
            raise
        raise HTTPException(
            409, "Business Rule changed while deleting; reload and try again"
        ) from None


def history(
    db: Session, actor: User, identity: int, offset: int, limit: int
) -> BusinessRuleVersionPage:
    require_enabled_user(actor)
    if offset < 0 or not 1 <= limit <= 100:
        raise HTTPException(422, "Invalid pagination")
    source = _require_rule(db, identity)
    rows, total = repository.history(db, source.rule_key, offset, limit)
    items = []
    for row in rows:
        creator = _person(row.created_by)
        assert creator is not None
        items.append(
            BusinessRuleVersionListItem(
                **{
                    field: getattr(row, field)
                    for field in (
                        "id",
                        "version",
                        "previous_version_id",
                        "name",
                        "status",
                        "severity",
                        "data_domain_id",
                        "change_reason",
                        "created_at",
                        "updated_at",
                    )
                },
                data_domain_name=row.data_domain.name,
                created_by=creator,
            )
        )
    return BusinessRuleVersionPage(items=items, total=total, offset=offset, limit=limit)


def _persist(
    db: Session, actor: User, row: BusinessRule, links: dict[str, list[int]]
) -> int:
    set_audit_actor(db, actor)
    repository.insert(db, row, links)
    identity = row.id
    db.commit()
    # Return the stored timestamp precision so later historical reads match the saved snapshot.
    db.refresh(row)
    return identity


def _database_conflict(
    db: Session, error: IntegrityError | OperationalError
) -> NoReturn:
    db.rollback()
    if (
        isinstance(error, OperationalError)
        and sqlstate(error) not in RETRYABLE_TRANSACTION_STATES
    ):
        raise error
    raise HTTPException(
        409,
        "Business Rule identity/version already exists or a referenced record changed",
    ) from None


def create(db: Session, actor: User, data: BusinessRuleCreate) -> BusinessRuleDetail:
    require_enabled_user(actor)
    try:
        require_business_rule_management(db, actor, data.data_domain_id)
        require_contribution(
            db,
            actor,
            authorized=True,
            action=CA.CREATE,
            scopes=[ContributionScope(CS.BUSINESS_RULE, data.data_domain_id)],
        )
        if (
            db.scalar(
                select(BusinessRule.id)
                .where(BusinessRule.rule_key == data.rule_key)
                .limit(1)
            )
            is not None
        ):
            raise HTTPException(409, "Business Rule key already exists")
        values = data.model_dump(exclude=set(repository.LINK_MODELS))
        _validate_users(db, values)
        links = {name: getattr(data, name) for name in repository.LINK_MODELS}
        _validate_links(db, links)
        if check_scopes := _check_link_scopes(db, set(links["data_quality_check_ids"])):
            require_contribution(
                db, actor, authorized=True, action=CA.RELATIONSHIPS, scopes=check_scopes
            )
        row = BusinessRule(
            **values, version=1, previous_version_id=None, created_by_id=actor.id
        )
        identity = _persist(db, actor, row, links)
    except HTTPException:
        db.rollback()
        raise
    except (IntegrityError, OperationalError) as error:
        _database_conflict(db, error)
    return read(db, actor, identity)


def create_version(
    db: Session, actor: User, identity: int, data: BusinessRuleVersionCreate
) -> BusinessRuleDetail:
    require_enabled_user(actor)
    try:
        source = _require_rule(db, identity, lock=True)
        require_business_rule_management(db, actor, source.data_domain_id)
        latest_id, _ = repository.latest(db, source.rule_key, lock=True)
        if latest_id != source.id:
            raise HTTPException(
                409, "Business Rule version is stale; reload the latest version"
            )
        changes = data.model_dump(
            exclude_unset=True, exclude=set(repository.LINK_MODELS)
        )
        values = {field: getattr(source, field) for field in SNAPSHOT_FIELDS}
        values.update(changes)
        if (
            data.data_domain_id is not None
            and data.data_domain_id != source.data_domain_id
        ):
            require_business_rule_management(db, actor, data.data_domain_id)
        require_resource_contribution(
            db,
            actor,
            source,
            CA.NEW_VERSION,
            destination=ContributionScope(
                CS.BUSINESS_RULE, data.data_domain_id or source.data_domain_id
            ),
        )
        # Revalidate only newly assigned people and supplied links; retained historical links may retire.
        _validate_users(db, changes)
        previous_links = repository.link_ids(db, source.id)
        supplied = {
            name: getattr(data, name)
            for name in repository.LINK_MODELS
            if name in data.model_fields_set
        }
        _validate_links(db, supplied)
        links = {**previous_links, **supplied}
        changed_checks = set(links["data_quality_check_ids"]) ^ set(
            previous_links["data_quality_check_ids"]
        )
        if check_scopes := _check_link_scopes(db, changed_checks):
            require_contribution(
                db, actor, authorized=True, action=CA.RELATIONSHIPS, scopes=check_scopes
            )
        material = any(
            values[field] != getattr(source, field)
            for field in SNAPSHOT_FIELDS
            if field != "change_reason"
        ) or any(set(links[name]) != set(previous_links[name]) for name in links)
        if not material:
            raise HTTPException(422, "No material Business Rule change was supplied")
        row = BusinessRule(
            **values,
            rule_key=source.rule_key,
            version=source.version + 1,
            previous_version_id=source.id,
            created_by_id=actor.id,
        )
        new_identity = _persist(db, actor, row, links)
    except HTTPException:
        db.rollback()
        raise
    except (IntegrityError, OperationalError) as error:
        _database_conflict(db, error)
    return read(db, actor, new_identity)


def management_domains(db: Session, actor: User) -> list[UserDomainReference]:
    """Select exact assigned domains; discovery remains a separate shared catalogue."""
    require_enabled_user(actor)
    statement = select(Domain.id, Domain.name).where(
        contributing_domains(ContributionSubject.BUSINESS_RULE, Domain.id.expression)
    )
    if not policy.is_admin(actor):
        statement = statement.where(
            domain_scope.responsibility_in_domain(actor, Domain.id.expression)
        )
    return [
        UserDomainReference.model_validate(row)
        for row in db.execute(statement.order_by(Domain.name, Domain.id)).mappings()
    ]


def lookup(db: Session, actor: User, kind: str, search: str, offset: int, limit: int):
    """Use the same published logical hierarchy as relationship validation on save."""
    require_enabled_user(actor)
    return repository.lookup(db, kind, search, offset, limit)


def check_rules(
    db: Session,
    actor: User,
    check_id: int,
    *,
    choices: bool = False,
    search: str = "",
    domain_id: int | None = None,
    offset: int = 0,
    limit: int = 25,
) -> CheckBusinessRulePage:
    """Show current evidence links without widening authenticated Rule catalogue access."""
    require_enabled_user(actor)
    check = db.get(DataQualityCheck, check_id)
    if check is None:
        raise HTTPException(404, "Data Quality Check not found")
    if offset < 0 or not 1 <= limit <= 100:
        raise HTTPException(422, "Invalid pagination")
    # Keep evidence visible in both quality tabs, while hiding actions for a restricted check.
    check_scope = resource_contribution_scope(db, check)
    domains = (
        [domain.id for domain in management_domains(db, actor)]
        if availability(db, actor, check_scope.subject, check_scope.domain_id).allowed
        else []
    )
    rows, total = repository.check_rules(
        db,
        check_id,
        domains,
        choices=choices,
        search=search,
        domain_id=domain_id,
        offset=offset,
        limit=limit,
    )
    return CheckBusinessRulePage(
        items=[
            CheckBusinessRuleItem(
                id=row.id,
                rule_key=row.rule_key,
                name=row.name,
                code=row.code,
                description=row.description,
                version=row.version,
                status=row.status,
                data_domain=UserDomainReference.model_validate(row.data_domain),
                can_manage=row.data_domain_id in domains,
            )
            for row in rows
        ],
        total=total,
        offset=offset,
        limit=limit,
        can_link=bool(domains),
    )


def add_imported_check_links(
    db: Session, actor: User, checks_by_rule: dict[str, set[int]]
) -> dict[str, int]:
    """Add imported evidence through successor versions in the caller's transaction."""
    skipped: dict[str, int] = {}
    # All importers lock rule histories in the same order and copy the latest snapshot.
    for rule_key, check_ids in sorted(checks_by_rule.items()):
        statement = (
            select(BusinessRule)
            .where(BusinessRule.rule_key == rule_key)
            .order_by(BusinessRule.version.desc())
            .limit(1)
        )
        source = db.scalar(statement.with_for_update())
        while source is not None:
            # A concurrent editor may have committed a successor while we waited for the lock.
            latest = db.scalar(statement)
            if latest is None or latest.id == source.id:
                break
            source = db.scalar(statement.with_for_update())
        if source is None or source.status == "retired":
            reason = "business_rule_unavailable"
        elif not contribution_decision(
            db,
            actor,
            authorized=policy.can_manage_business_rule(
                db, actor, source.data_domain_id
            ),
            action=CA.RELATIONSHIPS,
            scopes=[
                ContributionScope(CS.BUSINESS_RULE, source.data_domain_id),
                *_check_link_scopes(db, check_ids),
            ],
            lock=True,
        ).allowed:
            reason = "business_rule_link_not_authorized"
        else:
            # Replays preserve the current version, while new links retain all prior evidence.
            links = repository.link_ids(db, source.id)
            existing = links["data_quality_check_ids"]
            new_ids = sorted(check_ids.difference(existing))
            if not new_ids:
                continue
            if len(existing) + len(new_ids) <= 1000:
                links["data_quality_check_ids"].extend(new_ids)
                values = {field: getattr(source, field) for field in SNAPSHOT_FIELDS}
                values["change_reason"] = "Added Data Quality Check evidence from Soda"
                repository.insert(
                    db,
                    BusinessRule(
                        **values,
                        rule_key=source.rule_key,
                        version=source.version + 1,
                        previous_version_id=source.id,
                        created_by_id=actor.id,
                    ),
                    links,
                )
                continue
            reason = "business_rule_check_limit"
        skipped[reason] = skipped.get(reason, 0) + 1
    return skipped


def change_check_rule(
    db: Session, actor: User, check_id: int, data: CheckBusinessRuleChange
) -> CheckBusinessRulePage:
    """Change one evidence link atomically while retaining every historical Rule snapshot."""
    require_enabled_user(actor)
    try:
        check = db.get(DataQualityCheck, check_id)
        if check is None:
            raise HTTPException(404, "Data Quality Check not found")
        # Stable lock ordering also covers concurrent replacements in opposite directions.
        identities = {
            identity
            for identity in (data.target_rule_id, data.source_rule_id)
            if identity is not None
        }
        sources: dict[int, BusinessRule] = {}
        for identity in sorted(identities):
            source = _require_rule(db, identity, lock=True)
            require_business_rule_management(db, actor, source.data_domain_id)
            latest_id, _ = repository.latest(db, source.rule_key, lock=True)
            if latest_id != source.id:
                raise HTTPException(
                    409,
                    "Business Rule version is stale; reload the linked rules and choose again",
                )
            sources[identity] = source

        require_contribution(
            db,
            actor,
            authorized=True,
            action=CA.RELATIONSHIPS,
            scopes=[
                *(
                    ContributionScope(CS.BUSINESS_RULE, source.data_domain_id)
                    for source in sources.values()
                ),
                resource_contribution_scope(db, check, fresh=True),
            ],
        )

        # Check the complete command before inserting either successor version.
        mappings = {identity: repository.link_ids(db, identity) for identity in sources}
        if data.target_rule_id is not None:
            # Unlink-only commands have no replacement requirement to attach.
            target_checks = mappings[data.target_rule_id]["data_quality_check_ids"]
            if check_id in target_checks:
                raise HTTPException(
                    409, "This Business Rule is already linked to the check"
                )
            if len(target_checks) >= 1000:
                raise HTTPException(
                    422, "This Business Rule already has 1,000 linked checks"
                )
            target_checks.append(check_id)
        if data.source_rule_id is not None:
            source_checks = mappings[data.source_rule_id]["data_quality_check_ids"]
            if check_id not in source_checks:
                raise HTTPException(
                    409, "The original Business Rule is no longer linked"
                )
            source_checks.remove(check_id)

        # Existing logical applicability, metadata and unrelated checks are copied verbatim.
        set_audit_actor(db, actor)
        operation = (
            "Removed"
            if data.target_rule_id is None
            else "Changed"
            if data.source_rule_id is not None
            else "Added"
        )
        for identity, source in sources.items():
            values = {field: getattr(source, field) for field in SNAPSHOT_FIELDS}
            values["change_reason"] = (
                f"{operation} evidence link for Data Quality Check {check_id}"
            )
            row = BusinessRule(
                **values,
                rule_key=source.rule_key,
                version=source.version + 1,
                previous_version_id=source.id,
                created_by_id=actor.id,
            )
            repository.insert(db, row, mappings[identity])
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except (IntegrityError, OperationalError) as error:
        _database_conflict(db, error)
    return check_rules(db, actor, check_id)
