from datetime import datetime
from unittest.mock import MagicMock

from sqlalchemy.dialects import postgresql

from app.assets.model import Asset
from app.assets.ownership_service import resolve_ownership
from app.users.model import User

SINCE = datetime(2026, 10, 19, 12, 0)


def asset(identifier: int, owner: int | None = None) -> Asset:
    return Asset(
        id=identifier,
        name=f"asset-{identifier}",
        data_owner_id=owner,
        data_owner_since=SINCE if owner else None,
    )


def session(levels: list[list[Asset]]) -> MagicMock:
    db = MagicMock()
    db.get.side_effect = lambda _, identifier: User(
        id=identifier, username=f"user-{identifier}", firstname="Alex", lastname="Owner"
    )
    db.scalars.side_effect = [MagicMock(all=lambda rows=rows: rows) for rows in levels]
    return db


def test_direct_assignment_avoids_hierarchy_queries() -> None:
    db = session([])
    result = resolve_ownership(asset(4, 7), db)
    assert result.effective is not None
    assert result.effective.owner.id == 7
    assert result.effective.owner_since == SINCE
    assert result.effective.asset_id == 4
    db.scalars.assert_not_called()


def test_nearest_ancestor_wins_without_changing_descendants() -> None:
    child, table, database = asset(4), asset(3, 8), asset(2, 7)
    db = session([[table], [database]])
    result = resolve_ownership(child, db)
    assert result.effective is not None
    assert result.effective.owner.id == 8
    assert child.data_owner_id is None
    assert db.scalars.call_count == 1
    db.commit.assert_not_called()
    sql = str(
        db.scalars.call_args.args[0].compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert "asset_relationship_type.code = 'contains'" in sql
    assert "LIMIT" not in sql
    assert "asset.id NOT IN (4)" in sql


def test_arbitrary_depth_inheritance_and_unowned_state() -> None:
    db = session([[asset(3)], [asset(2)], [asset(1, 7)]])
    result = resolve_ownership(asset(4), db)
    assert result.effective is not None
    assert result.effective.asset_id == 1
    assert result.effective.owner_since == SINCE
    assert resolve_ownership(asset(4), session([[]])).effective is None


def test_equal_depth_conflicts_are_explicit_and_shared_owners_agree() -> None:
    result = resolve_ownership(asset(4), session([[asset(3, 8), asset(2, 7)]]))
    assert result.effective is None
    assert [item.asset_id for item in result.conflicts] == [2, 3]
    result = resolve_ownership(asset(4), session([[asset(3, 7), asset(2, 7)]]))
    assert result.conflicts == []
    assert result.effective is not None
    assert result.effective.asset_id == 2
