"""Real API round trips and transactional staging on the supported isolated PostgreSQL database."""

from datetime import timedelta
from io import BytesIO
from typing import Literal
from unittest.mock import patch

import pytest
from openpyxl import load_workbook
from sqlalchemy import event, func, select

from app.audit.model import AuditRecord
from app.audit.query import list_audit_records
from app.business_terms import service as terms
from app.business_terms.models.term import BusinessTerm
from app.business_terms.schemas import (
    BusinessTermCreate,
    TermProperty,
    WorkingRevisionWrite,
)
from app.core.database.session import engine
from app.core.dependencies import get_current_user
from app.glossaries.excel import repository, service
from app.glossaries.excel.model import ExcelImport, ExcelImportRow
from app.glossaries.excel.workbook import COLUMNS, MIME, build_workbook
from app.glossaries.model import Glossary
from app.main import app
from app.relationships.models.relationship import BusinessTermRelationship
from app.relationships.models.relationship_type import RelationshipType
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User
from tests.business_terms.test_business_term_creation_mysql import CreationWorld
from tests.business_terms.test_business_term_creation_mysql import (
    world as creation_world,
)
from tests.glossaries.excel.test_glossary_excel import modify

world = creation_world
pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires migrated isolated PostgreSQL ending in _test",
)


def test_import_options_use_deployment_limits(world: CreationWorld, monkeypatch):
    # The wizard receives deployment settings only after the normal glossary-management check.
    monkeypatch.setenv("GLOSSARY_EXCEL_MAX_UPLOAD_BYTES", "2097152")
    response = world.client.get(f"/glossaries/{world.glossary.id}/excel-import-options")
    assert response.status_code == 200
    assert response.json() == {
        "max_upload_bytes": 2097152,
        "max_rows": 5000,
        "session_hours": 24,
    }
    world.actor.role = "guest"
    world.db.commit()
    assert (
        world.client.get(
            f"/glossaries/{world.glossary.id}/excel-import-options"
        ).status_code
        == 403
    )


def path(world: CreationWorld) -> str:
    # All operations are scoped to the fixture glossary; other glossaries remain independent.
    return f"/glossaries/{world.glossary.id}"


def create(
    world: CreationWorld,
    name="Account",
    status: Literal["draft", "published"] = "draft",
) -> BusinessTerm:
    # Existing lifecycle services create every baseline term, including its immutable content revision.
    return terms.create_term(
        world.db,
        BusinessTermCreate(
            glossary_id=world.glossary.id,
            name=name,
            definition="Original meaning",
            status=status,
            business_term_owner_id=world.actor.id,
            properties=[TermProperty(name="Source", value="Finance")],
        ),
        world.actor,
    )


def new_row(world: CreationWorld, **changes):
    # Blank identities create proposals; owner display names are never a matching key.
    values = dict.fromkeys(COLUMNS)
    values.update(
        name="New Concept",
        definition="Meaning",
        owner_email=world.actor.email,
        properties="[]",
    )
    values.update(changes)
    return values


def upload(world: CreationWorld, content: bytes):
    # Use normal multipart parsing and the configured file media type.
    return world.client.post(
        f"{path(world)}/excel-imports", files={"file": ("glossary.xlsx", content, MIME)}
    )


def commit(world: CreationWorld, staged):
    # Reviewers commit exactly the import version returned by the latest preview/remediation.
    return world.client.post(
        f"{path(world)}/excel-imports/{staged.json()['id']}/commit",
        headers={"If-Match": staged.headers["ETag"]},
    )


def exported(world: CreationWorld) -> bytes:
    # An export includes the whole authorized glossary, independently of list pagination.
    response = world.client.get(f"{path(world)}/export/excel")
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == MIME
    assert "attachment" in response.headers["content-disposition"]
    return response.content


def count_terms(world: CreationWorld) -> int:
    # Counts inspect only this isolated test glossary and prove staging never edits catalogue content.
    return (
        world.db.scalar(
            select(func.count())
            .select_from(BusinessTerm)
            .where(BusinessTerm.glossary_id == world.glossary.id)
        )
        or 0
    )


