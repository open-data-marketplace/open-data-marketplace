"""Application APIs use numeric paths, server-managed family identity and scoped catalog projections."""

import hashlib
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import UUID

import pytest
import yaml
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import JsonValue, ValidationError
from sqlalchemy import ForeignKeyConstraint, UniqueConstraint
from sqlalchemy.dialects import postgresql

from app.authorization.principal import AgentPrincipal, ApplicationPrincipal
from app.core.database.session import get_db
from app.data_products import application_service as service
from app.data_products import service as product_service
from app.data_products.application_schemas import (
    ApplicationCreateRequest,
    ApplicationProductDetail,
    ApplicationProductPage,
    ApplicationProductResult,
    ApplicationProductSummary,
    ApplicationUpdateRequest,
    ApplicationValidationRequest,
)
from app.data_products.model import (
    ApplicationProductCreation,
    DataProduct,
    DataProductOwnershipTask,
)
from app.data_products.odps_validation import parse_declaration
from app.data_products.publication_router import router
from app.data_products.publication_schemas import PublicationRequest
from app.data_products.schemas import DataProductOwnershipAcknowledgement
from app.external_agents.model import ExternalAgentToken, ExternalApplication
from app.external_applications.authentication import get_publication_principal
from app.external_applications.service import PUBLICATION_PERMISSIONS
from app.users.model import User
from tests.data_products.test_programmatic_publication_rules import error_detail


@pytest.fixture(autouse=True)
def enabled_product_contributions(monkeypatch):
    # These unit tests use fake sessions to isolate existing Product rules; PostgreSQL contribution tests cover the new guard.
    monkeypatch.setattr(
        "app.data_products.contributions.require_contribution",
        lambda *args, **kwargs: None,
    )


FAMILY = "20000000-0000-4000-8000-000000000001"


def principal(application_id: int = 1, domain_id: int = 10) -> ApplicationPrincipal:
    # Application and Data Domain identities come only from the authenticated credential.
    return ApplicationPrincipal(
        application_id, 2, "Pipeline", domain_id, PUBLICATION_PERMISSIONS
    )


def declaration() -> dict[str, JsonValue]:
    # The application adapter accepts the same declaration metadata without a caller-controlled family UUID.
    document = parse_declaration(
        (
            Path(__file__).resolve().parents[3]
            / "docs/design/publishing-examples-odcs/publish-my-first-data-product.yaml"
        ).read_text()
    )
    document.pop("id")
    return document


def summary_values(product_id: int = 21) -> dict[str, object]:
    # Duplicate Product labels are intentional; numeric IDs and family identities distinguish catalog entries.
    return {
        "id": product_id,
        "family_id": 7,
        "family_public_id": FAMILY,
        "environment": "catalog",
        "major_version": 1,
        "predecessor_id": None,
        "name": "Shared display label",
        "description": "Governed application records",
        "type": "subject-oriented",
        "update_frequency": "daily",
        "status": "published",
        "current_published_version": "1.0.0",
        "compatibility_status": "not_assessed",
        "compatibility_checked_at": None,
        "domain_id": 10,
        "domain_name": "Technology",
        "ownership_acknowledged": True,
        "certification_status": False,
        "last_updated": datetime(2026, 11, 10),
        "owner_id": 9,
        "owner_username": "john.doe",
        "owner_email": "john.doe@example.test",
        "owner_firstname": "John",
        "owner_lastname": "Doe",
        "owner_display_name": "John Doe",
        "owner_is_disabled": False,
    }


def detail(product_id: int = 21, *, pending: bool = False) -> ApplicationProductDetail:
    # Draft and published responses share metadata while keeping lifecycle and acknowledgement explicit.
    values = summary_values(product_id)
    owner = {
        key.removeprefix("owner_"): value
        for key, value in values.items()
        if key.startswith("owner_")
    }
    return ApplicationProductDetail.model_validate(
        {
            **values,
            "owner": owner,
            "assets": [],
            "review_score": None,
            "status": "build" if pending else "published",
            "current_published_version": None if pending else "1.0.0",
            "ownership_acknowledged": not pending,
            "compatibility": {
                "data_product_id": product_id,
                "version": None if pending else "1.0.0",
                "status": "not_assessed",
                "checked_at": None,
                "sources": [],
            },
        }
    )


def product() -> DataProduct:
    # A path identifies one major entry, not its name or a release row.
    return DataProduct(
        id=21,
        domain_id=10,
        family_id=7,
        family_public_id=FAMILY,
        environment="catalog",
        major_version=1,
        current_published_version="1.0.0",
    )


def database() -> MagicMock:
    # Unit collaborators never connect to or reset a developer's database.
    db = MagicMock()
    db.info = {}
    db.scalar.return_value = None
    db.get.return_value = ExternalApplication(
        id=1,
        name="Pipeline",
        domain_id=10,
        enabled=True,
        deleted_at=None,
        permissions=sorted(PUBLICATION_PERMISSIONS),
    )
    return db


