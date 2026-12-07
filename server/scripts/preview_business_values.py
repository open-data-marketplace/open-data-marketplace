"""Opt-in, deterministic Business Value visual verification on an isolated development database.

Seed with BUSINESS_VALUE_PREVIEW_PASSWORD set, then serve this module with uvicorn --reload.
The fixture replaces only the provider model; authentication, permissions, SDK execution,
context loading, validation, audit and all CRUD endpoints remain real.
"""

import argparse
import json
import os
from contextlib import asynccontextmanager
from datetime import date

from agents import ModelResponse
from agents.usage import Usage
from openai.types.responses import ResponseOutputMessage, ResponseOutputText
from pydantic import SecretStr
from sqlalchemy import select

from app.core.database import model_registry  # noqa: F401

# isort: split
from app.agent.settings import AgentSettings
from app.business_values import router as benefit_router
from app.business_values.model import BusinessValue
from app.business_values.suggestions import AgentSuggestions
from app.core.config import application_environment
from app.core.database.session import SessionLocal, engine
from app.core.security import hash_password
from app.data_products.model import DataProductUseCase
from app.data_products.schemas import DataProductCreate
from app.data_use_contracts.models import DataUseContract, DataUseContractDataProduct
from app.domains.model import Domain
from app.main import app
from app.use_cases.model import UseCase, UseCaseActivity
from app.users.model import User
from scripts.ui_product_fixtures import create_ui_product
from tests.agent_fakes import ScriptedModel

PROPOSALS = AgentSuggestions.model_validate(
    {
        "suggestions": [
            {
                "name": "Portfolio review time savings",
                "value_type": "QUANTITATIVE",
                "category": "PRODUCTIVITY",
                "estimated_value": "1200.00",
                "unit": "hours",
                "frequency": "RECURRING",
                "recurrence_period": "YEARLY",
                "impact": "MEDIUM",
                "description": "Reduce manual inventory reconciliation. Planning estimate; validate with the portfolio team before relying on it.",
                "source": "AI_GENERATED",
                "estimate_evidence": "Inventory reconciliation can save 1,200 hours each year.",
            },
            {
                "name": "Faster application onboarding",
                "value_type": "QUALITATIVE",
                "category": "INNOVATION",
                "estimated_value": None,
                "unit": None,
                "frequency": "ONE_OFF",
                "recurrence_period": None,
                "impact": "MEDIUM",
                "description": "A clear portfolio inventory can help teams find reusable application capabilities. No numerical estimate is available.",
                "source": "AI_GENERATED",
                "estimate_evidence": None,
            },
        ]
    }
)


def require_preview_database() -> None:
    # This fixture must never replace a production provider or seed a normal application database.
    if application_environment() != "DEVELOPMENT" or not (
        engine.url.database or ""
    ).endswith("_business_value_ui_test"):
        raise RuntimeError(
            "Business Value preview requires DEVELOPMENT and a dedicated _business_value_ui_test database"
        )


class PreviewModel(ScriptedModel):
    # The real Agents SDK validates deterministic output through the production suggestion workflow.
    async def get_response(self, *args, **kwargs) -> ModelResponse:
        # Only provider output is substituted; the browser still exercises the actual FastAPI endpoint.
        return ModelResponse(
            output=[
                ResponseOutputMessage(
                    id="business-value-preview",
                    role="assistant",
                    status="completed",
                    type="message",
                    content=[
                        ResponseOutputText(
                            type="output_text",
                            text=PROPOSALS.model_dump_json(),
                            annotations=[],
                        )
                    ],
                )
            ],
            usage=Usage(),
            response_id="business-value-preview",
        )


original_lifespan = app.router.lifespan_context


@asynccontextmanager
async def preview_lifespan(application):
    # Make fixture use explicit in the process log and keep the shared production startup checks.
    require_preview_database()
    async with original_lifespan(application):
        application.state.agent_model = PreviewModel([])
        print(
            "BUSINESS VALUE PREVIEW: deterministic SDK model; no live LLM call.",
            flush=True,
        )
        yield


require_preview_database()
app.router.lifespan_context = preview_lifespan
# This module is never imported by the production app; no fixture switch is added to normal startup.
benefit_router.agent_settings = lambda: AgentSettings(
    api_key=SecretStr("deterministic-preview-only")
)