@pytest.mark.parametrize("status", ["draft", "published"])
def test_unchanged_roundtrip_keeps_identity_history_and_properties(
    world: CreationWorld, status
):
    # An unchanged workbook creates no new revision, version increment or relationship side effect.
    term = create(world, status=status)
    before = (term.row_version, term.working_revision_id, term.published_revision_id)
    staged = upload(world, exported(world))
    assert staged.status_code == 201, staged.text
    assert staged.json()["summary"]["unchanged"] == 1
    assert count_terms(world) == 1
    result = commit(world, staged)
    assert result.status_code == 200, result.text
    assert result.json()["unchanged_ids"] == [term.id]
    assert (
        term.row_version,
        term.working_revision_id,
        term.published_revision_id,
    ) == before
    assert commit(world, staged).json() == result.json()
    assert count_terms(world) == 1


@pytest.mark.parametrize("status", [None, "draft", "published"])
def test_new_terms_are_only_created_at_commit(world: CreationWorld, status):
    # New blank-ID rows default to draft and use the same creation/publication checks as normal forms.
    staged = upload(
        world,
        build_workbook(
            world.glossary.id,
            [new_row(world, status=status, owner_name="Never a user identifier")],
        ),
    )
    assert staged.status_code == 201, staged.text
    assert staged.json()["summary"]["new"] == 1 and count_terms(world) == 0
    result = commit(world, staged)
    assert result.status_code == 200, result.text
    term = world.db.get(BusinessTerm, result.json()["created_ids"][0])
    assert term is not None and term.status == (status or "draft")
    assert term.business_term_owner_id == world.actor.id
    assert commit(world, staged).json() == result.json()


def test_edit_definition_and_owner_email_preserves_other_attributes(
    world: CreationWorld,
):
    # Case/whitespace normalization resolves a unique existing account; absent property columns retain the exact ordered values.
    term = create(world)
    other = User(
        username=f"other-{world.name}",
        email=f"other-{world.name}@example.test",
        password="unused",
        role="guest",
    )
    world.db.add(other)
    world.db.commit()

    def edit(book):
        # Only editable cells change; technical identity and row-version tokens survive Excel editing.
        sheet = book["Business Terms"]
        sheet["C2"] = "Updated financial meaning"
        sheet["E2"] = f"  {other.email.upper()}  "
        sheet.delete_cols(7)

    staged = upload(world, modify(exported(world), edit))
    assert staged.json()["summary"]["updated"] == 1, staged.text
    assert term.definition == "Original meaning"
    result = commit(world, staged)
    assert result.status_code == 200, result.text
    assert term.id == result.json()["updated_ids"][0]
    assert (
        term.definition == "Updated financial meaning"
        and term.business_term_owner_id == other.id
    )
    assert (
        terms.get_working_revision(world.db, term.id, world.actor)[1]
        .properties[0]
        .value
        == "Finance"
    )


@pytest.mark.parametrize(
    "owner,code",
    [
        (None, "owner_required"),
        ("nobody@example.test", "unknown_owner"),
        ("duplicate@example.test", "ambiguous_owner"),
    ],
)
def test_invalid_owner_email_is_remediable_not_a_user_creation_request(
    world: CreationWorld, owner, code
):
    # Duplicate emails are legal in today's user table, so import must refuse an ambiguous identity.
    if code == "ambiguous_owner":
        world.db.add_all(
            [
                User(
                    username=f"duplicate-{index}-{world.name}",
                    email="Duplicate@example.test",
                    password="unused",
                )
                for index in range(2)
            ]
        )
        world.db.commit()
    staged = upload(
        world, build_workbook(world.glossary.id, [new_row(world, owner_email=owner)])
    )
    assert staged.status_code == 201 and staged.json()["summary"]["invalid"] == 1
    assert code in {item["code"] for item in staged.json()["rows"][0]["issues"]}
    assert commit(world, staged).status_code == 409 and count_terms(world) == 0


@pytest.mark.parametrize(
    "kind",
    [
        "duplicate_id",
        "duplicate_name",
        "existing_name",
        "bad_status",
        "protected",
        "malformed_id",
    ],
)
def test_workbook_conflicts_block_the_entire_batch(world: CreationWorld, kind):
    # Bad rows never permit unrelated valid proposals to slip through as a partial import.
    term = create(world)
    original = exported(world)

    def edit(book):
        # Exercise actual workbook rows, rather than forging a prepared service command.
        sheet = book["Business Terms"]
        if kind == "duplicate_id":
            sheet.append([cell.value for cell in sheet[2]])
        elif kind in {"duplicate_name", "existing_name"}:
            row = new_row(
                world, name="account" if kind == "existing_name" else "Duplicate"
            )
            if kind == "duplicate_name":
                sheet.append([row.get(key) for key in COLUMNS])
            sheet.append([row.get(key) for key in COLUMNS])
        elif kind == "bad_status":
            sheet["D2"] = "retired"
        elif kind == "protected":
            sheet["H2"] = str(term.row_version + 1)
        else:
            sheet["A2"] = "not-an-id"

    staged = upload(world, modify(original, edit))
    assert staged.status_code == 201, staged.text
    assert staged.json()["summary"]["invalid"] > 0
    assert commit(world, staged).status_code == 409
    assert count_terms(world) == 1 and term.definition == "Original meaning"


