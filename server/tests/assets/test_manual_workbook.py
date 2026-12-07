"""Verify Manual Asset workbook templates, row validation and atomic confirmation."""

from io import BytesIO
from uuid import uuid4

from openpyxl import load_workbook

from app.assets.definition_service import MIME
from app.assets.manual_workbook import HEADERS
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


def filled(template: bytes, rows: list[tuple]) -> dict[str, tuple[str, bytes, str]]:
    # Exercise the actual downloaded template and preserve Excel's cell types.
    book = load_workbook(BytesIO(template))
    sheet = book["Assets"]
    for row in rows:
        sheet.append(row)
    stream = BytesIO()
    book.save(stream)
    book.close()
    return {"file": ("assets.xlsx", stream.getvalue(), MIME)}


def test_manual_workbook_reviews_and_commits_atomically(world, transport):
    # Scope review and writes to the selected Manual database.
    # Match the application session, which does not flush while running validation queries.
    world.db.autoflush = False
    admin = world.requester
    admin.role = "admin"
    code = f"workbook_{uuid4().hex[:10]}"
    source = SourceSystem(code=code, name=code, source_type="manual")
    world.db.add(source)
    world.db.commit()
    login(transport, admin)
    base = f"/manual-sources/{code}/assets"
    route = f"{base}/workbook"
    response = transport.get(f"{route}/template")
    assert response.status_code == 200
    template = response.content
    book = load_workbook(BytesIO(template))
    sheet = book["Assets"]
    assert tuple(cell.value for cell in sheet[1]) == HEADERS
    assert len(sheet.data_validations.dataValidation) == 2
    book.close()
    table = f"{code}::manual://{code}/schema/audit/Policies"
    column = table + "/PolicyId"

    # Invalid rows block the whole upload even when another row is valid.
    invalid = filled(
        template,
        [
            (table, "table", None, "Policies"),
            (column, "column", table, None, "integer", False, 0),
            (table, "table"),
        ],
    )
    reviewed = transport.post(f"{route}/preview", files=invalid).json()
    assert reviewed["token"] is None
    assert [issue["row"] for issue in reviewed["issues"]] == [3, 4]
    assert (
        transport.post(
            f"{route}/import", files=invalid, data={"token": "0.invalid"}
        ).status_code
        == 409
    )
    assert transport.get(base).json()["items"] == []

    # Parents can follow their Columns in Excel, and FALSE remains a real value.
    initial = filled(
        template,
        [
            (column, "column", table, None, "integer", False, 1),
            (table, "table", None, "Policies"),
        ],
    )
    reviewed = transport.post(f"{route}/preview", files=initial).json()
    assert reviewed["created"] == 2 and reviewed["token"]
    assert transport.get(base).json()["items"] == []
    response = transport.post(
        f"{route}/import", files=initial, data={"token": reviewed["token"]}
    )
    assert response.status_code == 200, response.text
    assert response.json() == {"created": 2, "updated": 0, "unchanged": 0}
    found = transport.get(base, params={"global_asset_name": column}).json()
    assert found["parent_global_asset_name"] == table and found["nullable"] is False

    # A stale review cannot overwrite a concurrent single-Asset edit.
    updates = filled(template, [(column, "column", table, "Policy key")])
    reviewed = transport.post(f"{route}/preview", files=updates).json()
    assert reviewed["updated"] == 1 and reviewed["token"]
    assert (
        transport.patch(
            base,
            json={
                "global_asset_name": column,
                "version": found["version"],
                "description": "Other edit",
            },
        ).status_code
        == 200
    )
    assert (
        transport.post(
            f"{route}/import", files=updates, data={"token": reviewed["token"]}
        ).status_code
        == 409
    )
    reviewed = transport.post(f"{route}/preview", files=updates).json()
    assert (
        transport.post(
            f"{route}/import", files=updates, data={"token": reviewed["token"]}
        ).status_code
        == 200
    )
    found = transport.get(base, params={"global_asset_name": column}).json()
    assert found["description"] == "Policy key"
    assert found["data_type"] == "integer" and found["nullable"] is False
    assert len(transport.get(base).json()["items"]) == 2
