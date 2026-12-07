"""Keep Tag input validation and direct service authorization independent of HTTP."""

from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.tags.authorization import authorize_tag_assignment
from app.tags.entity_types import TagEntityType
from app.tags.filtering import query_tags
from app.tags.schemas import TagCreate, TagPatch
from app.users.model import User


@pytest.mark.parametrize(
    "payload",
    [
        {"name": None, "slug": "valid"},
        {"name": 123, "slug": "valid"},
        {"name": "valid", "slug": None},
        {"name": "valid", "slug": []},
        {"name": "valid", "slug": "valid", "color": 123},
    ],
)
def test_invalid_input_types_are_validation_errors(payload: dict[str, object]) -> None:
    # Type mistakes must become safe request-validation errors rather than unexpected exceptions.
    with pytest.raises(ValidationError):
        TagCreate.model_validate(payload)


def test_normalization_and_patch_omission() -> None:
    # Validation and schema bounds preserve the same rules as the persisted Tag model.
    create = TagCreate(
        name=" " + "N" * 100 + " ", slug=" CUSTOMER__DATA ", color="#ABC123"
    )
    assert (
        len(create.name) == 100
        and create.slug == "customer-data"
        and create.color == "#abc123"
    )
    assert TagPatch(description=None).model_dump(exclude_unset=True) == {
        "description": None
    }
    assert TagPatch().model_dump(exclude_unset=True) == {}


@pytest.mark.parametrize(
    "value", ["", "-1", "0", "no", "1," * 100 + "1", "9" * 5000, "١"]
)
def test_invalid_query_filters_are_bounded(value: str) -> None:
    # Oversized and unsupported IDs fail before constructing a database query.
    with pytest.raises(HTTPException) as error:
        query_tags([value])
    assert error.value.status_code == 422


def test_comma_separated_and_repeated_filter_ids() -> None:
    # Both supported query encodings share deduplicated all-match semantics.
    filters = query_tags(["1,2", "2"])
    assert filters.ids == (1, 2) and filters.match == "all"


@pytest.mark.parametrize("action", ["assign", "remove", "read"])
def test_disabled_service_actors_are_denied_before_database_access(action) -> None:
    # Service entry points cannot rely exclusively on FastAPI's session dependency.
    db = MagicMock()
    with pytest.raises(HTTPException) as error:
        authorize_tag_assignment(
            db,
            User(id=1, role="admin", is_disabled=True),
            TagEntityType.USE_CASE,
            1,
            action,
        )
    assert error.value.status_code == 403
    db.get.assert_not_called()
    db.scalar.assert_not_called()