def test_cross_glossary_ids_and_workbook_scope_are_rejected(world: CreationWorld):
    # Signed exported identities remain bound to one glossary and cannot become cross-glossary updates.
    create(world)
    other = Glossary(
        name=f"other-{world.name}",
        description="",
        domain_id=world.glossary.domain_id,
        glossary_owner_id=world.actor.id,
    )
    world.db.add(other)
    world.db.commit()
    content = exported(world)
    response = world.client.post(
        f"/glossaries/{other.id}/excel-imports",
        files={"file": ("other.xlsx", content, MIME)},
    )
    assert response.status_code == 422
    foreign = terms.create_term(
        world.db,
        BusinessTermCreate(
            glossary_id=other.id,
            name="Foreign",
            definition="Unchanged",
            business_term_owner_id=world.actor.id,
        ),
        world.actor,
    )
    response = upload(
        world,
        build_workbook(world.glossary.id, [new_row(world, term_id=str(foreign.id))]),
    )
    assert response.json()["summary"]["invalid"] == 1
    assert "term_scope" in {i["code"] for i in response.json()["rows"][0]["issues"]}
    assert (
        commit(world, response).status_code == 409 and foreign.definition == "Unchanged"
    )


def test_remediation_revalidates_dependents_preserves_original_and_etags(
    world: CreationWorld,
):
    # Correcting one duplicate also clears the dependent error on the other row, while original Excel values stay unchanged.
    staged = upload(
        world, build_workbook(world.glossary.id, [new_row(world), new_row(world)])
    )
    body = staged.json()
    endpoint = f"{path(world)}/excel-imports/{body['id']}/rows/{body['rows'][1]['id']}"
    assert world.client.patch(endpoint, json={"name": "Distinct"}).status_code == 428
    assert (
        world.client.patch(
            endpoint,
            json={"term_id": 999},
            headers={"If-Match": staged.headers["ETag"]},
        ).status_code
        == 422
    )
    corrected = world.client.patch(
        endpoint,
        json={"name": "Distinct"},
        headers={"If-Match": staged.headers["ETag"]},
    )
    assert corrected.status_code == 200, corrected.text
    assert corrected.json()["summary"]["new"] == 2
    assert corrected.json()["rows"][1]["original"]["name"] == "New Concept"
    assert corrected.json()["rows"][1]["values"]["name"] == "Distinct"
    assert (
        world.client.patch(
            endpoint,
            json={"name": "Lost edit"},
            headers={"If-Match": staged.headers["ETag"]},
        ).status_code
        == 412
    )
    report = world.client.get(f"{path(world)}/excel-imports/{body['id']}/errors/excel")
    assert report.status_code == 200
    assert "Errors" in load_workbook(BytesIO(report.content)).sheetnames
    assert count_terms(world) == 0
    assert commit(world, corrected).json()["created"] == 2


def test_commit_revalidates_versions_and_blank_owner_preserves_assignment(
    world: CreationWorld,
):
    # A stale reviewed proposal cannot overwrite a change made after upload, even if owner metadata was omitted.
    term = create(world)
    staged = upload(
        world,
        modify(
            exported(world),
            lambda b: setattr(b["Business Terms"]["C2"], "value", "Workbook meaning"),
        ),
    )
    terms.save_working_revision(
        world.db,
        term.id,
        WorkingRevisionWrite(
            name=term.name, definition="Concurrent meaning", properties=[]
        ),
        world.actor,
        term.row_version,
    )
    result = commit(world, staged)
    assert (
        result.status_code == 409
        and result.json()["detail"]["summary"]["conflict"] == 1
    )
    assert term.definition == "Concurrent meaning"

    def edit(book):
        # An explicitly blank owner cell retains ownership during a subsequent valid edit.
        book["Business Terms"]["E2"] = None
        book["Business Terms"]["C2"] = "Fresh meaning"

    fresh = upload(world, modify(exported(world), edit))
    assert commit(world, fresh).status_code == 200
    assert (
        term.definition == "Fresh meaning"
        and term.business_term_owner_id == world.actor.id
    )


