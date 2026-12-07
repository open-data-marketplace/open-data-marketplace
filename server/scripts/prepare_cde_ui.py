"""Prepare isolated real-API CDE walkthrough fixtures without changing demo seeds."""

import argparse
import json
from datetime import date
from pathlib import Path

from scripts.prepare_tags_ui import prepare

# isort: split
from app.business_terms.schemas import BusinessTermCreate
from app.business_terms.service import create_term
from app.core.database.session import SessionLocal
from app.core.security import read_session_claims
from app.critical_data_elements import service
from app.critical_data_elements.enums import Criticality
from app.critical_data_elements.schemas import CDECreate
from app.glossaries.model import Glossary
from app.users.model import User


def seed(output: Path) -> None:
    # Existing helper rejects production/non-test databases and creates real scoped users and sessions.
    prepare(output)
    payload = json.loads(output.read_text())
    with SessionLocal() as db:
        claims = read_session_claims(payload["sessions"]["admin"])
        assert claims is not None
        admin = db.get(User, claims.user_id)
        assert admin is not None
        glossary = db.get(Glossary, payload["targets"]["glossary"])
        assert glossary is not None
        payload["cdes"] = []
        payload["terms"] = []
        for index, name in enumerate(
            (
                "Policy Number",
                "Customer Identifier",
                "Premium Amount",
                "Claim Settlement Date",
                "Interest Rate",
                "Consent Status",
                "Customer Segment",
                "Risk Exposure",
                "Coverage Limit",
                "Claim Amount",
                "Reporting Period",
                "Account Balance",
                "Renewal Date",
            )
        ):
            # Stable record IDs are resolved from newly created isolated fixtures, never production records.
            term = create_term(
                db,
                BusinessTermCreate(
                    glossary_id=glossary.id,
                    name=name,
                    definition=f"{name} is the governed business meaning used consistently in customer servicing and regulatory reporting.",
                    business_term_owner_id=admin.id,
                ),
                admin,
            )
            row = service.create(
                db,
                admin,
                CDECreate(
                    business_term_id=term.id,
                    data_domain_id=None if index in {0, 4} else glossary.domain_id,
                    criticality=Criticality.CRITICAL if index < 2 else Criticality.HIGH,
                    justification=f"Accurate {name.lower()} is essential for reliable customer decisions and regulatory reporting.",
                    business_impact="Incorrect or unavailable values could delay servicing, misstate reports and undermine customer trust.",
                    owner_id=admin.id,
                    review_date=date(2026, 10, 1) if index == 2 else date(2027, 1, 15),
                ),
            )
            if index < 5:
                row = service.transition(db, admin, row.id, "approve", row.row_version)
            payload["cdes"].append(row.id)
            payload["terms"].append(term.id)
        db.commit()
    output.write_text(json.dumps(payload))
    print(f"CDE walkthrough metadata saved to {output}; isolated database only")


if __name__ == "__main__":
    # Session tokens stay in the caller's temporary fixture file, outside the repository.
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--output", type=Path, default=Path("/tmp/marketplace-cde-ui.json")
    )
    seed(parser.parse_args().output)
