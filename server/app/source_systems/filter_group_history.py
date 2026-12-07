"""A bounded view of persisted Filter Group audit receipts."""

from collections import Counter
from typing import Literal

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.audit.model import AuditRecord
from app.source_systems import filter_group_service as service
from app.source_systems.filter_group_model import FilterGroupMember, FilterGroupPolicy
from app.source_systems.filter_group_schemas import (
    GroupActivity,
    GroupActivityDetail,
    GroupActivityFilter,
)
from app.users.model import User

ActivityCategory = Literal["all", "filter_policies", "filter_group", "authorized_users"]
CATEGORIES: dict[
    str, Literal["filter_policies", "filter_group", "authorized_users"]
] = {
    "source_filter_group_policy": "filter_policies",
    "source_filter_group": "filter_group",
    "source_filter_group_member": "authorized_users",
}


def recorded(fields: dict[str, object], name: str, side: str) -> tuple[bool, object]:
    # Missing creation/deletion state is known absence; omitted and uncaptured values remain unknown.
    field = fields.get(name)
    state = field.get(side) if isinstance(field, dict) else None
    if not isinstance(state, dict):
        return False, None
    if state.get("present") is True and "value" in state:
        return True, state["value"]
    return state.get("reason") == "missing", None


def filter_snapshot(rule: dict[str, object]) -> GroupActivityFilter:
    # Project only persisted exclusion metadata; no expression is executed while reading history.
    def text(key: str) -> str | None:
        value = rule.get(key)
        return value if isinstance(value, str) else None

    enabled = rule.get("enabled")
    return GroupActivityFilter(
        name=text("name"),
        target=text("kind"),
        match=text("match"),
        expression=text("pattern"),
        parent_identity=text("parent_identity"),
        enabled=enabled if isinstance(enabled, bool) else None,
    )


def filter_changes(fields: dict[str, object]) -> list[GroupActivityDetail]:
    # Compare the recorded sides only; current group/policy settings never fill historical gaps.
    def rules(side: str) -> list[dict[str, object]] | None:
        known, value = recorded(fields, "settings", side)
        if known and value is None:
            return []
        items = value.get("scope_rules") if known and isinstance(value, dict) else None
        return (
            [item for item in items if isinstance(item, dict)]
            if isinstance(items, list)
            else None
        )

    before, after = rules("before"), rules("after")
    if before is None or after is None:
        return [
            GroupActivityDetail(
                kind="recorded",
                label="Recorded filter"
                if after is not None
                else "Previously recorded filter",
                after_filter=filter_snapshot(rule) if after is not None else None,
                before_filter=filter_snapshot(rule) if after is None else None,
            )
            for rule in (after if after is not None else before or [])
        ]

    # Stable IDs identify edits. Unique legacy names may connect the same filter; ambiguous renames stay remove/add.
    def name_key(rule: dict[str, object]) -> str | None:
        # Only a recorded text name can identify a legacy filter uniquely.
        name = rule.get("name")
        return name if isinstance(name, str) else None

    def identity_key(rule: dict[str, object]) -> str | None:
        # Shared legacy bulk keys are not individual identities; only unique recorded keys can identify an edit.
        value = rule.get("id") or rule.get("logical_key")
        return value if isinstance(value, str) else None

    counts_before = Counter(name_key(rule) for rule in before)
    counts_after = Counter(name_key(rule) for rule in after)
    ids_before = Counter(identity_key(rule) for rule in before)
    ids_after = Counter(identity_key(rule) for rule in after)
    remaining = list(after)
    result = []
    for old in before:
        identity = identity_key(old)
        index = next(
            (
                i
                for i, new in enumerate(remaining)
                if identity
                and ids_before[identity] == ids_after[identity] == 1
                and identity == identity_key(new)
            ),
            None,
        )
        if index is None:
            index = next(
                (
                    i
                    for i, new in enumerate(remaining)
                    if filter_snapshot(new) == filter_snapshot(old)
                ),
                None,
            )
        if (
            index is None
            and name_key(old) is not None
            and counts_before[name_key(old)] == counts_after[name_key(old)] == 1
        ):
            index = next(
                (
                    i
                    for i, new in enumerate(remaining)
                    if new.get("name") == old.get("name")
                ),
                None,
            )
        if index is None:
            result.append(
                GroupActivityDetail(
                    kind="removed",
                    label="Removed exclusion"
                    if old.get("action") == "exclude"
                    else "Removed filter",
                    before_filter=filter_snapshot(old),
                )
            )
            continue
        new = remaining.pop(index)
        old_view, new_view = filter_snapshot(old), filter_snapshot(new)
        if old_view != new_view:
            result.append(
                GroupActivityDetail(
                    kind="edited",
                    label="Edited filter",
                    before_filter=old_view,
                    after_filter=new_view,
                )
            )
    result.extend(
        GroupActivityDetail(
            kind="added",
            label="Added exclusion"
            if rule.get("action") == "exclude"
            else "Added filter",
            after_filter=filter_snapshot(rule),
        )
        for rule in remaining
    )
    return result


