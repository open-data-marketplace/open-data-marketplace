"""Exercise inline editing scopes and atomic updates against PostgreSQL."""

from uuid import uuid4

from app.source_systems.model import SourceSystem
from tests.external_applications.test_external_applications_mysql import (
    login,
)
from tests.external_applications.test_external_applications_mysql import (
    pytestmark as pytestmark,
)
from tests.external_applications.test_external_applications_mysql import (
    transport as transport,
)
from tests.external_applications.test_external_applications_mysql import (
    world as world,
)


def test_manual_editor_saves_only_scoped_assets_and_rolls_back_stale_batches(
    world, transport
):
    # Use real session authentication and register one Manual database and one scannable source.
    admin = world.requester
    admin.role = "admin"
    code = f"editor_{uuid4().hex[:10]}"
    world.db.add_all(
        [
            SourceSystem(code=code, name=code, source_type="manual"),
            SourceSystem(
                code=code + "_mysql", name=code + "_mysql", source_type="mysql"
            ),
        ]
    )
    world.db.commit()
    login(transport, admin)
    base = f"/manual-sources/{code}/assets"
    editor = base + "/editor"
    assert (
        transport.get(f"/manual-sources/{code}_mysql/assets/editor").status_code == 404
    )
    prefix = f"{code}::manual://{code}/"
    table, view = prefix + "Policies", prefix + "ActivePolicies"
    for name, kind, parent in [
        (table, "table", None),
        (view, "view", None),
        (table + "/PolicyId", "column", table),
        (table + "/StartDate", "column", table),
        (view + "/PolicyId", "column", view),
    ]:
        response = transport.post(
            base,
            json={
                "global_asset_name": name,
                "asset_type": kind,
                "parent_global_asset_name": parent,
            },
        )
        assert response.status_code == 201, response.text

    # The root editor contains Tables and Views and accepts description changes only.
    root = transport.get(editor).json()
    assert [row["name"] for row in root] == ["ActivePolicies", "Policies"]
    assert (
        transport.patch(
            editor, json={"edits": [edit(root[0], data_type="integer")]}
        ).status_code
        == 422
    )
    assert (
        transport.patch(
            editor,
            json={
                "edits": [
                    edit(root[0], description="Active policies"),
                    edit(root[1], description="Policy records"),
                ]
            },
        ).status_code
        == 204
    )

    # A parent editor exclusively returns its own Columns and preserves false and explicit clears.
    scoped = f"{editor}?parent_asset_id={root[1]['id']}"
    children = transport.get(scoped).json()
    first, second = children
    assert [row["name"] for row in children] == ["PolicyId", "StartDate"]
    cross_scope = f"{editor}?parent_asset_id={root[0]['id']}"
    other = transport.get(cross_scope).json()[0]
    assert (
        transport.patch(
            scoped,
            json={
                "edits": [
                    edit(first, description="Draft"),
                    edit(other, description="Outside parent"),
                ]
            },
        ).status_code
        == 409
    )
    assert (
        transport.patch(
            base, json=edit(second, description="Concurrent write")
        ).status_code
        == 200
    )
    assert (
        transport.patch(
            scoped,
            json={
                "edits": [
                    edit(first, description="Draft"),
                    edit(second, description="Stale write"),
                ]
            },
        ).status_code
        == 409
    )
    current = transport.get(scoped).json()
    assert current[0]["description"] is None
    assert current[1]["description"] == "Concurrent write"
    assert (
        transport.patch(
            scoped,
            json={
                "edits": [
                    edit(
                        current[0],
                        data_type="integer",
                        nullable=False,
                        ordinal_position=1,
                    ),
                    edit(current[1], description=None, ordinal_position=2),
                ]
            },
        ).status_code
        == 204
    )
    current = transport.get(scoped).json()
    assert current[0]["nullable"] is False and current[0]["data_type"] == "integer"
    assert current[1]["description"] is None and current[1]["ordinal_position"] == 2

    # Read-only users cannot enter the editor or save using a copied request.
    login(transport, world.owner)
    assert transport.get(scoped).status_code == 403
    assert (
        transport.patch(
            scoped, json={"edits": [edit(current[0], description="Unauthorized")]}
        ).status_code
        == 403
    )


def edit(row: dict, **changes) -> dict:
    # Reuse the locator and version captured by the editor's read.
    return {
        "global_asset_name": row["global_asset_name"],
        "version": row["version"],
        **changes,
    }
