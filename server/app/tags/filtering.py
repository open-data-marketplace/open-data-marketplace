"""Shared bounded query parsing and SQL filtering for catalogue Tag searches."""

from dataclasses import dataclass
from typing import Annotated, Literal

from fastapi import Depends, HTTPException, Query
from sqlalchemy import ColumnElement, func, select, true

from app.tags.entity_types import TagEntityType
from app.tags.models import TagAssignment


@dataclass(frozen=True)
class TagFilter:
    # Deduplicated IDs keep all-match semantics stable when a client repeats a Tag.
    ids: tuple[int, ...] = ()
    match: Literal["all", "any"] = "all"


def query_tags(
    tag_ids: Annotated[list[str] | None, Query(max_length=100)] = None,
    tag_match: Literal["all", "any"] = "all",
) -> TagFilter:
    # Accept comma-separated and repeated query parameters without unbounded SQL lists.
    values = [part for group in tag_ids or [] for part in group.split(",")]
    if len(values) > 100 or any(
        len(value) > 19
        or not value.isascii()
        or not value.isdecimal()
        or not 0 < int(value) <= 9223372036854775807
        for value in values
    ):
        raise HTTPException(422, "Supply at most 100 positive Tag IDs")
    return TagFilter(tuple(dict.fromkeys(int(value) for value in values)), tag_match)


TagFilters = Annotated[TagFilter, Depends(query_tags)]


def tag_predicate(
    entity_type: TagEntityType, identity: ColumnElement[int], filters: TagFilter | None
) -> ColumnElement[bool]:
    # Filter before paging/counting, without multiplying entity rows through joins.
    if filters is None or not filters.ids:
        return true()
    targets = select(TagAssignment.entity_id).where(
        TagAssignment.entity_type == entity_type.value,
        TagAssignment.tag_id.in_(filters.ids),
    )
    if filters.match == "all":
        targets = targets.group_by(TagAssignment.entity_id).having(
            func.count(func.distinct(TagAssignment.tag_id)) == len(set(filters.ids))
        )
    return identity.in_(targets)