def event_details(row: AuditRecord, names: dict[int, str]) -> list[GroupActivityDetail]:
    # Only approved configuration fields enter the UI; revisions, credentials and arbitrary metadata stay private.
    fields = row.changes or {}
    result = (
        filter_changes(fields)
        if row.object_type == "source_filter_group_policy"
        else []
    )
    allowed = {
        "name": "Name",
        "description": "Description",
        "active": "Active",
        "source_rule_key": "Connected inclusion",
        "domain_id": "Data Domain",
        "user_id": "Authorized user",
    }
    if row.object_type == "source_filter_group_policy":
        allowed = {"status": "Policy status"}
    for field, label in allowed.items():
        if field not in fields:
            continue

        def text(side: str, field_name: str = field) -> str | None:
            # Bind this recorded field while formatting the two historical states.
            known, value = recorded(fields, field_name, side)
            if not known:
                return None
            if (
                field_name == "user_id"
                and isinstance(value, (int, str))
                and str(value).isdigit()
            ):
                identity = int(value)
                return (
                    f"{names[identity]} (user #{identity})"
                    if identity in names
                    else f"User #{identity}"
                )
            if isinstance(value, (dict, list)):
                return None
            return (
                "Not set"
                if value is None
                else "Yes"
                if value is True
                else "No"
                if value is False
                else str(value)
            )

        old, new = text("before"), text("after")
        if old is not None or new is not None:
            result.append(
                GroupActivityDetail(
                    kind="field", label=label, before_text=old, after_text=new
                )
            )
    return result


def event_label(row: AuditRecord) -> str:
    # Specific labels follow recorded operations/fields rather than today's policy status.
    fields = row.changes or {}
    if row.object_type == "source_filter_group_policy":
        _, status = recorded(fields, "status", "after")
        if status == "published":
            return "Published filter policy"
        if row.operation == "create":
            return (
                "Created filter policy draft"
                if status == "draft"
                else "Created filter policy"
            )
        if row.operation == "delete":
            _, previous = recorded(fields, "status", "before")
            return (
                "Discarded filter policy draft"
                if previous == "draft"
                else "Removed filter policy"
            )
        return (
            "Updated exclusion filters"
            if "settings" in fields
            else "Updated filter policy"
        )
    if row.object_type == "source_filter_group_member":
        return (
            "Added an authorized user"
            if row.operation == "create"
            else "Removed an authorized user"
            if row.operation == "delete"
            else "Changed group access or status"
        )
    if "active" in fields and row.operation != "create":
        return "Changed group access or status"
    return (
        "Created mapping group"
        if row.operation == "create"
        else "Removed mapping group"
        if row.operation == "delete"
        else "Updated mapping group"
    )