@pytest.mark.parametrize("as_yaml", [False, True])
def test_missing_family_id_is_injected_before_official_validation(as_yaml):
    # Client identity is absent; the stored normalized declaration still satisfies the official ODPS requirement.
    document = declaration()
    before = deepcopy(document)
    result = parse_declaration(
        yaml.safe_dump(document) if as_yaml else document, family_public_id=FAMILY
    )
    assert result["id"] == FAMILY
    assert document == before and "id" not in document
    assert parse_declaration(result) == result
    with pytest.raises(HTTPException) as error:
        parse_declaration(document)
    assert error_detail(error.value)["code"] == "ODPS_SCHEMA"


@pytest.mark.parametrize("supplied", [FAMILY, "another-family", None])
def test_application_declaration_cannot_supply_or_override_family_id(supplied):
    # Even a matching explicit ID is rejected so the new API has one unambiguous identity source.
    document = declaration()
    document["id"] = supplied
    with pytest.raises(HTTPException) as error:
        parse_declaration(document, family_public_id=FAMILY)
    assert error_detail(error.value)["code"] == "SERVER_MANAGED_ID"


@pytest.mark.parametrize(
    "raw",
    [
        "apiVersion: v1.1.0\nname: a\nname: b",
        "apiVersion: v1.1.0\nname: &label a",
        "apiVersion: v1.1.0\nname: !!python/object:thing {}",
    ],
)
def test_identity_injection_does_not_weaken_safe_yaml(raw):
    # Normalization happens after the same bounded safe parser used by the existing publication API.
    with pytest.raises(HTTPException) as error:
        parse_declaration(raw, family_public_id=FAMILY)
    assert error_detail(error.value)["code"] == "DECLARATION_PARSE"


def test_discovery_is_domain_scoped_paginated_and_has_no_asset_payloads():
    # Equal labels survive independently; discovery never joins Assets or fetches declarations.
    db = database()
    db.scalar.return_value = 2
    db.execute.return_value.mappings.return_value = [
        summary_values(),
        summary_values(22),
    ]
    result = service.list_products(db, principal(), offset=0, limit=2)
    assert result.total == 2 and result.domain_id == 10
    assert [item.id for item in result.items] == [21, 22]
    assert result.items[0].name == result.items[1].name
    serialized = result.model_dump_json()
    assert (
        "assets" not in serialized
        and "password" not in serialized
        and "declaration" not in serialized
    )
    statement = db.execute.call_args.args[0]
    compiled = statement.compile(dialect=postgresql.dialect())
    sql = str(compiled)
    assert "JOIN asset" not in sql and "schema_snapshot" not in sql
    assert "publication_proposal" not in sql and "users.password" not in sql
    assert 10 in compiled.params.values() and "published" in compiled.params.values()
    assert "ORDER BY data_product.id" in sql and "LIMIT" in sql
    db.commit.assert_not_called()


@pytest.mark.parametrize("offset,limit", [(-1, 50), (0, 0), (0, 101)])
def test_service_pagination_rejects_invalid_bounds(offset, limit):
    # Direct service callers cannot bypass the route's bounded catalog contract.
    db = database()
    with pytest.raises(HTTPException) as error:
        service.list_products(db, principal(), offset=offset, limit=limit)
    assert error_detail(error.value)["code"] == "PRODUCT_PAGINATION"
    db.execute.assert_not_called()


@pytest.mark.parametrize(
    "compatibility_status", ["broken", "compatible", "unknown", "not_assessed"]
)
def test_detail_returns_only_explicit_same_domain_assets(compatibility_status):
    # Asset details contain governed catalog metadata, not connector configuration or inferred descendants.
    db = database()
    release = MagicMock()
    release.mappings.return_value.one_or_none.return_value = {
        "id": 101,
        "version": "1.0.0",
        "declaration_yaml": "stored YAML\n",
        "created_at": datetime(2026, 11, 10),
    }
    db.execute.side_effect = [
        MagicMock(
            mappings=MagicMock(
                return_value=MagicMock(
                    one_or_none=MagicMock(
                        return_value={
                            **summary_values(),
                            "compatibility_status": compatibility_status,
                            "compatibility_checked_at": datetime(2026, 11, 11),
                        }
                    )
                )
            )
        ),
        release,
        MagicMock(
            mappings=MagicMock(
                return_value=[
                    {
                        "id": 41,
                        "name": "application_register",
                        "description": "Application records",
                        "qualified_name": "dap_catalog://dap_it/applications",
                        "kind": "table",
                        "status": "active",
                        "scan_eligible": True,
                        "domain_id": 10,
                    }
                ]
            )
        ),
    ]
    # The newest scan can break or recover a published contract without changing its release.
    findings = (
        [
            {
                "code": "PHYSICAL_MAPPING_CHANGED",
                "path": "/elements/table/qualified_name",
                "category": "breaking",
                "scope": "product_interface",
                "before": "dap_catalog://dap_it/applications",
                "after": "dap_catalog://dap_it/applications_renamed",
            }
        ]
        if compatibility_status == "broken"
        else []
    )
    db.scalars.return_value = (
        []
        if compatibility_status == "not_assessed"
        else [
            SimpleNamespace(
                id=8,
                release_id=101,
                source_system_id=3,
                scan_run_id=12,
                status=compatibility_status,
                findings=findings,
                warnings=[],
                created_at=datetime(2026, 11, 11),
            ),
        ]
    )
    result = service.read_product(21, db, principal())
    assert result.id == 21 and [asset.id for asset in result.assets] == [41]
    assert result.owner.email == "john.doe@example.test"
    assert result.current_release is not None
    assert (
        result.current_release.id == 101
        and result.current_release.declaration_yaml == "stored YAML\n"
    )
    statement = db.execute.call_args_list[2].args[0]
    assert "data_product_asset" in str(statement) and "contains" not in str(statement)
    assert "metadata_json" not in str(statement)
    assert result.compatibility_status == compatibility_status
    assert result.compatibility.version == "1.0.0"
    assert result.compatibility.checked_at == datetime(2026, 11, 11)
    if compatibility_status == "not_assessed":
        assert result.compatibility.sources == []
    else:
        evidence = result.compatibility.sources[0]
        assert evidence.source_system_id == 3 and evidence.scan_run_id == 12
        assert [
            change.model_dump(mode="json") for change in evidence.findings
        ] == findings
    assessment_query = db.scalars.call_args.args[0].compile(
        dialect=postgresql.dialect()
    )
    assert 101 in assessment_query.params.values()
    db.commit.assert_not_called()
    db.add.assert_not_called()
    db.flush.assert_not_called()


