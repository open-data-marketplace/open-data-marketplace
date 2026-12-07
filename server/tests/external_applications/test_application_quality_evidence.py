"""Real application bearers publish immutable evidence only within their authority."""

from datetime import UTC, datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.assets.history_service import finalize_history_unit, stage_existing
from app.assets.model import Asset, AssetType
from app.core.database.session import SessionLocal, engine, get_db
from app.data_quality.model import (
    DataQualityCheck,
    DataQualityExecution,
    DataQualityResult,
)
from app.domains.model import Domain
from app.external_applications import service
from app.external_applications.quality_router import router
from app.external_applications.schemas import (
    ExternalApplicationConfiguration,
    ExternalApplicationTokenCreate,
    ScanPermission,
)
from app.users.model import User

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL",
)

PERMISSIONS: list[ScanPermission] = [
    "data_quality_check_read",
    "data_quality_check_create",
    "data_quality_result_read",
    "data_quality_result_publish",
]
ROOT = "/application/data-quality"


@pytest.fixture
def world():
    with SessionLocal() as db:
        identity = uuid4().hex
        admin = User(username=identity, password="unused", role="admin", email="")
        db.add(admin)
        db.flush()
        domain = Domain(
            name=identity, description="Producer domain", functional_owner_id=admin.id
        )
        foreign = Domain(
            name=uuid4().hex, description="Other domain", functional_owner_id=admin.id
        )
        db.add_all([domain, foreign])
        db.flush()
        kind = db.scalar(select(AssetType.id).where(AssetType.code == "table"))
        assert kind is not None
        own = Asset(
            name="Own", asset_type_id=kind, data_domain_id=domain.id, origin="manual"
        )
        other = Asset(
            name="Other", asset_type_id=kind, data_domain_id=foreign.id, origin="manual"
        )
        db.add_all([own, other])
        db.flush()
        soda = DataQualityCheck(
            asset_id=own.id,
            name="Soda check",
            provider="soda",
            external_check_id=identity,
        )
        hidden = DataQualityCheck(asset_id=other.id, name="Foreign check")
        db.add_all([soda, hidden])
        db.commit()

        def registration():
            application = service.create_application(
                db,
                admin,
                ExternalApplicationConfiguration(
                    name=uuid4().hex,
                    description="Quality producer",
                    domain_id=domain.id,
                    scan_permissions=PERMISSIONS,
                ),
            )
            credential, secret = service.issue_token(
                db,
                admin,
                application.id,
                ExternalApplicationTokenCreate(expires_at=None),
            )
            return application, credential, {"Authorization": f"Bearer {secret}"}

        application, credential, headers = registration()
        _, _, second_headers = registration()
        api = FastAPI()
        api.include_router(router)
        api.dependency_overrides[get_db] = lambda: db
        with TestClient(api) as client:
            yield (
                db,
                client,
                headers,
                application,
                credential,
                own,
                other,
                soda,
                hidden,
                second_headers,
                foreign,
            )