def test_published_to_draft_keeps_public_content_and_reader_export_hides_draft(
    world: CreationWorld,
):
    # Draft does not mean unpublish: the stable identity continues serving its previous reviewed public revision.
    term = create(world, status="published")
    published = term.published_revision_id

    def edit(book):
        # Save new working content under the existing revision lifecycle.
        book["Business Terms"]["C2"] = "Private working definition"
        book["Business Terms"]["D2"] = "draft"

    staged = upload(world, modify(exported(world), edit))
    assert commit(world, staged).status_code == 200
    assert term.status == "published" and term.published_revision_id == published
    assert (
        term.working_revision_id is not None and term.definition == "Original meaning"
    )
    assert (
        load_workbook(BytesIO(exported(world)))["Business Terms"]["C2"].value
        == "Private working definition"
    )
    world.actor.role = "guest"
    world.db.commit()
    assert (
        load_workbook(BytesIO(exported(world)))["Business Terms"]["C2"].value
        == "Original meaning"
    )
    assert upload(world, build_workbook(world.glossary.id, [])).status_code == 403


@pytest.mark.parametrize(
    "role,desired,valid",
    [
        ("steward", "draft", True),
        ("steward", "published", False),
        ("lead_data_steward", "published", True),
        ("data_domain_owner", "published", True),
    ],
)
def test_domain_authority_and_publication_are_shared_with_normal_services(
    world: CreationWorld, role, desired, valid
):
    # Ordinary domain authors create only for themselves; publication requires the existing governance authority.
    world.db.add(
        UserDomainResponsibility(
            user_id=world.actor.id,
            domain_id=world.glossary.domain_id,
            role=role,
            created_by_user_id=world.actor.id,
        )
    )
    world.actor.role = "guest"
    world.db.commit()
    staged = upload(
        world, build_workbook(world.glossary.id, [new_row(world, status=desired)])
    )
    assert staged.status_code == 201, staged.text
    assert (staged.json()["summary"]["new"] == 1) == valid
    assert commit(world, staged).status_code == (200 if valid else 409)


def test_session_uploader_expiry_and_payload_retention(world: CreationWorld):
    # Even another administrator cannot take over a person's temporary workbook; expired payloads are purged independently of terms.
    staged = upload(world, build_workbook(world.glossary.id, [new_row(world)]))
    identity = staged.json()["id"]
    other = User(
        username=f"reader-{world.name}",
        email="reader@example.test",
        password="unused",
        role="admin",
    )
    world.db.add(other)
    world.db.commit()
    app.dependency_overrides[get_current_user] = lambda: other
    assert (
        world.client.get(f"{path(world)}/excel-imports/{identity}").status_code == 404
    )
    app.dependency_overrides[get_current_user] = lambda: world.actor
    row = world.db.get(ExcelImport, identity)
    assert row is not None
    row.expires_at = service.now() - timedelta(seconds=1)
    world.db.commit()
    assert (
        world.client.get(f"{path(world)}/excel-imports/{identity}").status_code == 410
    )
    assert repository.purge(world.db, service.now()) == 1
    world.db.commit()
    assert (
        world.db.scalar(
            select(func.count())
            .select_from(ExcelImportRow)
            .where(ExcelImportRow.import_id == identity)
        )
        == 0
    )
    assert count_terms(world) == 0


def test_second_operation_failure_rolls_back_first_and_allows_safe_retry(
    world: CreationWorld,
):
    # Nested term services must not commit a successful first row before a later row fails.
    staged = upload(
        world,
        build_workbook(
            world.glossary.id,
            [new_row(world, name="First"), new_row(world, name="Second")],
        ),
    )
    real = terms.create_term
    calls = []

    def fail_second(*args, **kwargs):
        # A realistic service failure follows an already-flushed first term and its immutable revision.
        calls.append(1)
        if len(calls) == 2:
            raise HTTPException(409, "Injected publication race")
        return real(*args, **kwargs)

    from fastapi import HTTPException

    with patch.object(terms, "create_term", side_effect=fail_second):
        assert commit(world, staged).status_code == 409
    assert count_terms(world) == 0
    assert commit(world, staged).json()["created"] == 2