@pytest.mark.parametrize("foreign_assets", [False, True])
def test_foreign_products_and_foreign_memberships_are_not_disclosed(foreign_assets):
    # Catalog drift cannot turn an allowed Product into an Asset-metadata bridge into another Data Domain.
    db = database()
    rows = MagicMock()
    pending = {**summary_values(), "current_published_version": None}
    rows.mappings.return_value.one_or_none.return_value = (
        pending if foreign_assets else None
    )
    db.execute.side_effect = [
        rows,
        MagicMock(mappings=MagicMock(return_value=[{"domain_id": 20}])),
    ]
    with pytest.raises(HTTPException) as error:
        service.read_product(21, db, principal())
    assert error.value.status_code == (403 if foreign_assets else 404)
    if foreign_assets:
        assert error_detail(error.value)["code"] == "ASSET_DOMAIN"
    compiled = (
        db.execute.call_args_list[0].args[0].compile(dialect=postgresql.dialect())
    )
    assert 10 in compiled.params.values() and 21 in compiled.params.values()
    db.scalars.assert_not_called()


def test_unpublished_detail_has_no_historical_compatibility_evidence():
    # A pending major has no baseline and must not inherit the predecessor's broken findings.
    db = database()
    values = {**summary_values(), "status": "build", "current_published_version": None}
    db.execute.side_effect = [
        MagicMock(
            mappings=MagicMock(
                return_value=MagicMock(one_or_none=MagicMock(return_value=values))
            )
        ),
        MagicMock(mappings=MagicMock(return_value=[])),
    ]
    result = service.read_product(21, db, principal())
    assert result.current_release is None
    assert result.compatibility_status == "not_assessed"
    assert result.compatibility.version is None
    assert result.compatibility.sources == []
    db.scalars.assert_not_called()
    db.commit.assert_not_called()


def test_creation_persists_receipt_and_unpublished_ownership_draft_atomically(
    monkeypatch,
):
    # First creation returns a server-assigned UUID and numeric ID without acknowledging the owner.
    db = database()
    db.scalar.return_value = None
    draft = MagicMock(return_value=SimpleNamespace(id=21))
    monkeypatch.setattr(service.publication, "create_draft", draft)
    monkeypatch.setattr(
        service, "read_product", MagicMock(return_value=detail(pending=True))
    )
    document = declaration()
    result = service.create_product(
        ApplicationCreateRequest(declaration=document, confirmed=True),
        "request-1",
        db,
        principal(),
    )
    assert result.outcome == "ownership_pending" and result.data_product.id == 21
    assert result.data_product.status == "build" and result.published_version is None
    normalized = draft.call_args.args[0].declaration
    assert isinstance(normalized, dict) and UUID(str(normalized["id"])).version == 4
    assert "id" not in document
    assert draft.call_args.kwargs == {
        "publish_on_acknowledgement": True,
        "commit": False,
    }
    receipt = db.add.call_args.args[0]
    assert isinstance(receipt, ApplicationProductCreation)
    assert receipt.data_product_id == 21 and receipt.application_id == 1
    assert receipt.key_sha256 == hashlib.sha256(b"request-1").hexdigest()
    assert receipt.declaration_sha256 == service.publication.content_hash(document)
    db.commit.assert_called_once()


