"""Resolve shared definitions and reconcile bounded, authoritative asset snapshots."""

from dataclasses import dataclass
from hashlib import sha256
from time import monotonic

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.tags.entity_types import TagEntityType
from app.tags.models import Tag, TagAssignment
from app.tags.validation import validate_name


@dataclass(frozen=True)
class TagResolution:
    ids: dict[str, int]
    created: int


@dataclass(frozen=True)
class TagBatch:
    definitions_created: int = 0
    definitions_reused: int = 0
    assignments_added: int = 0
    assignments_changed: int = 0
    assignments_removed: int = 0
    registration_seconds: float = 0.0


def resolve_names(db: Session, names: set[str]) -> TagResolution:
    # Digest slugs preserve punctuation in the canonical provider key.
    names = {validate_name(name) for name in names}
    if not names:
        return TagResolution({}, 0)

    def lookup(keys: set[str] | list[str]) -> dict[str, int]:
        # Resolve one bounded batch under the registry's exact-name collation.
        return {
            name: tag_id
            for name, tag_id in db.execute(
                select(Tag.name, Tag.id).where(Tag.name.in_(keys))
            )
        }

    found = lookup(names)
    registered = 0
    missing = sorted(names - found.keys())
    if missing:
        for attempt in range(3):
            rows = [
                {
                    "name": name,
                    "slug": "source-tag-"
                    + sha256(f"{attempt}:{name}".encode()).hexdigest(),
                }
                for name in missing
            ]
            # An administrator may have already used the generated slug. Retry
            # only unresolved names with a new deterministic slug candidate.
            for offset in range(0, len(rows), 1000):
                created = db.execute(
                    insert(Tag)
                    .values(rows[offset : offset + 1000])
                    .on_conflict_do_nothing()
                    .returning(Tag.name, Tag.id)
                )
                new_ids = {name: tag_id for name, tag_id in created}
                found.update(new_ids)
                registered += len(new_ids)
            missing = sorted(names - found.keys())
            if not missing:
                break
            found.update(lookup(missing))
            missing = sorted(names - found.keys())
            if not missing:
                break
        if missing:
            raise ValueError("Unable to resolve source tag names")
    return TagResolution(found, registered)


def reconcile_assets(
    db: Session, source_id: int, snapshots: dict[int, dict[str, str | None]]
) -> TagBatch:
    # An empty dict for an asset is affirmative absence. Omit assets with any
    # retrieval failure so they never enter the source-owned deletion set.
    if not snapshots:
        return TagBatch()
    # Prefer the exact lowercase source spelling, then choose a stable variant.
    snapshots = {
        asset_id: {
            validate_name(name): tags[name]
            for name in sorted(tags, key=lambda key: (key == validate_name(key), key))
        }
        for asset_id, tags in snapshots.items()
    }
    registration_started = monotonic()
    definitions = resolve_names(
        db, {name for tags in snapshots.values() for name in tags}
    )
    registration_seconds = monotonic() - registration_started
    kind = TagEntityType.DATA_ASSET.value
    existing = {
        (entity_id, tag_id): (assignment_id, value)
        for assignment_id, entity_id, tag_id, value in db.execute(
            select(
                TagAssignment.id,
                TagAssignment.entity_id,
                TagAssignment.tag_id,
                TagAssignment.value,
            ).where(
                TagAssignment.source_system_id == source_id,
                TagAssignment.entity_type == kind,
                TagAssignment.entity_id.in_(snapshots),
            )
        )
    }
    desired = {
        (entity_id, definitions.ids[name]): value
        for entity_id, tags in snapshots.items()
        for name, value in tags.items()
    }
    removed = [existing[key][0] for key in existing.keys() - desired.keys()]
    if removed:
        db.execute(delete(TagAssignment).where(TagAssignment.id.in_(removed)))
    changes = [
        {
            "entity_id": entity_id,
            "entity_type": kind,
            "tag_id": tag_id,
            "source_system_id": source_id,
            "value": value,
        }
        for (entity_id, tag_id), value in sorted(desired.items())
        if (entity_id, tag_id) not in existing
        or existing[entity_id, tag_id][1] != value
    ]
    # Bound INSERT parameter counts even when every selected asset has many tags.
    for offset in range(0, len(changes), 1000):
        statement = insert(TagAssignment).values(changes[offset : offset + 1000])
        db.execute(
            statement.on_conflict_do_update(
                constraint="uq_tag_assignments_target",
                set_={
                    "value": statement.excluded.value,
                    "updated_at": func.timezone("UTC", func.clock_timestamp()),
                },
                where=TagAssignment.value.is_distinct_from(statement.excluded.value),
            )
        )

    added = len(desired.keys() - existing.keys())
    return TagBatch(
        definitions_created=definitions.created,
        definitions_reused=len(definitions.ids) - definitions.created,
        assignments_added=added,
        assignments_changed=len(changes) - added,
        assignments_removed=len(removed),
        registration_seconds=registration_seconds,
    )