def seed_preview() -> dict[str, int]:
    # Seed realistic relationships once; subsequent visual runs preserve any explicitly saved edits.
    password = os.environ.get("BUSINESS_VALUE_PREVIEW_PASSWORD")
    if not password:
        raise RuntimeError("Set BUSINESS_VALUE_PREVIEW_PASSWORD before seeding")
    with SessionLocal() as db, db.begin():
        existing = db.scalar(
            select(UseCase).where(UseCase.name == "Application Portfolio Optimisation")
        )
        if existing:
            return {"use_case_id": existing.id}
        user = User(
            username="business-value-preview",
            firstname="Laura",
            lastname="de Vries",
            password=hash_password(password),
            email="business-value-preview@example.test",
            role="admin",
        )
        db.add(user)
        db.flush()
        domain = Domain(
            name="IT", description="Information Technology", functional_owner_id=user.id
        )
        db.add(domain)
        db.flush()
        case = UseCase(
            name="Application Portfolio Optimisation",
            description="Provide insight into the application landscape to identify simplification, consolidation and rationalisation opportunities.",
            business_objective="Support data-driven decision making on application lifecycle management, cost optimisation and risk reduction. Inventory reconciliation can save 1,200 hours each year.",
            type="defensive",
            status="active",
            domain_id=domain.id,
            use_case_owner_id=user.id,
        )
        db.add(case)
        db.flush()
        for name, value_type, category, amount, frequency, period, impact in [
            (
                "IT cost reduction",
                "QUANTITATIVE",
                "COST_REDUCTION",
                "350000.00",
                "RECURRING",
                "YEARLY",
                "HIGH",
            ),
            (
                "Lower operational risk",
                "QUALITATIVE",
                "RISK_REDUCTION",
                None,
                "RECURRING",
                "YEARLY",
                "HIGH",
            ),
            (
                "Migration cost avoidance",
                "QUANTITATIVE",
                "COST_REDUCTION",
                "90000.00",
                "ONE_OFF",
                None,
                "MEDIUM",
            ),
        ]:
            db.add(
                BusinessValue(
                    use_case_id=case.id,
                    name=name,
                    value_type=value_type,
                    category=category,
                    estimated_value=amount,
                    unit="EUR" if amount else None,
                    frequency=frequency,
                    recurrence_period=period,
                    impact=impact,
                    description="Development planning estimate. Review with the portfolio team before relying on it.",
                    source="MANUAL",
                )
            )
        products = []
        for name in [
            "Application Inventory",
            "Cost Data",
            "Vulnerability Data",
            "Asset Register",
        ]:
            product = create_ui_product(
                DataProductCreate(
                    name=name,
                    definition=f"{name} supporting application portfolio decisions.",
                    type="subject-oriented",
                    update_frequency="daily",
                    status="published",
                    data_product_owner_id=user.id,
                    domain_id=domain.id,
                    certification_status=True,
                ),
                db,
                user,
                user,
            )
            products.append(product)
            db.add(DataProductUseCase(data_product_id=product.id, use_case_id=case.id))
        for index, purpose in enumerate(
            [
                "Analyse application usage and rationalisation opportunities",
                "Cost allocation and efficiency analysis",
                "Application risk assessment",
            ]
        ):
            contract = DataUseContract(
                use_case_activity=UseCaseActivity(
                    use_case=case,
                    name=purpose,
                    description="Review governed portfolio data.",
                ),
                purpose=purpose,
                justification="Support governed portfolio planning.",
                start_date=date(2026, 4, 1),
                status="proposed",
                requested_by_user_id=user.id,
            )
            db.add(contract)
            db.flush()
            for product in products[index : index + 2]:
                db.add(
                    DataUseContractDataProduct(
                        data_use_contract_id=contract.id,
                        data_product_id=product.id,
                        data_product_owner_id=user.id,
                    )
                )
        return {"use_case_id": case.id}


if __name__ == "__main__":
    # Seeding is an explicit operation, independent of development-server startup.
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", action="store_true", required=True)
    parser.parse_args()
    print(json.dumps(seed_preview()))