@pytest.mark.parametrize("pending", [False, True])
def test_creation_retry_reuses_numeric_id_without_revalidating_or_recreating_draft(
    monkeypatch, pending
):
    # The durable receipt still identifies the original Product after publication changes its version or metadata.
    db = database()
    db.scalar.return_value = ApplicationProductCreation(
        application_id=1,
        data_product_id=21,
        declaration_sha256=service.publication.content_hash(declaration()),
    )
    draft = MagicMock()
    monkeypatch.setattr(service.publication, "create_draft", draft)
    monkeypatch.setattr(
        service, "read_product", MagicMock(return_value=detail(pending=pending))
    )
    result = service.create_product(
        ApplicationCreateRequest(declaration=declaration(), confirmed=True),
        "request-1",
        db,
        principal(),
    )
    assert result.data_product.id == 21
    assert result.outcome == ("ownership_pending" if pending else "existing")
    draft.assert_not_called()
    db.add.assert_not_called()
    db.commit.assert_called_once()


@pytest.mark.parametrize(
    "failure,code,status",
    [
        ("changed", "IDEMPOTENCY_CONFLICT", 409),
        ("deleted", "CREATED_PRODUCT_DELETED", 410),
    ],
)
def test_creation_key_conflicts_and_deleted_receipts_do_not_create_products(
    monkeypatch, failure, code, status
):
    # Keys cannot silently change meaning or resurrect deliberately deleted drafts.
    db = database()
    db.scalar.return_value = ApplicationProductCreation(
        application_id=1,
        data_product_id=None if failure == "deleted" else 21,
        declaration_sha256="changed"
        if failure == "changed"
        else service.publication.content_hash(declaration()),
    )
    draft = MagicMock()
    monkeypatch.setattr(service.publication, "create_draft", draft)
    with pytest.raises(HTTPException) as error:
        service.create_product(
            ApplicationCreateRequest(declaration=declaration(), confirmed=True),
            "request-1",
            db,
            principal(),
        )
    assert (
        error.value.status_code == status and error_detail(error.value)["code"] == code
    )
    db.commit.assert_not_called()
    db.rollback.assert_called_once()
    draft.assert_not_called()


def test_creation_response_failure_rolls_back_draft_and_receipt(monkeypatch):
    # A successful-shaped response is never returned if the draft's scoped detail cannot be assembled.
    db = database()
    db.scalar.return_value = None
    monkeypatch.setattr(
        service.publication,
        "create_draft",
        MagicMock(return_value=SimpleNamespace(id=21)),
    )
    monkeypatch.setattr(
        service, "read_product", MagicMock(side_effect=RuntimeError("response failure"))
    )
    with pytest.raises(RuntimeError, match="response failure"):
        service.create_product(
            ApplicationCreateRequest(declaration=declaration(), confirmed=True),
            "request-1",
            db,
            principal(),
        )
    db.commit.assert_not_called()
    db.rollback.assert_called_once()


@pytest.mark.parametrize("active", ["missing", "disabled", "foreign", "deleted"])
def test_creation_rechecks_application_registration_under_lock(active):
    # Credential resolution cannot turn an inactive or reassigned registration into a new domain claim.
    db = database()
    registration = db.get.return_value
    if active == "missing":
        db.get.return_value = None
    elif active == "disabled":
        registration.enabled = False
    elif active == "foreign":
        registration.domain_id = 20
    else:
        registration.deleted_at = datetime(2026, 11, 10)
    with pytest.raises(HTTPException) as error:
        service.create_product(
            ApplicationCreateRequest(declaration=declaration(), confirmed=True),
            "request-1",
            db,
            principal(),
        )
    assert error.value.status_code == 401
    assert db.get.call_args.kwargs["with_for_update"]
    db.add.assert_not_called()
    db.commit.assert_not_called()


@pytest.mark.parametrize(
    "version,major", [("1.0.1", False), ("1.1.0", False), ("2.0.0", True)]
)
def test_numeric_update_paths_resolve_family_and_next_major(
    monkeypatch, version, major
):
    # Callers never repeat Product/family/predecessor IDs in the request body or YAML.
    monkeypatch.setattr(
        service.publication, "readable_product", MagicMock(return_value=product())
    )
    monkeypatch.setattr(
        service.publication, "lock_product", MagicMock(return_value=product())
    )
    document = declaration()
    document["version"] = version
    result = service.publication_request(
        21,
        ApplicationValidationRequest(
            declaration=document, expected_current_version="1.0.0"
        ),
        database(),
        principal(),
    )
    assert isinstance(result.declaration, dict) and result.declaration["id"] == FAMILY
    assert result.data_product_id == (None if major else 21)
    assert result.family_id == (7 if major else None)
    assert result.predecessor_id == (21 if major else None)
    assert "id" not in document