def test_pending_relationships_and_archival_are_never_silently_published(
    world: CreationWorld,
):
    # The workbook cannot review relationship changes, so pending proposals remain intact and block Excel publication.
    term = create(world)
    other = create(world, name="Related")
    kind = RelationshipType(
        glossary_id=world.glossary.id,
        key="excel_relation",
        label="Related",
        created_by_id=world.actor.id,
        updated_by_id=world.actor.id,
    )
    world.db.add(kind)
    world.db.flush()
    link = BusinessTermRelationship(
        subject_term_id=term.id,
        object_term_id=other.id,
        relationship_type_id=kind.id,
        owning_glossary_id=world.glossary.id,
        created_by_id=world.actor.id,
        updated_by_id=world.actor.id,
        state="draft",
    )
    world.db.add(link)
    world.db.commit()
    staged = upload(
        world,
        modify(
            exported(world),
            lambda b: setattr(b["Business Terms"]["D2"], "value", "published"),
        ),
    )
    assert "pending_relationships" in {
        i["code"] for i in staged.json()["rows"][0]["issues"]
    }
    assert commit(world, staged).status_code == 409 and link.state == "draft"
    terms.set_archived(world.db, term.id, True, world.actor, term.row_version)
    unchanged = upload(world, exported(world))
    assert unchanged.json()["summary"]["unchanged"] == 2
    changed = upload(
        world,
        modify(
            exported(world),
            lambda b: setattr(
                b["Business Terms"]["C2"], "value", "Attempt archived edit"
            ),
        ),
    )
    assert changed.json()["summary"]["invalid"] == 1


def test_export_query_count_does_not_grow_per_term_and_openapi_matches_contract(
    world: CreationWorld,
):
    # Revisions, properties and owner metadata load in batches rather than one query per exported term.
    create(world)
    statements = []

    def track(*args):
        # Measure only the export path, excluding normal fixture creation writes.
        statements.append(1)

    event.listen(world.db.bind, "before_cursor_execute", track)
    try:
        exported(world)
        single = len(statements)
        event.remove(world.db.bind, "before_cursor_execute", track)
        for index in range(8):
            create(world, name=f"Additional {index}")
        statements.clear()
        event.listen(world.db.bind, "before_cursor_execute", track)
        book = load_workbook(BytesIO(exported(world)))
        assert book["Business Terms"].max_row == 10
        assert len(statements) <= single + 2
    finally:
        event.remove(world.db.bind, "before_cursor_execute", track)
    schema = world.client.get("/openapi.json").json()
    assert (
        "/glossaries/{glossary_id}/excel-imports/{import_id}/commit" in schema["paths"]
    )


def test_existing_update_rolls_back_when_a_later_create_fails(world: CreationWorld):
    # The new non-committing revision service must not leak an earlier content edit from a failed bulk transaction.
    term = create(world)
    version = term.row_version

    def edit(book):
        # An existing update precedes a new term in the same reviewed workbook.
        sheet = book["Business Terms"]
        sheet["C2"] = "Should roll back"
        sheet.append([new_row(world).get(key) for key in COLUMNS])

    staged = upload(world, modify(exported(world), edit))
    from fastapi import HTTPException

    with patch.object(
        terms, "create_term", side_effect=HTTPException(409, "Injected later conflict")
    ):
        assert commit(world, staged).status_code == 409
    world.db.refresh(term)
    assert term.definition == "Original meaning" and term.row_version == version
    assert count_terms(world) == 1
    result = commit(world, staged)
    assert (
        result.status_code == 200
        and result.json()["updated"] == 1
        and result.json()["created"] == 1
    )
    receipt_id = int(result.json()["audit_reference"].split(":")[1])
    receipt = world.db.get(AuditRecord, receipt_id)
    assert receipt is not None and receipt.object_type == "glossary_excel_import_commit"
    assert receipt.object_id == staged.json()["id"]
    # The import is a structured business event on its Glossary and is readable via the API.
    assert receipt.operation == "import" and receipt.schema_version == 2
    assert receipt.event_category == "business" and receipt.source == "import"
    assert (receipt.subject_type, receipt.subject_id) == (
        "glossary",
        str(world.glossary.id),
    )
    entry = list_audit_records(world.db, world.actor, operation="import").items[0]
    assert entry.object_id == staged.json()["id"] and entry.operation == "import"


