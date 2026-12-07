"""Real PostgreSQL round trips preserve every-or-nothing Asset stewardship."""

from io import BytesIO
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.assets import definition_service as service
from app.assets.history_model import AssetHistory
from app.assets.model import Asset, AssetRelationship, AssetRelationshipType, AssetType
from app.assets.schemas import AssetBusinessMetadataUpdate
from app.assets.service import update_asset_business_metadata
from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.main import app
from app.users.model import User
from tests.source_systems.test_scan_policy_mysql import world as world


def workbook(rows, headers=service.HEADERS):
    # Build ordinary user-edited workbooks without bypassing the parser under test.
    book = Workbook()
    sheet = book.active
    assert sheet is not None
    sheet.append(headers)
    for row in rows:
        sheet.append(row)
    output = BytesIO()
    book.save(output)
    book.close()
    return output.getvalue()


@pytest.fixture
def hierarchy(world):
    # Two nested Tables prove scope follows containment rather than list-page pagination.
    db, _factory, actor, source, _domains = world
    types = {kind.code: kind.id for kind in db.scalars(select(AssetType))}
    root = Asset(
        asset_type_id=types["database"],
        name="finance",
        source_system_id=source.id,
        external_qualified_name="finance",
        description="Database definition",
    )
    table = Asset(
        asset_type_id=types["table"],
        name="customers",
        source_system_id=source.id,
        external_qualified_name="finance.customers",
        description="Old table definition",
    )
    column = Asset(
        asset_type_id=types["column"],
        name="customer_id",
        source_system_id=source.id,
        external_qualified_name="finance.customers.customer_id",
        description="Old column definition",
    )
    other = Asset(
        asset_type_id=types["table"],
        name="other",
        source_system_id=source.id,
        external_qualified_name="finance.other",
        description="Outside scope",
    )
    db.add_all([root, table, column, other])
    # Provider-owned descriptions must become curated wording when this Excel flow changes them.
    table.origin = "discovered"
    table.metadata_json = {
        "_source_sync": {
            "connector_type": "unity_catalog",
            "field_ownership": {"description": "source"},
        }
    }
    db.flush()
    contains = db.scalar(
        select(AssetRelationshipType.id).where(AssetRelationshipType.code == "contains")
    )
    db.add_all(
        [
            AssetRelationship(
                relationship_type_id=contains,
                source_asset_id=parent.id,
                target_asset_id=child.id,
            )
            for parent, child in ((root, table), (table, column))
        ]
    )
    db.commit()
    return db, actor, root, table, column, other


def test_export_exact_contract_and_containment(hierarchy):
    db, _actor, root, table, column, other = hierarchy
    book = load_workbook(BytesIO(service.export_definitions(db, root.id)))
    assert book.sheetnames == ["Definitions"]
    sheet = book.active
    assert sheet is not None
    rows = list(sheet.values)
    assert rows[0] == service.HEADERS
    assert {str(row[0]) for row in rows[1:]} == {
        service.global_asset_name(asset) for asset in (root, table, column)
    }
    assert service.global_asset_name(other) not in {str(row[0]) for row in rows[1:]}
    assert len(service.scope_assets(db, table.id)) == 2
    assert len(service.scope_assets(db, column.id)) == 1
    book.close()


def test_preview_then_atomic_import_keeps_blanks_and_history(hierarchy):
    db, actor, root, table, column, _other = hierarchy
    content = workbook(
        [
            (service.global_asset_name(table), "  Curated table  "),
            (service.global_asset_name(column), " "),
            (service.global_asset_name(root), root.description),
        ]
    )
    preview = service.preview_definitions(db, root.id, actor, content)
    assert not preview.issues and preview.token
    assert (preview.changed, preview.unchanged, preview.blank) == (1, 1, 1)
    assert table.description == "Old table definition"
    result = service.import_definitions(db, root.id, actor, content, preview.token)
    assert result.updated == 1
    assert table.description == "Curated table"
    assert (
        table.metadata_json["_source_sync"]["field_ownership"]["description"]
        == "steward"
    )
    assert column.description == "Old column definition"
    history = db.scalars(
        select(AssetHistory).where(AssetHistory.asset_id == table.id)
    ).all()
    assert len(history) == 1 and history[0].user_id == actor.id
    assert history[0].change_category == "business_metadata"


@pytest.mark.parametrize(
    "bad_row",
    [
        ("unknown", "bad"),
        (None, "bad"),
        ("out-of-scope", "bad"),
        ("duplicate", "bad"),
        ("too-long", "x" * 1001),
        ("formula", "=1+1"),
        ("numeric", 123),
    ],
)
def test_invalid_row_blocks_the_entire_file(hierarchy, bad_row):
    db, actor, root, table, column, other = hierarchy
    name = {
        "out-of-scope": service.global_asset_name(other),
        "duplicate": service.global_asset_name(table),
        "too-long": service.global_asset_name(column),
        "formula": service.global_asset_name(column),
        "numeric": service.global_asset_name(column),
    }.get(bad_row[0], bad_row[0])
    content = workbook(
        [(service.global_asset_name(table), "Must not save"), (name, bad_row[1])]
    )
    preview = service.preview_definitions(db, root.id, actor, content)
    assert preview.issues and preview.token is None
    assert any(issue.row == 3 for issue in preview.issues)
    with pytest.raises(HTTPException):
        service.import_definitions(db, root.id, actor, content, "invalid")
    db.refresh(table)
    assert table.description == "Old table definition"