@pytest.mark.parametrize(
    "version,expected", [("3.0.0", "1.0.0"), ("2.0.0", "1.0.1"), ("2.0.0", None)]
)
def test_update_rejects_skipped_majors_and_stale_predecessors(
    monkeypatch, version, expected
):
    # Version routing does not guess another family or accept a stale predecessor decision.
    monkeypatch.setattr(
        service.publication, "readable_product", MagicMock(return_value=product())
    )
    monkeypatch.setattr(
        service.publication, "lock_product", MagicMock(return_value=product())
    )
    document = declaration()
    document["version"] = version
    request = ApplicationValidationRequest(
        declaration=document, expected_current_version=expected
    )
    with pytest.raises(HTTPException) as error:
        service.publication_request(21, request, database(), principal())
    assert error.value.status_code == 409


def test_update_receipt_returns_new_major_id_and_preserves_atomic_publication(
    monkeypatch,
):
    # An already published major is retried through the core immutable receipt, not another ownership task.
    db = database()
    request = PublicationRequest(
        declaration=parse_declaration(declaration(), family_public_id=FAMILY),
        family_id=7,
        predecessor_id=21,
    )
    monkeypatch.setattr(service, "publication_request", MagicMock(return_value=request))
    monkeypatch.setattr(
        service.publication,
        "plan_publication",
        MagicMock(return_value=SimpleNamespace(existing_release=object())),
    )
    publish = MagicMock(
        return_value=SimpleNamespace(id=101, data_product_id=22, version="2.0.0")
    )
    monkeypatch.setattr(service.publication, "publish", publish)
    monkeypatch.setattr(service, "read_product", MagicMock(return_value=detail(22)))
    result = service.update_product(
        21,
        ApplicationUpdateRequest(declaration=declaration(), confirmed=True),
        db,
        principal(),
    )
    assert result.data_product.id == 22 and result.created_new_major
    assert result.release_id == 101 and result.published_version == "2.0.0"
    assert publish.call_args.kwargs == {"channel": "api", "commit": False}
    db.commit.assert_called_once()


def test_validation_reuses_publication_rules_without_committing(monkeypatch):
    # Path-based previews expose the core approval and compatibility result rather than creating receipts.
    db = database()
    request = PublicationRequest(declaration={})
    preview = MagicMock()
    monkeypatch.setattr(service, "publication_request", MagicMock(return_value=request))
    validate = MagicMock(return_value=preview)
    monkeypatch.setattr(service.publication, "validate_publication", validate)
    assert (
        service.validate_update(
            21, ApplicationValidationRequest(declaration={}), db, principal()
        )
        is preview
    )
    validate.assert_called_once_with(request, db, principal())
    db.commit.assert_not_called()
    db.add.assert_not_called()


def test_next_major_stages_fresh_acknowledgement_without_publishing(monkeypatch):
    # Even an acknowledged predecessor and unchanged owner cannot publish a new major before its own UI acceptance.
    db = database()
    request = PublicationRequest(
        declaration=parse_declaration(declaration(), family_public_id=FAMILY),
        family_id=7,
        predecessor_id=21,
    )
    monkeypatch.setattr(service, "publication_request", MagicMock(return_value=request))
    plan = SimpleNamespace(existing_release=None, document=request.declaration)
    monkeypatch.setattr(
        service.publication, "plan_publication", MagicMock(return_value=plan)
    )
    monkeypatch.setattr(service.publication, "publication_validation", MagicMock())
    monkeypatch.setattr(service.publication, "verify_revision", MagicMock())
    stage = MagicMock(return_value=DataProduct(id=22, ownership_acknowledged=False))
    monkeypatch.setattr(service.publication, "stage_major_proposal", stage)
    publish = MagicMock()
    monkeypatch.setattr(service.publication, "publish", publish)
    monkeypatch.setattr(
        service, "read_product", MagicMock(return_value=detail(22, pending=True))
    )
    result = service.update_product(
        21,
        ApplicationUpdateRequest(declaration=declaration(), confirmed=True),
        db,
        principal(),
    )
    assert result.outcome == "ownership_pending" and result.created_new_major
    assert (
        result.data_product.id == 22 and not result.data_product.ownership_acknowledged
    )
    assert (
        stage.call_args.kwargs["proposal"]["application_publication"]["application_id"]
        == 1
    )
    publish.assert_not_called()
    db.commit.assert_called_once()


@pytest.mark.parametrize("changed", [False, True])
def test_pending_major_retries_cannot_change_the_reviewed_declaration(changed):
    # A pending approval identifies exactly one staged declaration, not a mutable publish-on-acceptance slot.
    db = database()
    document = parse_declaration(declaration(), family_public_id=FAMILY)
    staged = product()
    staged.current_published_version = None
    staged.publication_proposal = service.publication.application_ownership_proposal(
        document, principal()
    )
    db.get.return_value = staged
    retry = deepcopy(document)
    if changed:
        retry["name"] = "Changed while awaiting approval"
    request = PublicationRequest(declaration=retry, data_product_id=21)
    if changed:
        with pytest.raises(HTTPException) as error:
            service.pending_major(request, db, principal())
        assert error_detail(error.value)["code"] == "OWNERSHIP_PROPOSAL_CONFLICT"
    else:
        assert service.pending_major(request, db, principal()) is staged
    db.add.assert_not_called()


