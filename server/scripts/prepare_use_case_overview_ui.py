"""Prepare additive deterministic portfolio evidence only inside an explicitly isolated test catalogue."""

import argparse
import json
import secrets
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select

from app.core.config import application_environment
from app.core.database import model_registry  # noqa: F401

# isort: split
from app.business_values.enums import Frequency, RecurrencePeriod, ValueType
from app.business_values.model import BusinessValue
from app.core.database.session import SessionLocal, engine
from app.core.security import hash_password
from app.data_products.model import DataProductAsset, DataProductUseCase
from app.data_products.schemas import DataProductCreate
from app.data_quality.model import DataQualityCheck
from app.data_quality.schemas import DataQualityExecutionCreate
from app.data_quality.service import create_seed_execution
from app.use_cases.model import UseCase
from app.users.model import User
from scripts.ui_product_fixtures import create_ui_product


def prepare(output: Path, test_database: str) -> None:
    # No production/development catalogue is eligible, and reruns reuse the same private validation identities.
    if (
        application_environment() == "PRODUCTION"
        or engine.url.database != test_database
        or not test_database.endswith("_test")
    ):
        raise RuntimeError(
            "Select the explicitly isolated *_test catalogue; production is forbidden"
        )
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists():
        print("Existing private portfolio fixture preserved")
        return
    password = secrets.token_urlsafe(24)
    with SessionLocal() as db:
        actor = User(
            username="portfolio.validation",
            firstname="Portfolio",
            lastname="Validation",
            email="portfolio.validation@example.test",
            password=hash_password(password),
            role="admin",
        )
        db.add(actor)
        db.commit()
        cases = {row.name: row for row in db.scalars(select(UseCase))}
        representative = cases["Country Regulatory Reporting"]
        products = []
        for label, outcome, status in [
            ("Regulatory reporting", "fail", "published"),
            ("Customer interactions", "pass", "published"),
            ("Consent monitoring", "warn", "published"),
            ("Unmonitored source", None, "published"),
            ("Unpublished proposal", None, "build"),
        ]:
            # Shared publication services create real declarations rather than bypassing publication protection.
            product = create_ui_product(
                DataProductCreate.model_validate(
                    dict(
                        name=f"Portfolio {label}",
                        definition=f"Governed {label.lower()} information for the validation portfolio.",
                        type="subject-oriented",
                        update_frequency="daily",
                        domain_id=representative.domain_id,
                        data_product_owner_id=actor.id,
                        certification_status=False,
                        status=status,
                    )
                ),
                db,
                actor,
                actor,
            )
            db.commit()
            products.append(product)
            asset_id = db.scalar(
                select(DataProductAsset.asset_id).where(
                    DataProductAsset.data_product_id == product.id
                )
            )
            if asset_id and outcome:
                check = DataQualityCheck(
                    asset_id=asset_id,
                    name=f"{label} completeness",
                    provider="local",
                    severity="critical" if outcome == "fail" else "medium",
                    weight=Decimal("1"),
                    freshness_interval_hours=87600,
                )
                db.add(check)
                db.flush()
                extra_results = []
                if outcome == "warn":
                    # A warned check scores 50; four passing weight units make the canonical Product score Amber (90).
                    supporting = DataQualityCheck(
                        asset_id=asset_id,
                        name=f"{label} supporting accuracy",
                        provider="local",
                        severity="medium",
                        weight=Decimal("4"),
                        freshness_interval_hours=87600,
                    )
                    db.add(supporting)
                    db.flush()
                    extra_results.append({"check_id": supporting.id, "outcome": "pass"})
                now = datetime.now(UTC)
                create_seed_execution(
                    db,
                    DataQualityExecutionCreate.model_validate(
                        {
                            "provider": "local",
                            "started_at": now,
                            "completed_at": now,
                            "results": extra_results
                            + [
                                {
                                    "check_id": check.id,
                                    "outcome": outcome,
                                    "executed_at": now,
                                }
                            ],
                        }
                    ),
                )
                db.commit()
        links = {
            "Country Regulatory Reporting": [0, 3],
            "Customer Consent Monitoring": [2, 4],
            "Claims Fraud Detection": [1],
            "Claims Settlement Optimisation": [1, 2],
            "Customer 360 View": [1],
            "Application Portfolio Optimisation": [1],
        }
        for name, indexes in links.items():
            # Several Use Cases deliberately reuse one Product, verifying distinct dependency and portfolio counts.
            for index in indexes:
                db.add(
                    DataProductUseCase(
                        use_case_id=cases[name].id, data_product_id=products[index].id
                    )
                )
        values = {
            "Claims Fraud Detection": ("800000.00", "Fraud prevention"),
            "Claims Settlement Optimisation": (
                "1200000.00",
                "Efficient claims settlement",
            ),
            "Application Portfolio Optimisation": ("450000.00", "Portfolio savings"),
        }
        for name, case in cases.items():
            saved = db.scalar(
                select(BusinessValue).where(BusinessValue.use_case_id == case.id)
            )
            if saved and name in values:
                amount, label = values[name]
                saved.name = label
                saved.value_type = ValueType.QUANTITATIVE
                saved.estimated_value = Decimal(amount)
                saved.unit = "EUR"
                saved.frequency = Frequency.RECURRING
                saved.recurrence_period = RecurrencePeriod.YEARLY
            elif saved and name == "Country Regulatory Reporting":
                saved.name = "Regulatory obligation"
            elif saved and name == "Customer Consent Monitoring":
                saved.name = "Compliance assurance"
            elif saved and name == "Customer 360 View":
                saved.name = "Better customer experience"
        db.commit()
        output.write_text(
            json.dumps(
                {
                    "username": actor.username,
                    "password": password,
                    "case_ids": {name: row.id for name, row in cases.items()},
                    "product_ids": [product.id for product in products],
                },
                indent=2,
            )
        )
        output.chmod(0o600)
    print("Private real-API portfolio fixture prepared")


def main() -> None:
    # Explicit database confirmation and a caller-selected private output keep preview identities out of the repository.
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test-database", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    prepare(args.output, args.test_database)


if __name__ == "__main__":
    main()