def actor_label(row: AuditRecord, names: dict[int, str]) -> str:
    # Retain the recorded actor identity even after an account disappears; never use current group membership.
    if row.user_id is not None:
        return names.get(row.user_id, f"User #{row.user_id}")
    if row.agent_id is not None:
        return f"Agent #{row.agent_id}"
    if row.application_id is not None:
        return f"Application #{row.application_id}"
    return row.actor_id or ("Anonymous" if row.actor_kind == "anonymous" else "System")


def group_activity(
    db: Session,
    user: User,
    source_id: int,
    group_id: int,
    offset: int,
    limit: int,
    category: ActivityCategory = "all",
) -> list[GroupActivity]:
    # Persisted source/group links also retain visibility of deleted draft and membership receipts.
    service.group_for(db, user, source_id, group_id, admin=True)
    predicates = [
        and_(
            AuditRecord.object_type == "source_filter_group",
            AuditRecord.object_id == str(group_id),
        )
    ]
    for model in (FilterGroupPolicy, FilterGroupMember):
        ids = select(model.id.cast(AuditRecord.object_id.type)).where(
            model.group_id == group_id
        )
        predicates.append(
            and_(
                AuditRecord.object_type == model.__tablename__,
                AuditRecord.object_id.in_(ids),
            )
        )
    predicates.append(
        and_(
            AuditRecord.subject_type == "data_asset",
            AuditRecord.subject_id == f"source_system:{source_id}",
            AuditRecord.object_type.in_(
                (
                    "source_filter_group_policy",
                    "source_filter_group_member",
                )
            ),
            or_(
                AuditRecord.changes["group_id"]["before"]["value"].as_integer()
                == group_id,
                AuditRecord.changes["group_id"]["after"]["value"].as_integer()
                == group_id,
            ),
        )
    )
    query = select(AuditRecord).where(or_(*predicates))
    if category != "all":
        query = query.where(
            AuditRecord.object_type.in_(
                [kind for kind, value in CATEGORIES.items() if value == category]
            )
        )
    rows = list(
        db.scalars(
            query.order_by(AuditRecord.timestamp.desc(), AuditRecord.id.desc())
            .offset(offset)
            .limit(limit)
        )
    )
    identities = {row.user_id for row in rows if row.user_id is not None}
    for row in rows:
        for side in ("before", "after"):
            _, value = recorded(row.changes or {}, "user_id", side)
            if isinstance(value, (int, str)) and str(value).isdigit():
                identities.add(int(value))
    names = (
        dict(
            db.execute(
                select(User.id, User.username).where(User.id.in_(identities))
            ).all()
        )
        if identities
        else {}
    )
    # Version numbers are immutable and may be looked up; current status/settings never are.
    versions = dict(
        db.execute(
            select(FilterGroupPolicy.id, FilterGroupPolicy.version).where(
                FilterGroupPolicy.group_id == group_id
            )
        ).all()
    )
    result = []
    for row in rows:
        fields = row.changes or {}
        version: int | None = None
        for side in ("after", "before"):
            _, value = recorded(fields, "version", side)
            if isinstance(value, int) and not isinstance(value, bool):
                version = value
                break
        if (
            version is None
            and row.object_type == "source_filter_group_policy"
            and row.object_id.isdigit()
        ):
            version = versions.get(int(row.object_id))
        label = event_label(row)
        details = event_details(row, names)
        # Summary-only legacy records stay readable verbatim without invented details.
        summary = (
            row.description
            if not fields
            else f"{label}{f' · Version {version}' if version is not None else ''}"
        )
        result.append(
            GroupActivity(
                id=row.id,
                actor=actor_label(row, names),
                timestamp=row.timestamp,
                summary=summary,
                category=CATEGORIES[row.object_type],
                label=label if fields else None,
                policy_version=version,
                details=details,
            )
        )
    return result