@pytest.mark.parametrize("environment", [{"invalid": "catalog"}, ["catalog"]])
def test_next_major_lookup_validates_profile_before_using_query_values(environment):
    # Malformed vendor metadata must produce a friendly profile error rather than reach the database driver.
    db = database()
    document = parse_declaration(declaration(), family_public_id=FAMILY)
    service.publication.extension(document["customProperties"])["environment"] = (
        environment
    )
    with pytest.raises(HTTPException) as error:
        service.pending_major(
            PublicationRequest(declaration=document, family_id=7, predecessor_id=21),
            db,
            principal(),
        )
    assert error_detail(error.value)["code"] == "PUBLICATION_PROFILE"
    db.scalar.assert_not_called()


def test_exact_major_retry_reaches_core_receipt_checks_after_predecessor_advances(
    monkeypatch,
):
    # Historical success receipts remain retryable even when today's predecessor version differs.
    db = database()
    db.scalar.return_value = 101
    monkeypatch.setattr(
        service.publication, "readable_product", MagicMock(return_value=product())
    )
    monkeypatch.setattr(
        service.publication, "lock_product", MagicMock(return_value=product())
    )
    document = declaration()
    document["version"] = "2.0.0"
    request = service.publication_request(
        21,
        ApplicationValidationRequest(
            declaration=document, expected_current_version="1.0.1"
        ),
        db,
        principal(),
    )
    assert request.family_id == 7 and request.predecessor_id == 21


def mock_deferred_credential(db):
    # Keep the application and its originating token independently mutable.
    credential = ExternalAgentToken(id=2, agent_id=1)
    db.get.side_effect = lambda model, *_args, **_kwargs: (
        credential if model is ExternalAgentToken else db.get.return_value
    )
    return credential


@pytest.mark.parametrize("failure", [None, "publication", "expiry"])
def test_ui_acceptance_publishes_application_major_and_rolls_back_on_error(
    monkeypatch, failure
):
    # The human task, acknowledged flag and formal release are one transaction; failed validation leaves approval retryable.
    db = database()
    credential = mock_deferred_credential(db)
    staged = product()
    staged.current_published_version = None
    staged.data_product_owner_id = 9
    staged.ownership_acknowledged = False
    staged.publication_proposal = service.publication.application_ownership_proposal(
        parse_declaration(declaration(), family_public_id=FAMILY), principal()
    )
    task = DataProductOwnershipTask(
        id=50, data_product_id=21, data_product_owner_id=9, status="pending"
    )
    db.scalar.return_value = task
    monkeypatch.setattr(
        service.publication, "lock_product", MagicMock(return_value=staged)
    )

    def finish_publication(*_args, **_kwargs):
        # Exercise rollback when the credential expires after release work starts.
        if failure == "publication":
            raise HTTPException(409, "Catalog evidence changed")
        if failure == "expiry":
            credential.expires_at = datetime.now(UTC).replace(tzinfo=None)

    publish = MagicMock(side_effect=finish_publication)
    monkeypatch.setattr(service.publication, "publish", publish)
    commit = MagicMock(return_value=staged)
    monkeypatch.setattr(product_service, "commit_data_product", commit)
    acceptance = DataProductOwnershipAcknowledgement(
        motivation="I accept accountability for this major"
    )
    if failure:
        with pytest.raises(HTTPException):
            product_service.acknowledge_ownership(21, acceptance, db, User(id=9))
        db.rollback.assert_called_once()
        commit.assert_not_called()
    else:
        assert (
            product_service.acknowledge_ownership(21, acceptance, db, User(id=9))
            is staged
        )
        assert staged.ownership_acknowledged and task.status == "completed"
        assert task.motivation == acceptance.motivation
        commit.assert_called_once()
    assert isinstance(publish.call_args.args[2], ApplicationPrincipal)
    assert publish.call_args.args[2].application_id == 1
    assert publish.call_args.kwargs == {
        "channel": "api",
        "commit": False,
    }


@pytest.mark.parametrize(
    ("change", "status"),
    [
        ("disabled", 409),
        ("foreign", 409),
        ("deleted", 409),
        ("missing", 409),
        ("revoked", 409),
        ("expired", 409),
        ("foreign-credential", 409),
        ("missing-credential", 409),
        ("publish-removed", 403),
        ("nomination-removed", 403),
    ],
)
def test_acceptance_rechecks_deferred_application_authority(
    monkeypatch, change, status
):
    # Human approval cannot substitute for the original credential or current operation grants.
    db = database()
    application = db.get.return_value
    credential = mock_deferred_credential(db)
    if change == "disabled":
        application.enabled = False
    elif change == "foreign":
        application.domain_id = 20
    elif change == "deleted":
        application.deleted_at = datetime(2026, 11, 10)
    elif change == "missing":
        db.get.return_value = None
    elif change == "revoked":
        credential.revoked_at = datetime.now(UTC).replace(tzinfo=None)
    elif change == "expired":
        credential.expires_at = datetime.now(UTC).replace(tzinfo=None) - timedelta(
            seconds=1
        )
    elif change == "foreign-credential":
        credential.agent_id = 3
    elif change == "missing-credential":
        db.get.side_effect = [application, None]
    elif change == "publish-removed":
        application.permissions.remove("data_product_publish")
    elif change == "nomination-removed":
        application.permissions.remove("data_product_publish.nominate_owner")
    staged = product()
    staged.current_published_version = None
    staged.data_product_owner_id = 9
    staged.ownership_acknowledged = True
    staged.publication_proposal = service.publication.application_ownership_proposal(
        parse_declaration(declaration(), family_public_id=FAMILY), principal()
    )
    publish = MagicMock()
    monkeypatch.setattr(service.publication, "publish", publish)
    with pytest.raises(HTTPException) as error:
        service.publish_acknowledged_major(staged, db, User(id=9))
    assert error.value.status_code == status
    assert error_detail(error.value)["code"] == "PUBLICATION_AUTHORIZATION"
    publish.assert_not_called()


