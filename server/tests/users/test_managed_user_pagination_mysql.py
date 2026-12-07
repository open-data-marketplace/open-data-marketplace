"""Verify directory page boundaries and domain filtering against isolated PostgreSQL 8."""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from app.core.database.session import SessionLocal, engine
from app.core.dependencies import SESSION_COOKIE
from app.core.security import create_session_token
from app.data_issues.model import DataIssue, DataIssueAction
from app.data_products.model import DataProduct, DataProductFamily
from app.domains.model import Domain
from app.main import app
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL test database",
)


def test_managed_directory_pages_filters_and_total_counts() -> None:
    # More than two pages detect truncation, unstable ordering, and page-local filtering.
    prefix = f"directory-{uuid4().hex}"
    with SessionLocal() as db:
        admin = User(
            username=f"{prefix}-admin", password="unused", email="", role="admin"
        )
        members = [
            User(
                username=f"{prefix}-{index:03}",
                firstname="Directory",
                lastname=str(index),
                password="unused",
                email=f"member{index}@example.test",
                role="admin" if index == 61 else "guest",
                is_disabled=index == 57,
            )
            for index in range(62)
        ]
        special = User(
            username=f"{prefix}-%_literal", password="unused", email="", role="guest"
        )
        db.add_all([admin, *members, special])
        db.flush()
        domain = Domain(
            name=f"{prefix} Finance", description="", functional_owner_id=members[55].id
        )
        db.add(domain)
        db.flush()
        # Current ownership is projected even on later pages and for disabled owners.
        products = [
            DataProduct(
                name=f"{prefix}-product-{index}",
                definition="Directory test product",
                type="subject-oriented",
                update_frequency="daily",
                domain_id=domain.id,
                data_product_owner_id=members[57].id,
                pending_data_product_owner_id=members[56].id,
                certification_status=False,
            )
            for index in range(2)
        ]
        db.add_all(products)
        # Several responsibilities must still produce one user and one counted match.
        db.add_all(
            [
                UserDomainResponsibility(
                    user_id=members[56].id, domain_id=domain.id, role=role
                )
                for role in ["steward", "lead_data_steward"]
            ]
        )
        # Every non-closed stage counts, even when the owner has since been disabled.
        issues = [
            DataIssue(
                title=f"{prefix}-{issue_status}",
                description="Assigned directory test issue",
                data_domain_id=domain.id,
                origin="MANUAL",
                severity="low",
                priority="low",
                status=issue_status,
                owner_id=members[57].id,
                reporter_id=members[0].id,
            )
            for issue_status in (
                "NEW",
                "TRIAGE",
                "PLANNED",
                "IN_PROGRESS",
                "VERIFICATION",
            )
        ]
        issues.extend(
            [
                DataIssue(
                    title=f"{prefix}-owned-{index}",
                    description="Assigned directory test issue",
                    data_domain_id=domain.id,
                    origin="MANUAL",
                    severity="low",
                    priority="low",
                    owner_id=members[index].id,
                )
                for index in (0, 56)
            ]
        )
        issues.extend(
            [
                DataIssue(
                    title=f"{prefix}-closed-{outcome}",
                    description="Closed issues do not count as open assignments",
                    data_domain_id=domain.id,
                    origin="MANUAL",
                    severity="low",
                    priority="low",
                    status="CLOSED",
                    closure_outcome=outcome,
                    owner_id=members[57].id,
                )
                for outcome in (
                    "REMEDIATED",
                    "DUPLICATE",
                    "INVALID",
                    "WITHDRAWN",
                    "RISK_ACCEPTED",
                )
            ]
        )
        issues.append(
            DataIssue(
                title=f"{prefix}-suggested",
                description="A suggested assignee is not a confirmed owner",
                data_domain_id=domain.id,
                origin="MANUAL",
                severity="low",
                priority="low",
                reporter_id=members[57].id,
                suggested_assignee_id=members[57].id,
            )
        )
        db.add_all(issues)
        db.flush()
        # An action assignment neither transfers ownership nor multiplies Issue counts.
        db.add_all(
            [
                DataIssueAction(
                    issue_id=issues[6].id,
                    title=f"Action {index}",
                    assigned_to_id=members[57].id,
                )
                for index in range(2)
            ]
        )
        db.commit()
        issue_ids = [issue.id for issue in issues]
        product_ids = [product.id for product in products]
        family_ids = [product.family_id for product in products]
        admin_id, domain_id = admin.id, domain.id
        ids = [admin.id, *(user.id for user in members), special.id]
        member_ids = [user.id for user in members]
        special_id = special.id
    client = TestClient(app)
    client.cookies.set(SESSION_COOKIE, create_session_token(admin_id))
    try:
        pages = [
            client.get(
                "/api/admin/users",
                params={"search": prefix, "offset": offset, "limit": 25},
            )
            for offset in [0, 25, 50]
        ]
        assert all(page.status_code == 200 for page in pages)
        assert [len(page.json()["items"]) for page in pages] == [25, 25, 14]
        assert all(page.json()["total"] == 64 for page in pages)
        returned = [item["id"] for page in pages for item in page.json()["items"]]
        assert returned == sorted(ids)
        assert len(set(returned)) == 64
        issue_counts = {
            item["id"]: item["open_issue_count"]
            for page in pages
            for item in page.json()["items"]
        }
        assert issue_counts == {
            user_id: 5
            if user_id == member_ids[57]
            else int(user_id in (member_ids[0], member_ids[56]))
            for user_id in ids
        }
        assert {
            item["id"]: item["owned_data_product_count"]
            for page in pages
            for item in page.json()["items"]
        } == {user_id: 2 if user_id == member_ids[57] else 0 for user_id in ids}
        disabled = client.get(
            "/admin/users", params={"search": prefix, "account_status": "disabled"}
        ).json()
        assert disabled["total"] == 1
        assert disabled["items"][0]["open_issue_count"] == 5
        filtered = client.get(
            "/admin/users", params={"domain_id": domain_id, "search": prefix}
        ).json()
        assert filtered["total"] == 2
        assert [item["id"] for item in filtered["items"]] == member_ids[55:57]
        assert len(filtered["items"][1]["roles_and_responsibilities"]) == 2
        assert [item["open_issue_count"] for item in filtered["items"]] == [0, 1]
        assert (
            client.get("/admin/users", params={"search": f"{prefix} Finance"}).json()[
                "total"
            ]
            == 2
        )
        assert (
            client.get("/admin/users", params={"search": "Directory 56"}).json()[
                "items"
            ][0]["id"]
            == member_ids[56]
        )
        admins = client.get(
            "/admin/users", params={"role": "admin", "search": prefix}
        ).json()
        assert admins["total"] == 2
        literal = client.get("/admin/users", params={"search": f"{prefix}-%_"}).json()
        assert literal["total"] == 1
        assert literal["items"][0]["id"] == special_id
        missing = client.get(
            "/admin/users", params={"search": f"{prefix}-missing"}
        ).json()
        assert missing["items"] == [] and missing["total"] == 0
        assert missing["catalogue_total"] >= 64
        beyond = client.get(
            "/admin/users", params={"search": prefix, "offset": 100}
        ).json()
        assert beyond["items"] == [] and beyond["total"] == 64
        # Suspended records remain administratively visible, even on a later page.
        assert any(item["is_disabled"] for item in pages[2].json()["items"])
        client.cookies.set(SESSION_COOKIE, create_session_token(member_ids[0]))
        assert client.get("/admin/users").status_code == 403
    finally:
        with SessionLocal() as db:
            db.execute(delete(DataIssue).where(DataIssue.id.in_(issue_ids)))
            db.execute(delete(DataProduct).where(DataProduct.id.in_(product_ids)))
            db.execute(
                delete(DataProductFamily).where(DataProductFamily.id.in_(family_ids))
            )
            db.execute(delete(Domain).where(Domain.id == domain_id))
            db.execute(delete(User).where(User.id.in_(ids)))
            db.commit()
