"""Verify application Issue progress and human decisions through separate HTTP clients."""

import json
from uuid import uuid4

from sqlalchemy import select

from app.assets.model import Asset, AssetType
from app.data_issues.model import DataIssue, DataIssueEvent
from tests.external_applications.http_contract.support import status

BASE = "/application/issues/{issue_id}"
TRANSITIONS = {
    "/start-triage",
    "/start",
    "/block",
    "/unblock",
    "/submit-for-verification",
}
OPERATIONS = {
    "GET /application/issues",
    "POST /application/issues",
    f"GET {BASE}",
    f"PATCH {BASE}",
    f"PATCH {BASE}/planning",
    f"GET {BASE}/evidence",
    f"POST {BASE}/evidence",
    f"GET {BASE}/evidence/{{evidence_id}}/attachment",
    *(f"POST {BASE}{transition}" for transition in TRANSITIONS),
}


def test_issue_progress_and_evidence(http_api, api_database, api_owner):
    # A human completes triage and planning for the application-reported Issue.
    owner, _, domain, _ = api_owner
    with api_database.begin() as db:
        kind = db.scalars(select(AssetType.id).where(AssetType.code == "table")).one()
        affected = Asset(
            name="Reconciliation input", asset_type_id=kind, data_domain_id=domain.id
        )
        db.add(affected)
    intake = {
        "title": "Reconcile the ledger",
        "description": "Difference in reported balance",
        "subjects": [
            {"subject_type": "asset", "subject_id": affected.id, "role": "PRIMARY"}
        ],
    }
    headers = {"Idempotency-Key": str(uuid4())}
    issue = http_api.call(
        "POST /application/issues", expected=201, json=intake, headers=headers
    ).json()
    assert issue["title"] == intake["title"] and issue["reporter"] is None
    path = f"/application/issues/{issue['id']}"
    human = f"/data-issues/{issue['id']}"
    token = http_api.credentials["all"].token
    replay = http_api.request(
        "POST", "/application/issues", token=token, json=intake, headers=headers
    )
    status(replay, 201)
    assert replay.json()["id"] == issue["id"]
    status(
        http_api.request(
            "POST",
            "/application/issues",
            token=token,
            json={**intake, "title": "Different"},
            headers=headers,
        ),
        409,
    )
    current = http_api.call(f"GET {BASE}", path=path).json()
    assert current["title"] == issue["title"]
    assert (
        http_api.call("GET /application/issues", params={"search": "ledger"}).json()[
            "items"
        ][0]["id"]
        == issue["id"]
    )
    assert (
        http_api.request(
            "GET", path, token=http_api.credentials["foreign"].token
        ).status_code
        == 404
    )

    def transition(suffix, state, **fields):
        # Progress state is versioned across both machine and human operations.
        return http_api.call(
            f"POST {BASE}{suffix}",
            path=path + suffix,
            json={"expected_version": state["version"], **fields},
        ).json()

    current = transition("/start-triage", current)
    assert current["status"] == "TRIAGE"
    current = transition("/block", current, reason="Waiting for reconciliation")
    assert current["blocked"]
    current = transition("/unblock", current, reason="Source records available")
    assert not current["blocked"]
    # The complete-triage form accepts a review directly from NEW and can retain an attachment.
    attachment_issue = http_api.request(
        "POST",
        "/application/issues",
        token=token,
        json={**intake, "title": "Retain a source comparison"},
        headers={"Idempotency-Key": str(uuid4())},
    )
    status(attachment_issue, 201)
    attachment_issue = attachment_issue.json()
    attachment_path = f"/application/issues/{attachment_issue['id']}"
    data = b"reference,total\nledger,100\n"
    reviewed = http_api.admin.post(
        f"/data-issues/{attachment_issue['id']}/complete-triage",
        data={
            "data": json.dumps(
                {
                    "expected_version": attachment_issue["version"],
                    "category": "QUALITY",
                    "quality_dimension": "ACCURACY",
                    "description": "Compared reported balances",
                    "observed_outcome": "Accounts disagree",
                    "expected_state": "Accounts agree",
                    "business_impact": "Additional review time",
                    "severity": "medium",
                    "data_domain_id": domain.id,
                    "affected_data_domain_id": domain.id,
                    "affected_subject": {
                        "subject_type": "asset",
                        "subject_id": affected.id,
                        "role": "AFFECTED",
                    },
                    "suggested_assignee_id": owner.id,
                }
            )
        },
        files={"files": ("comparison.csv", data, "text/csv")},
    )
    status(reviewed, 200)
    page = http_api.call(
        f"GET {BASE}/evidence", path=attachment_path + "/evidence"
    ).json()
    attached = next(
        item
        for item in page["items"]
        if item.get("attachment_filename") == "comparison.csv"
    )
    download = http_api.call(
        f"GET {BASE}/evidence/{{evidence_id}}/attachment",
        path=attachment_path + f"/evidence/{attached['id']}/attachment",
    )
    assert (
        download.content == data
        and "attachment" in download.headers["content-disposition"]
    )
    planned = http_api.admin.post(
        human + "/plan",
        json={
            "expected_version": current["version"],
            "reason": "Reconciliation scope agreed",
            "owner_id": owner.id,
            "category": "QUALITY",
            "acceptance_criteria": "All balances match",
        },
    )
    status(planned, 200)
    current = http_api.call(
        f"PATCH {BASE}/planning",
        path=path + "/planning",
        json={"expected_version": planned.json()["version"], "priority": "high"},
    ).json()
    assert current["priority"] == "high"
    current = transition("/start", current, reason="Begin plan")
    assert current["status"] == "IN_PROGRESS"
    evidence = http_api.call(
        f"POST {BASE}/evidence",
        path=path + "/evidence",
        expected=201,
        json={
            "expected_version": current["version"],
            "evidence_type": "INVESTIGATION",
            "explanation": "Compared all ledger accounts",
        },
    ).json()
    assert evidence["submitted_by"] is None
    current = http_api.request("GET", path, token=token).json()
    current = http_api.call(
        f"PATCH {BASE}",
        path=path,
        json={
            "expected_version": current["version"],
            "resolution_summary": "Provider totals reconciled",
        },
    ).json()
    pending = transition("/submit-for-verification", current, reason="Ready for review")
    assert pending["status"] == "VERIFICATION"
    with api_database() as db:
        row = db.get_one(DataIssue, issue["id"])
        assert row.status == "VERIFICATION" and row.owner_id == owner.id
        events = db.scalars(
            select(DataIssueEvent).where(DataIssueEvent.issue_id == issue["id"])
        ).all()
        assert {"user", "application"} <= {event.actor_kind for event in events}
    http_api.complete(OPERATIONS)