def test_legacy_and_owner_transfer_acknowledgements_do_not_auto_publish(monkeypatch):
    # Existing workflows keep their separate publication step unless the application explicitly staged publish-on-acceptance.
    publish = MagicMock()
    monkeypatch.setattr(service.publication, "publish", publish)
    service.publish_acknowledged_major(product(), database(), User(id=9))
    publish.assert_not_called()


def test_missing_release_evidence_is_an_error_not_an_invented_yaml():
    # Published status alone is not proof of a release: the polling contract requires actual immutable stored evidence.
    db = database()
    product_row = MagicMock()
    product_row.mappings.return_value.one_or_none.return_value = summary_values()
    missing_release = MagicMock()
    missing_release.mappings.return_value.one_or_none.return_value = None
    db.execute.side_effect = [product_row, missing_release]
    with pytest.raises(HTTPException) as error:
        service.read_product(21, db, principal())
    assert error_detail(error.value)["code"] == "PUBLICATION_HISTORY_REQUIRED"
    assert error.value.status_code == 409


def test_application_example_is_valid_without_client_family_identity():
    # The documented ID-free YAML must satisfy the pinned official schema after trusted server normalization.
    example = (
        Path(__file__).resolve().parents[3]
        / "docs/design/publishing-examples-odcs/publish-application-data-product.yaml"
    ).read_text()
    parsed = parse_declaration(example, family_public_id=FAMILY)
    assert parsed["id"] == FAMILY
    root = service.publication.extension(parsed["customProperties"])
    assert "domain_id" not in root and "owner_reference_kind" in root


def test_update_route_exposes_pending_major_as_202(api, monkeypatch):
    # The wire status follows the new major's workflow instead of claiming publication success.
    _app, client = api
    monkeypatch.setattr(
        service,
        "update_product",
        MagicMock(
            return_value=ApplicationProductResult(
                message="Awaiting UI ownership acknowledgement",
                outcome="ownership_pending",
                data_product=detail(22, pending=True),
                created_new_major=True,
            )
        ),
    )
    response = client.put(
        "/application/data-products/21", json={"declaration": {}, "confirmed": True}
    )
    assert response.status_code == 202
    assert response.json()["data_product"]["id"] == 22
    assert response.json()["published_version"] is None


@pytest.mark.parametrize("key", ["", "   ", "a" * 129])
def test_creation_requires_nonblank_bounded_idempotency_key(key):
    # Replay protection is required for direct service callers as well as FastAPI clients.
    db = database()
    with pytest.raises(HTTPException) as error:
        service.create_product(
            ApplicationCreateRequest(declaration=declaration(), confirmed=True),
            key,
            db,
            principal(),
        )
    assert error_detail(error.value)["code"] == "IDEMPOTENCY_KEY"
    db.get.assert_not_called()


def test_creation_receipt_constraints_preserve_product_data():
    # Receipts are scoped by application/key and retain a tombstone when an unpublished Product is deleted.
    table = ApplicationProductCreation.__table__
    assert list(table.columns.keys())[-2:] == ["created_at", "updated_at"]
    assert all(
        not table.columns[name].nullable
        for name in (
            "application_id",
            "key_sha256",
            "declaration_sha256",
            "created_at",
            "updated_at",
        )
    )
    assert any(
        isinstance(c, UniqueConstraint)
        and set(c.columns.keys()) == {"application_id", "key_sha256"}
        for c in table.constraints
    )
    assert any(
        isinstance(c, ForeignKeyConstraint) and c.ondelete == "SET NULL"
        for c in table.constraints
    )


@pytest.fixture
def api():
    # Exercise the actual router with controlled principals and an inert database dependency.
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = database
    app.dependency_overrides[get_publication_principal] = principal
    with TestClient(app) as client:
        yield app, client