def create(world):
    _, client, headers, _, _, asset, *_ = world
    response = client.post(
        f"{ROOT}/checks",
        headers=headers,
        json={
            "asset_id": asset.id,
            "external_check_id": "non-null",
            "name": "Required account",
            "definition": "The account identifier must be present",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def observation(**changes):
    return {
        "external_result_id": "result-1",
        "outcome": "pass",
        "executed_at": datetime.now(UTC).replace(microsecond=0).isoformat(),
        "measured_value": "99.00",
        "measured_unit": "percent",
        **changes,
    }


def test_create_and_result_retries_preserve_identity_and_reject_changed_evidence(world):
    db, client, headers, application, _, asset, *_ = world
    check = create(world)
    assert check["provider"] == "external_application"
    assert check["external_instance"] == f"external-application:{application.id}"
    same = client.post(
        f"{ROOT}/checks",
        headers=headers,
        json={
            "asset_id": asset.id,
            "external_check_id": "non-null",
            "name": "Required account",
            "definition": "The account identifier must be present",
        },
    )
    assert same.status_code == 200 and same.json()["id"] == check["id"]
    conflict = client.post(
        f"{ROOT}/checks",
        headers=headers,
        json={
            "asset_id": asset.id,
            "external_check_id": "non-null",
            "name": "Changed definition",
        },
    )
    assert conflict.status_code == 409
    data = observation()
    path = f"{ROOT}/checks/{check['id']}/results"
    result = client.post(path, headers=headers, json=data)
    assert result.status_code == 201, result.text
    assert result.json()["external_result_id"] == data["external_result_id"]
    assert result.json()["measured_unit"] == "percent"
    equivalent_time = (
        datetime.fromisoformat(data["executed_at"])
        .astimezone(timezone(timedelta(hours=2)))
        .isoformat()
    )
    retry = client.post(
        path,
        headers=headers,
        json={**data, "measured_value": "99", "executed_at": equivalent_time},
    )
    assert retry.status_code == 200 and retry.json()["id"] == result.json()["id"]
    changed = client.post(path, headers=headers, json={**data, "outcome": "fail"})
    assert changed.status_code == 409
    assert (
        len(
            list(
                db.scalars(
                    select(DataQualityResult).where(
                        DataQualityResult.check_id == check["id"]
                    )
                )
            )
        )
        == 1
    )
    execution = db.get(DataQualityExecution, result.json()["execution_id"])
    assert execution.execution_kind == "observation"
    assert execution.external_instance == check["external_instance"]
    shared = client.get(path, headers=world[9])
    assert (
        shared.status_code == 200
        and shared.json()["items"][0]["id"] == result.json()["id"]
    )


def test_domain_discovery_hides_foreign_checks_and_results_before_pagination(world):
    _, client, headers, _, _, _, _, soda, hidden, *_ = world
    check = create(world)
    page = client.get(f"{ROOT}/checks?limit=1", headers=headers)
    assert page.status_code == 200 and page.json()["total"] == 2
    assert len(page.json()["items"]) == 1
    assert "latest_result" not in page.json()["items"][0]
    assert client.get(f"{ROOT}/checks/{soda.id}", headers=headers).status_code == 200
    for check_id in (hidden.id, 2147483647):
        response = client.get(f"{ROOT}/checks/{check_id}/results", headers=headers)
        assert response.status_code == 404
        assert response.json()["detail"]["code"] == "QUALITY_CHECK_UNAVAILABLE"
    assert (
        client.get(f"{ROOT}/checks/{check['id']}", headers=world[9]).status_code == 200
    )


def test_only_original_application_can_publish_even_in_shared_domain(world):
    _, client, headers, _, _, _, foreign_asset, soda, hidden, second_headers, _ = world
    check = create(world)
    for check_id, token in (
        (check["id"], second_headers),
        (soda.id, headers),
        (hidden.id, headers),
    ):
        response = client.post(
            f"{ROOT}/checks/{check_id}/results", headers=token, json=observation()
        )
        assert response.status_code == 404, response.text
    assert (
        client.post(
            f"{ROOT}/checks",
            headers=headers,
            json={
                "asset_id": foreign_asset.id,
                "external_check_id": "foreign",
                "name": "Forbidden",
            },
        ).status_code
        == 404
    )


def test_out_of_order_results_retain_history_without_replacing_latest(world):
    db, client, headers, *_ = world
    check = create(world)
    data = observation()
    path = f"{ROOT}/checks/{check['id']}/results"
    assert client.post(path, headers=headers, json=data).status_code == 201
    older = observation(
        external_result_id="older",
        outcome="fail",
        executed_at=(
            datetime.fromisoformat(data["executed_at"]) - timedelta(days=1)
        ).isoformat(),
    )
    response = client.post(path, headers=headers, json=older)
    assert response.status_code == 201, response.text
    assert response.json()["record_status"] == "archived"
    history = client.get(path, headers=headers).json()
    assert history["total"] == 2
    assert history["items"][0]["outcome"] == "pass"
    current = db.scalar(
        select(DataQualityResult).where(
            DataQualityResult.current_check_id == check["id"]
        )
    )
    assert current.outcome == "pass"


@pytest.mark.parametrize(
    "permission,path,method",
    [
        ("data_quality_check_read", "/checks", "get"),
        ("data_quality_check_create", "/checks", "post"),
        ("data_quality_result_read", "/checks/{id}/results", "get"),
        ("data_quality_result_publish", "/checks/{id}/results", "post"),
    ],
)
def test_operations_require_independent_explicit_grants(
    world, permission, path, method
):
    db, client, headers, application, *_ = world
    check = create(world)
    application.permissions = [
        item for item in application.permissions if item != permission
    ]
    db.commit()
    kwargs = {"headers": headers}
    if method == "post":
        kwargs["json"] = (
            observation()
            if "results" in path
            else {
                "asset_id": world[5].id,
                "external_check_id": "other",
                "name": "Other",
            }
        )
    response = getattr(client, method)(ROOT + path.format(id=check["id"]), **kwargs)
    assert response.status_code == 403


@pytest.mark.parametrize(
    "change", ["asset_domain", "application_domain", "revoke", "inactive"]
)
def test_live_authority_changes_stop_reads_or_publication(world, change):
    db, client, headers, application, credential, asset, _, _, _, _, foreign = world
    check = create(world)
    if change == "asset_domain":
        stage_existing(db, asset)
        asset.data_domain_id = foreign.id
        finalize_history_unit(db)
    elif change == "application_domain":
        application.domain_id = foreign.id
    elif change == "revoke":
        credential.revoked_at = datetime.now(UTC).replace(tzinfo=None)
    else:
        db.get(DataQualityCheck, check["id"]).status = "inactive"
    db.commit()
    response = client.post(
        f"{ROOT}/checks/{check['id']}/results", headers=headers, json=observation()
    )
    assert response.status_code == (401 if change == "revoke" else 404)
    assert not list(
        db.scalars(
            select(DataQualityResult).where(DataQualityResult.check_id == check["id"])
        )
    )


@pytest.mark.parametrize(
    "body",
    [
        {"provider": "soda"},
        {"application_id": 1},
        {"domain_id": 1},
        {"external_instance": "spoof"},
    ],
)
def test_creation_rejects_body_supplied_authority(world, body):
    _, client, headers, _, _, asset, *_ = world
    response = client.post(
        f"{ROOT}/checks",
        headers=headers,
        json={
            "asset_id": asset.id,
            "external_check_id": "x",
            "name": "x",
            **body,
        },
    )
    assert response.status_code == 422


def test_result_rejects_naive_timestamp_and_forged_provenance(world):
    _, client, headers, *_ = world
    check = create(world)
    path = f"{ROOT}/checks/{check['id']}/results"
    for change in (
        {"executed_at": "2026-11-21T12:00:00"},
        {"ingestion_run_id": 1},
        {"check_id": check["id"]},
    ):
        assert (
            client.post(path, headers=headers, json=observation(**change)).status_code
            == 422
        )
    assert client.get(f"{ROOT}/checks").status_code == 401


@pytest.mark.parametrize("outcome", ["fail", "warn", "error"])
def test_non_passing_observations_use_the_existing_assessment_pipeline(world, outcome):
    db, client, headers, *_ = world
    check = create(world)
    result = client.post(
        f"{ROOT}/checks/{check['id']}/results",
        headers=headers,
        json=observation(outcome=outcome),
    )
    assert result.status_code == 201, result.text
    current = db.scalar(
        select(DataQualityResult).where(
            DataQualityResult.current_check_id == check["id"]
        )
    )
    assert current.outcome == outcome


def test_legacy_execution_identity_cannot_return_unrelated_evidence(world):
    from app.external_applications.scan_authorization import digest

    db, client, headers, application, *_ = world
    check = create(world)
    data = observation()
    execution = DataQualityExecution(
        provider="external_application",
        external_instance=f"external-application:{application.id}",
        external_execution_id=f"check:{check['id']}:result:{digest(data['external_result_id'])}",
        execution_status="completed",
        started_at=datetime.now(UTC).replace(tzinfo=None),
    )
    db.add(execution)
    db.flush()
    db.add(
        DataQualityResult(
            check_id=check["id"],
            execution_id=execution.id,
            external_result_id="different-result",
            outcome="pass",
            record_status="current",
            executed_at=execution.started_at,
        )
    )
    db.commit()
    response = client.post(
        f"{ROOT}/checks/{check['id']}/results", headers=headers, json=data
    )
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "QUALITY_RESULT_CONFLICT"


def test_conflicting_receipt_is_rechecked_inside_shared_ingestion(world, monkeypatch):
    from app.external_applications import quality_evidence_service as evidence

    db, client, headers, *_ = world
    check = create(world)
    original = evidence.quality._ingest_execution

    def introduce_receipt(session, data, **kwargs):
        execution = DataQualityExecution(
            provider=data.provider,
            external_instance=data.external_instance,
            external_execution_id=data.external_execution_id,
            execution_status="completed",
            started_at=data.started_at.replace(tzinfo=None),
        )
        session.add(execution)
        session.flush()
        session.add(
            DataQualityResult(
                check_id=check["id"],
                execution_id=execution.id,
                external_result_id="different-receipt",
                outcome="pass",
                record_status="current",
                executed_at=execution.started_at,
            )
        )
        session.flush()
        return original(session, data, **kwargs)

    monkeypatch.setattr(evidence.quality, "_ingest_execution", introduce_receipt)
    response = client.post(
        f"{ROOT}/checks/{check['id']}/results", headers=headers, json=observation()
    )
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "QUALITY_RESULT_CONFLICT"


def test_openapi_describes_retries_and_rejects_client_provenance():
    api = FastAPI()
    api.include_router(router)
    document = api.openapi()
    for path in (f"{ROOT}/checks", f"{ROOT}/checks/{{check_id}}/results"):
        responses = document["paths"][path]["post"]["responses"]
        assert (
            responses["200"]["content"]["application/json"]["schema"]
            == responses["201"]["content"]["application/json"]["schema"]
        )
    for name in ("ApplicationCheckCreate", "ApplicationResultPublish"):
        assert document["components"]["schemas"][name]["additionalProperties"] is False
