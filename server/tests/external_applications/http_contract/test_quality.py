"""Verify durable application Check identity and execution evidence."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import select

from app.assets.model import Asset, AssetType
from app.data_quality.model import DataQualityCheck, DataQualityResult
from tests.external_applications.http_contract.support import status

ROOT = "/application/data-quality"
OPERATIONS = {
    f"GET {ROOT}/checks",
    f"POST {ROOT}/checks",
    f"GET {ROOT}/checks/{{check_id}}",
    f"GET {ROOT}/checks/{{check_id}}/results",
    f"POST {ROOT}/checks/{{check_id}}/results",
}


def test_quality_application_evidence(http_api, api_database, api_owner):
    # Create independent Asset scope fixtures and inspect the actual persisted evidence.
    _, _, domain, foreign = api_owner
    with api_database.begin() as db:
        table = db.scalars(select(AssetType.id).where(AssetType.code == "table")).one()
        own, other = [
            Asset(
                name="Account",
                asset_type_id=table,
                data_domain_id=item.id,
                origin="manual",
            )
            for item in (domain, foreign)
        ]
        db.add_all([own, other])
    all_token = http_api.credentials["all"].token
    payload = {
        "asset_id": own.id,
        "external_check_id": "present",
        "name": "Account required",
        "definition": "The record has a valid account ID",
    }
    status(
        http_api.request(
            "POST",
            ROOT + "/checks",
            token=all_token,
            json={**payload, "asset_id": other.id},
        ),
        404,
    )
    check = http_api.call(f"POST {ROOT}/checks", expected=201, json=payload).json()
    assert check["name"] == payload["name"]
    assert check["asset_id"] == own.id and check["provider"] == "external_application"
    retry = http_api.request("POST", ROOT + "/checks", token=all_token, json=payload)
    status(retry, 200)
    assert retry.json()["id"] == check["id"]
    # Concurrent requests for a new check must return one created identity and one replay.
    with ThreadPoolExecutor(max_workers=2) as workers:
        futures = [
            workers.submit(
                http_api.request,
                "POST",
                ROOT + "/checks",
                token=all_token,
                json={**payload, "external_check_id": "concurrent"},
            )
            for _ in range(2)
        ]
        replies = [future.result() for future in futures]
    assert sorted(response.status_code for response in replies) == [200, 201]
    concurrent_id = replies[0].json()["id"]
    assert replies[1].json()["id"] == concurrent_id
    path = f"{ROOT}/checks/{check['id']}"
    assert http_api.call(f"GET {ROOT}/checks/{{check_id}}", path=path).json() == check
    page = http_api.call(f"GET {ROOT}/checks", params={"asset_id": own.id}).json()
    assert {row["id"] for row in page["items"]} == {check["id"], concurrent_id}
    evidence = {
        "external_result_id": "ledger-2026",
        "outcome": "pass",
        "executed_at": datetime.now(UTC).replace(microsecond=0).isoformat(),
        "measured_value": "99.25",
        "measured_unit": "percent",
    }
    recorded = http_api.call(
        f"POST {ROOT}/checks/{{check_id}}/results",
        path=path + "/results",
        expected=201,
        json=evidence,
    ).json()
    assert (
        recorded["outcome"] == "pass"
        and recorded["external_result_id"] == evidence["external_result_id"]
    )
    assert Decimal(str(recorded["measured_value"])) == Decimal("99.25")
    page = http_api.call(
        f"GET {ROOT}/checks/{{check_id}}/results", path=path + "/results"
    ).json()
    assert [row["id"] for row in page["items"]] == [recorded["id"]]
    status(
        http_api.request(
            "POST",
            path + "/results",
            token=all_token,
            json={**evidence, "outcome": "fail"},
        ),
        409,
    )
    with api_database() as db:
        assert db.get_one(DataQualityCheck, check["id"]).asset_id == own.id
        result = db.get_one(DataQualityResult, recorded["id"])
        assert (
            result.external_result_id == evidence["external_result_id"]
            and result.outcome == "pass"
        )
    http_api.complete(OPERATIONS)