@pytest.mark.parametrize(
    "actor",
    [
        User(id=1, role="admin"),
        AgentPrincipal(1, 2, "Agent", 10, "steward", PUBLICATION_PERMISSIONS),
    ],
)
@pytest.mark.parametrize(
    "method,path",
    [
        ("GET", "/application/data-products"),
        ("GET", "/application/data-products/21"),
        ("POST", "/application/data-products"),
        ("PUT", "/application/data-products/21"),
        ("POST", "/application/data-products/21/validate"),
    ],
)
def test_application_routes_reject_human_and_agent_identities(api, actor, method, path):
    # Administrator cookies and external-agent tokens cannot cross the new application-only API boundary.
    app, client = api
    app.dependency_overrides[get_publication_principal] = lambda: actor
    response = client.request(
        method,
        path,
        headers={"Idempotency-Key": "request-1"},
        json={"declaration": {}, "confirmed": True},
    )
    assert response.status_code == 403


def test_create_route_requires_idempotency_key_and_explicit_confirmation(
    api, monkeypatch
):
    # Missing replay protection or caller confirmation fails before any creation service call.
    _app, client = api
    create = MagicMock()
    monkeypatch.setattr(service, "create_product", create)
    assert (
        client.post(
            "/application/data-products", json={"declaration": {}, "confirmed": True}
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/application/data-products",
            headers={"Idempotency-Key": "key"},
            json={"declaration": {}, "confirmed": False},
        ).status_code
        == 422
    )
    create.assert_not_called()


@pytest.mark.parametrize(
    "outcome,status", [("ownership_pending", 202), ("existing", 200)]
)
def test_create_route_reports_pending_or_existing_without_false_publication(
    api, monkeypatch, outcome, status
):
    # HTTP 202 explicitly carries the ownership workflow; only the update endpoint reports a new publication.
    _app, client = api
    result = ApplicationProductResult(
        message="Ownership workflow",
        outcome=outcome,
        data_product=detail(pending=outcome == "ownership_pending"),
    )
    monkeypatch.setattr(service, "create_product", MagicMock(return_value=result))
    response = client.post(
        "/application/data-products",
        headers={"Idempotency-Key": "key"},
        json={"declaration": {}, "confirmed": True},
    )
    assert response.status_code == status
    assert (
        response.json()["data_product"]["id"] == 21
        and response.json()["outcome"] == outcome
    )


def test_get_list_and_update_route_response_shapes(api, monkeypatch):
    # List excludes Assets, detail includes them, and publication exposes the resulting Product and release IDs.
    _app, client = api
    page = ApplicationProductPage(
        domain_id=10,
        items=[ApplicationProductSummary(**detail().model_dump(exclude={"assets"}))],
        total=1,
        offset=0,
        limit=50,
    )
    monkeypatch.setattr(service, "list_products", MagicMock(return_value=page))
    monkeypatch.setattr(service, "read_product", MagicMock(return_value=detail()))
    monkeypatch.setattr(
        service,
        "update_product",
        MagicMock(
            return_value=ApplicationProductResult(
                message="Published",
                outcome="published",
                data_product=detail(22),
                release_id=101,
                published_version="2.0.0",
                created_new_major=True,
            )
        ),
    )
    listed = client.get("/application/data-products")
    assert listed.status_code == 200 and "assets" not in listed.json()["items"][0]
    read = client.get("/application/data-products/21").json()
    assert read["assets"] == []
    assert read["compatibility_status"] == "not_assessed"
    assert read["compatibility"]["version"] == "1.0.0"
    assert read["compatibility"]["sources"] == []
    updated = client.put(
        "/application/data-products/21", json={"declaration": {}, "confirmed": True}
    )
    assert updated.status_code == 200 and updated.json()["data_product"]["id"] == 22
    assert updated.json()["created_new_major"]


@pytest.mark.parametrize(
    "field",
    ["id", "data_product_id", "family_id", "predecessor_id", "domain_id", "status"],
)
def test_update_envelope_forbids_identity_and_lifecycle_overrides(field):
    # The path, token and shared publication policy remain authoritative instead of body-provided target fields.
    with pytest.raises(ValidationError):
        ApplicationUpdateRequest.model_validate(
            {"declaration": {}, "confirmed": True, field: 99}
        )


def test_openapi_documents_application_responses_and_required_replay_header(api):
    # FastAPI OpenAPI remains the complete typed contract rather than a second handwritten client schema.
    app, _client = api
    schema = app.openapi()
    post = schema["paths"]["/application/data-products"]["post"]
    assert {"200", "202"} <= post["responses"].keys()
    assert any(
        parameter["name"] == "Idempotency-Key" and parameter["required"]
        for parameter in post["parameters"]
    )
    definitions = schema["components"]["schemas"]
    assert "assets" not in definitions["ApplicationProductSummary"]["properties"]
    assert "assets" in definitions["ApplicationProductDetail"]["properties"]
    assert {"compatibility_status", "compatibility"} <= set(
        definitions["ApplicationProductDetail"]["required"]
    )
    assert "compatibility" not in definitions["ApplicationProductSummary"]["properties"]
    assert "id" not in definitions["ApplicationUpdateRequest"]["properties"]
