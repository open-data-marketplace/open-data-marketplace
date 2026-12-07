"""Read-only MySQL checks for real browser issue reports against demo catalogue records."""

import json
import sys

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.config import application_environment
from app.core.database import model_registry  # noqa: F401
from app.core.database.session import engine
from app.data_issues.model import DataIssue, DataIssueSubject

SOURCES = (
    ("data_product", 1, "Customer Profile Data Product"),
    ("business_term", 202, "Customer"),
    ("asset", 1089, "customer_profile_id"),
    ("data_quality", 1088, "customer_profile"),
    ("use_case", 1, "Customer 360 View"),
    ("glossary", 26, "Customer & Party"),
)


def sources() -> dict[str, dict[str, object]]:
    # The browser test uses existing local catalogue identities, never fabricated source IDs.
    with Session(engine) as db:
        result: dict[str, dict[str, object]] = {}
        for kind, identity, expected_name in SOURCES:
            table = "asset" if kind == "data_quality" else kind
            row = (
                db.execute(
                    text(f"SELECT * FROM {table} WHERE id = :id"), {"id": identity}
                )
                .mappings()
                .one()
            )
            name = row["name"]
            if name != expected_name:
                raise AssertionError(
                    f"{kind} #{identity}: expected {expected_name}, found {name}"
                )
            if kind == "business_term":
                domain_id = db.scalar(
                    text("SELECT domain_id FROM glossary WHERE id = :id"),
                    {"id": row["glossary_id"]},
                )
            elif kind in {"asset", "data_quality"}:
                domain_id = db.scalar(
                    text("SELECT data_domain_id FROM source_system WHERE id = :id"),
                    {"id": row["source_system_id"]},
                )
            else:
                domain_id = row["domain_id"]
            context_column = {
                "data_product": "definition",
                "business_term": "definition",
                "asset": "description",
                "data_quality": "description",
                "use_case": "business_objective",
                "glossary": "description",
            }[kind]
            context = (row[context_column] or "").strip()[:35]
            result[kind] = {
                "id": identity,
                "name": name,
                "domain_id": domain_id,
                "context": context,
            }
            if kind == "data_product":
                result[kind]["owner_id"] = row["data_product_owner_id"]
            if kind == "data_quality":
                check = (
                    db.execute(
                        text(
                            "SELECT id, name FROM data_quality_check "
                            "WHERE asset_id = :id AND status = 'active' ORDER BY id LIMIT 1"
                        ),
                        {"id": identity},
                    )
                    .mappings()
                    .one()
                )
                result[kind]["check_id"] = check["id"]
                result[kind]["check_name"] = check["name"]
        return result


def verify(data: dict[str, object]) -> dict[str, object]:
    # Independently match the browser's unique issue ID and title to its exact subject row.
    issue_id = int(str(data["issue_id"]))
    subject_type = str(data["subject_type"])
    subject_id = int(str(data["subject_id"]))
    target_column = {
        "data_product": "data_product_id",
        "business_term": "business_term_id",
        "asset": "asset_id",
        "use_case": "use_case_id",
        "glossary": "glossary_id",
    }[subject_type]
    with Session(engine) as db:
        issue = db.get(DataIssue, issue_id)
        if issue is None:
            raise AssertionError(
                f"{subject_type} #{subject_id}: issue #{issue_id} missing"
            )
        expected_fields = {
            "title": data["title"],
            "description": data["description"],
            "expected_state": data["expected_state"],
            "business_impact": data["business_impact"],
            "category": data["category"],
            "data_domain_id": data["data_domain_id"],
            "reporter_id": data["reporter_id"],
            "severity": "medium",
            "priority": "medium",
            "status": "NEW",
            "origin": "MANUAL",
            "suggested_assignee_id": data.get("suggested_assignee_id"),
        }
        for field, expected in expected_fields.items():
            actual = getattr(issue, field)
            if actual != expected:
                raise AssertionError(
                    f"{subject_type} #{subject_id}, issue #{issue_id}: "
                    f"{field} expected {expected!r}, got {actual!r}"
                )
        if issue.created_at is None or issue.current_revision_id is None:
            raise AssertionError(
                f"Issue #{issue_id} lacks creation or revision metadata"
            )
        subjects = db.scalars(
            select(DataIssueSubject).where(DataIssueSubject.issue_id == issue_id)
        ).all()
        primary = [row for row in subjects if row.role == "PRIMARY"]
        if len(primary) != 1:
            raise AssertionError(
                f"Issue #{issue_id}: expected exactly one primary subject"
            )
        actual_id = getattr(primary[0], target_column)
        if actual_id != subject_id:
            raise AssertionError(
                f"{subject_type}: issue #{issue_id}, expected source #{subject_id}, "
                f"stored source #{actual_id}"
            )
        other_targets = (
            "asset_id",
            "data_product_id",
            "business_term_id",
            "glossary_id",
            "data_domain_id",
            "application_domain_id",
            "source_system_id",
            "use_case_id",
            "data_use_contract_id",
        )
        if any(
            getattr(primary[0], field) is not None
            for field in other_targets
            if field != target_column
        ):
            raise AssertionError(
                f"Issue #{issue_id}: a second source target was stored"
            )
        if subject_type == "asset":
            # Asset intake also records its Source System and Application Domain as affected context.
            asset = (
                db.execute(
                    text("SELECT source_system_id FROM asset WHERE id = :id"),
                    {"id": subject_id},
                )
                .mappings()
                .one()
            )
            source = (
                db.execute(
                    text(
                        "SELECT application_domain_id FROM source_system WHERE id = :id"
                    ),
                    {"id": asset["source_system_id"]},
                )
                .mappings()
                .one()
            )
            expected_context = {("source_system_id", asset["source_system_id"])}
            if source["application_domain_id"] is not None:
                expected_context.add(
                    ("application_domain_id", source["application_domain_id"])
                )
            actual_context = {
                (field, getattr(row, field))
                for row in subjects
                if row.role == "AFFECTED"
                for field in ("source_system_id", "application_domain_id")
                if getattr(row, field) is not None
            }
            if actual_context != expected_context:
                raise AssertionError(
                    f"Asset issue #{issue_id}: expected context {expected_context}, "
                    f"stored {actual_context}"
                )
        return {
            "issue_id": issue_id,
            "stored_entity_type": subject_type,
            "stored_entity_key": actual_id,
            "domain_id": issue.data_domain_id,
            "fields_correct": True,
        }


if __name__ == "__main__":
    # Refuse a production configuration even though this helper only reads records.
    if application_environment() != "DEVELOPMENT":
        raise RuntimeError("Real issue reporting E2E requires development mode")
    if sys.argv[1] == "sources":
        print(json.dumps(sources()))
    elif sys.argv[1] == "verify":
        print(json.dumps(verify(json.load(sys.stdin))))
    else:
        raise ValueError("Choose sources or verify")