def test_owner_email_identity_drift_and_permission_revocation_are_rechecked(
    world: CreationWorld,
):
    # Emails are mutable account metadata; a reviewed email must not silently retarget a different person at commit.
    original_owner = User(
        username=f"old-{world.name}", password="unused", email="selected@example.test"
    )
    replacement = User(
        username=f"replacement-{world.name}",
        password="unused",
        email="other@example.test",
    )
    world.db.add_all([original_owner, replacement])
    world.db.commit()
    staged = upload(
        world,
        build_workbook(
            world.glossary.id, [new_row(world, owner_email=original_owner.email)]
        ),
    )
    original_owner.email = "moved@example.test"
    replacement.email = "selected@example.test"
    world.db.commit()
    result = commit(world, staged)
    assert (
        result.status_code == 409
        and result.json()["detail"]["summary"]["conflict"] == 1
    )
    assert count_terms(world) == 0
    fresh = upload(world, build_workbook(world.glossary.id, [new_row(world)]))
    world.actor.role = "guest"
    world.db.commit()
    assert commit(world, fresh).status_code == 403
    assert count_terms(world) == 0


def test_non_admin_reassignment_and_private_scope_are_not_import_shortcuts(
    world: CreationWorld,
):
    # Domain responsibility permits editing content, while owner changes retain their separate administrator rule.
    create(world)
    other = User(
        username=f"other-{world.name}",
        email="new-owner@example.test",
        password="unused",
    )
    world.db.add(other)
    world.db.add(
        UserDomainResponsibility(
            user_id=world.actor.id,
            domain_id=world.glossary.domain_id,
            role="steward",
            created_by_user_id=world.actor.id,
        )
    )
    world.actor.role = "guest"
    world.db.commit()
    staged = upload(
        world,
        modify(
            exported(world),
            lambda b: setattr(b["Business Terms"]["E2"], "value", other.email),
        ),
    )
    assert staged.json()["summary"]["invalid"] == 1
    assert commit(world, staged).status_code == 409
    world.glossary.status = "private"
    world.db.commit()
    app.dependency_overrides[get_current_user] = lambda: other
    assert world.client.get(f"{path(world)}/export/excel").status_code == 404
    assert upload(world, build_workbook(world.glossary.id, [])).status_code == 404


def test_multipart_limits_and_protected_original_values(
    world: CreationWorld, monkeypatch
):
    # Raw bodies are bounded before multipart spooling, and remediation cannot rewrite the uploaded evidence.
    monkeypatch.setenv("GLOSSARY_EXCEL_MAX_UPLOAD_BYTES", "1024")
    oversized = world.client.post(
        f"{path(world)}/excel-imports",
        content=b"a" * 70000,
        headers={"Content-Type": "multipart/form-data; boundary=test"},
    )
    assert oversized.status_code == 413
    monkeypatch.delenv("GLOSSARY_EXCEL_MAX_UPLOAD_BYTES")
    staged = upload(world, build_workbook(world.glossary.id, [new_row(world)]))
    row = world.db.get(ExcelImportRow, staged.json()["rows"][0]["id"])
    assert row is not None
    with pytest.raises(ValueError, match="immutable"):
        with world.db.begin_nested():
            row.original = {"name": "Rewrite the original"}
            world.db.flush()
    assert row.original["name"] == "New Concept"
    endpoint = f"{path(world)}/excel-imports/{staged.json()['id']}/rows/{row.id}"
    # PostgreSQL cannot retain NUL in JSON evidence; reject it without changing staged rows.
    original_values = dict(row.values)
    for rejected_values in (
        {"definition": "illegal\u0000text"},
        {"properties": [{"name": "illegal\u0000name", "value": "value"}]},
        {"properties": [{"name": "name", "value": "illegal\u0000value"}]},
    ):
        rejected = world.client.patch(
            endpoint,
            json=rejected_values,
            headers={"If-Match": staged.headers["ETag"]},
        )
        assert rejected.status_code == 422
        assert "null characters" in rejected.text
        world.db.refresh(row)
        assert row.values == original_values
        assert row.original["name"] == "New Concept"
    # Other unsupported controls remain reviewable as invalid staged values.
    invalid = world.client.patch(
        endpoint,
        json={"definition": "illegal\u0001text"},
        headers={"If-Match": staged.headers["ETag"]},
    )
    assert invalid.status_code == 200 and invalid.json()["summary"]["invalid"] == 1
    assert "unsupported_text" in {
        i["code"] for i in invalid.json()["rows"][0]["issues"]
    }


