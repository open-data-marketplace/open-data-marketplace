"""CDE schema, metadata, OpenAPI and migration SQL contracts without a substitute database."""

import pytest
from pydantic import ValidationError
from sqlalchemy.orm import configure_mappers

from app.critical_data_elements.model import CriticalDataElement as CDE
from app.critical_data_elements.schemas import CDECreate, CDEFilters, CDEPatch
from app.main import app


def test_metadata_relationships_and_generated_scope() -> None:
    # ORM registration, unambiguous User references and timestamp order must survive application startup.
    configure_mappers()
    table = CDE.__table__
    assert list(table.columns.keys())[-2:] == ["created_at", "updated_at"]
    assert table.c.scope_key.computed is not None
    assert str(table.c.scope_key.computed.sqltext) == "coalesce(data_domain_id, 0)"
    assert table.c.scope_key.computed.persisted
    for name in ("business_term", "data_domain", "owner", "steward", "approver"):
        assert name in CDE.__mapper__.relationships
    assert CDE(data_domain_id=None).is_enterprise
    assert CDE(data_domain_id=1).scope == "DOMAIN"


@pytest.mark.parametrize(
    "field",
    [
        "status",
        "approved_by",
        "approved_at",
        "created_by",
        "created_at",
        "business_term_id",
        "data_domain_id",
        "row_version",
        "scope_key",
    ],
)
def test_patch_cannot_change_protected_fields(field: str) -> None:
    # Neither ordinary users nor administrators can bypass lifecycle/scope rules through PATCH.
    with pytest.raises(ValidationError):
        CDEPatch.model_validate({field: 1})


@pytest.mark.parametrize("body", ["", "  ", "x" * 10001])
def test_required_justification(body: str) -> None:
    # Every designation needs bounded, non-blank business reasoning.
    with pytest.raises(ValidationError):
        CDECreate.model_validate(
            dict(business_term_id=1, criticality="HIGH", justification=body)
        )


def test_schema_partial_updates_and_explicit_enterprise_filter() -> None:
    # Omission and null are distinct for writes; enterprise-only true compiles to a dedicated scope filter.
    assert CDEPatch().model_dump(exclude_unset=True) == {}
    assert CDEPatch(owner_id=None).model_dump(exclude_unset=True) == {"owner_id": None}
    for name in ("criticality", "justification"):
        with pytest.raises(ValidationError):
            CDEPatch.model_validate({name: None})
    assert CDEFilters().enterprise_only is None
    assert CDEFilters(enterprise_only=True).data_domain_id is None
    with pytest.raises(ValidationError):
        CDEFilters(enterprise_only=True, data_domain_id=1)
    with pytest.raises(ValidationError):
        CDEFilters.model_validate(
            dict(review_date_from="2026-12-02", review_date_to="2026-12-01")
        )


def test_openapi_has_flat_filters_and_lifecycle_contracts() -> None:
    # Existing API aliases share these unprefixed OpenAPI operations and validated response schemas.
    schema = app.openapi()
    listing = schema["paths"]["/critical-data-elements"]["get"]
    params = {item["name"] for item in listing["parameters"]}
    assert {
        "enterprise_only",
        "business_term_id",
        "data_domain_id",
        "criticality",
        "status",
        "owner_id",
        "steward_id",
        "review_date",
        "offset",
        "limit",
    } <= params
    assert "filters" not in params
    for action in ("approve", "retire", "reactivate"):
        operation = schema["paths"][f"/critical-data-elements/{{identity}}/{action}"][
            "post"
        ]
        assert {"403", "404", "409", "412", "428", "422"} <= operation[
            "responses"
        ].keys()
    assert "/business-terms/{term_id}/critical-data-elements" in schema["paths"]


def test_visual_fixture_entrypoints_register_cde_before_service_loaders() -> None:
    # A fresh interpreter catches registration-order failures hidden by pytest's application bootstrap.
    import subprocess
    import sys

    code = """
from sqlalchemy.engine import Engine
def reject_connection(*args, **kwargs):
    raise AssertionError("Importing fixtures must not connect to a database")
Engine.connect = reject_connection
import scripts.prepare_tags_ui
import scripts.prepare_comments_ui
"""
    subprocess.run(
        [sys.executable, "-c", code], check=True, capture_output=True, timeout=30
    )