@pytest.mark.parametrize(
    "headers",
    [
        ("global_asset_name", "Description"),
        ("description", "global_asset_name"),
        ("global_asset_name",),
        (*service.HEADERS, "extra"),
    ],
)
def test_exact_headers_are_mandatory(headers):
    # Even a correctly named Asset cannot compensate for a changed workbook contract.
    rows, issues = service.parse_workbook(workbook([("some-name", "text")], headers))
    assert not rows and issues and "headers" in issues[0].message


def test_concurrent_edit_and_modified_attachment_require_new_preview(hierarchy):
    db, actor, root, table, _column, _other = hierarchy
    name = service.global_asset_name(table)
    content = workbook([(name, "Excel proposal")])
    preview = service.preview_definitions(db, root.id, actor, content)
    assert preview.token
    with pytest.raises(HTTPException) as mismatch:
        service.import_definitions(
            db, root.id, actor, workbook([(name, "Changed attachment")]), preview.token
        )
    assert mismatch.value.status_code == 409
    update_asset_business_metadata(
        table.id,
        AssetBusinessMetadataUpdate(description="Another steward's change"),
        db,
        actor,
    )
    with pytest.raises(HTTPException) as stale:
        service.import_definitions(db, root.id, actor, content, preview.token)
    assert stale.value.status_code == 409
    db.refresh(table)
    assert table.description == "Another steward's change"


def test_failure_after_staging_rolls_back_all_changes(hierarchy, monkeypatch):
    db, actor, root, table, column, _other = hierarchy
    content = workbook(
        [
            (service.global_asset_name(asset), "New definition")
            for asset in (table, column)
        ]
    )
    preview = service.preview_definitions(db, root.id, actor, content)
    assert preview.token

    def fail(_db):
        # Simulate persistence failing after both proposed replacements have been staged.
        raise SQLAlchemyError("fixture failure")

    monkeypatch.setattr(service, "finalize_history_unit", fail)
    with pytest.raises(HTTPException):
        service.import_definitions(db, root.id, actor, content, preview.token)
    db.refresh(table)
    db.refresh(column)
    assert table.description == "Old table definition"
    assert column.description == "Old column definition"


def test_permission_checks_and_signed_actor_scope_and_expiry(hierarchy, monkeypatch):
    db, actor, root, table, _column, _other = hierarchy
    guest = User(username=uuid4().hex, email="", password="unused", role="guest")
    db.add(guest)
    db.commit()
    content = workbook([(service.global_asset_name(table), "New definition")])
    with pytest.raises(HTTPException) as denied:
        service.preview_definitions(db, root.id, guest, content)
    assert denied.value.status_code == 403
    preview = service.preview_definitions(db, root.id, actor, content)
    assert preview.token
    with pytest.raises(HTTPException):
        service.import_definitions(db, table.id, actor, content, preview.token)
    monkeypatch.setattr(service.time, "time", lambda: 9999999999)
    with pytest.raises(HTTPException):
        service.import_definitions(db, root.id, actor, content, preview.token)


def test_invalid_workbooks_are_rejected():
    # Corrupt archives, extra worksheets, empty files and formulas never reach persistence.
    assert service.parse_workbook(b"not an xlsx")[1]
    assert service.parse_workbook(workbook([]))[1]
    assert service.parse_workbook(workbook([("name", "value", "extra")]))[1]
    book = Workbook()
    book.create_sheet("Extra")
    output = BytesIO()
    book.save(output)
    book.close()
    assert service.parse_workbook(output.getvalue())[1]


def test_http_download_preview_confirmation_and_invalid_extension(hierarchy):
    db, actor, root, table, _column, _other = hierarchy

    def database():
        # Endpoint calls share this fixture-owned PostgreSQL catalogue, never development data.
        yield db

    previous = dict(app.dependency_overrides)
    app.dependency_overrides[get_db] = database
    app.dependency_overrides[get_current_user] = lambda: actor
    try:
        client = TestClient(app, headers={"X-Marketplace-CSRF": "1"})
        response = client.get(f"/assets/{root.id}/definitions/excel")
        assert (
            response.status_code == 200
            and response.headers["content-type"] == service.MIME
        )
        content = workbook([(service.global_asset_name(table), "HTTP definition")])
        files = {"file": ("definitions.xlsx", content, service.MIME)}
        response = client.post(f"/assets/{root.id}/definitions/preview", files=files)
        assert response.status_code == 200 and response.json()["token"]
        result = client.post(
            f"/assets/{root.id}/definitions/import",
            files=files,
            data={"token": response.json()["token"]},
        )
        assert result.status_code == 200 and result.json() == {"updated": 1}
        assert (
            client.post(
                f"/assets/{root.id}/definitions/preview",
                files={"file": ("definitions.csv", content)},
            ).status_code
            == 422
        )
        app.dependency_overrides.pop(get_current_user)
        assert client.get(f"/assets/{root.id}/definitions/excel").status_code == 401
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)