def test_revision_ownership_dependencies_and_paging_stay_stable(world: CreationWorld):
    # Tags and CDEs stay attached to stable term IDs when bulk content edits create new immutable revisions.
    from app.critical_data_elements.model import CriticalDataElement
    from app.tags.models import Tag, TagAssignment

    term = create(world)
    tag = Tag(name=f"tag-{world.name}", slug=f"tag-{world.name}")
    world.db.add(tag)
    world.db.flush()
    designation = CriticalDataElement(
        business_term_id=term.id,
        data_domain_id=world.glossary.domain_id,
        criticality="HIGH",
        justification="Keep this existing designation",
        status="PROPOSED",
        created_by=world.actor.id,
    )
    link = TagAssignment(tag_id=tag.id, entity_type="business_term", entity_id=term.id)
    world.db.add_all([designation, link])
    world.db.commit()
    staged = upload(
        world,
        modify(
            exported(world),
            lambda b: setattr(b["Business Terms"]["C2"], "value", "Revised meaning"),
        ),
    )
    assert commit(world, staged).status_code == 200
    assert designation.business_term_id == term.id and link.entity_id == term.id
    response = world.client.get(
        f"{path(world)}/excel-imports/{staged.json()['id']}?offset=1&limit=1"
    )
    assert response.status_code == 200 and response.json()["rows"] == []
    assert response.json()["summary"]["total"] == 1
    assert response.json()["uploaded_at"].endswith("Z")


def test_large_preview_batches_rows_without_creating_terms(world: CreationWorld):
    # A sizeable workbook should stage in bounded batches rather than issuing one INSERT per Excel row.
    statements = []

    def capture(connection, cursor, statement, parameters, context, executemany):
        # Observe the complete request, including normal session/audit overhead.
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", capture)
    try:
        staged = upload(
            world,
            build_workbook(
                world.glossary.id,
                [new_row(world, name=f"Operational concept {i}") for i in range(200)],
            ),
        )
    finally:
        event.remove(engine, "before_cursor_execute", capture)
    assert staged.status_code == 201, staged.text
    assert staged.json()["summary"]["new"] == 200
    assert len(staged.json()["rows"]) == 100
    assert count_terms(world) == 0
    assert len(statements) < 40


def test_storage_limits_and_long_identity_are_row_errors(world: CreationWorld):
    # Excel's character limit does not guarantee that multibyte definitions fit MySQL TEXT.
    staged = upload(
        world,
        build_workbook(
            world.glossary.id,
            [
                new_row(world, name="Long definition", definition="€" * 24000),
                new_row(world, name="Malformed identity", term_id="9" * 10000),
            ],
        ),
    )
    assert staged.status_code == 201, staged.text
    assert staged.json()["summary"]["invalid"] == 2
    assert commit(world, staged).status_code == 409
    assert count_terms(world) == 0


def test_committed_session_returns_durable_receipt(world: CreationWorld):
    # Reviewers can recover the original result after a lost commit response without creating another term.
    staged = upload(world, build_workbook(world.glossary.id, [new_row(world)]))
    result = commit(world, staged)
    assert result.status_code == 200
    reviewed = world.client.get(f"{path(world)}/excel-imports/{staged.json()['id']}")
    assert reviewed.json()["commit_result"] == result.json()
    assert count_terms(world) == 1


def test_staging_sessions_share_a_per_user_capacity(world: CreationWorld, monkeypatch):
    # A second otherwise valid upload cannot allocate more temporary storage after the user's quota is full.
    monkeypatch.setenv("GLOSSARY_EXCEL_MAX_SESSIONS_PER_USER", "1")
    content = build_workbook(world.glossary.id, [new_row(world, name="First")])
    endpoint = f"{path(world)}/excel-imports"
    first = world.client.post(endpoint, files={"file": ("terms.xlsx", content, MIME)})
    assert first.status_code == 201, first.text
    second = world.client.post(endpoint, files={"file": ("terms.xlsx", content, MIME)})
    assert second.status_code == 429
    assert world.db.scalar(select(func.count()).select_from(ExcelImport)) == 1
