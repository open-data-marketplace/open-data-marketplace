"""Bounded quality/issue seams and scripted investigation contract regressions."""

import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy.dialects import postgresql

from app.authorization.principal import AgentPrincipal
from app.data_issues.schemas import SubjectRead
from app.data_quality.model import DataQualityResultOutcome
from app.data_quality.schemas import DataQualityCheckRead, DataQualityResultRead
from app.external_agents.permissions import SUPPORTED_PERMISSIONS, granted_tool_names
from app.mcp import data_quality_insights as insights
from app.mcp import navigation as nav
from app.mcp import runtime
from app.users.model import User
from tests.mcp.test_mcp_contract_audit import call
from tests.mcp.test_mcp_contract_audit import mcp_client as mcp_client
from tests.mcp.test_mcp_relationship_contracts import product_world as product_world


def reader():
    # Catalogue authorization never grants issue participation by implication.
    return User(id=7, role="guest", is_disabled=False)


def agent(*permissions):
    # Independent agents retain their own identity and exact Asset scope.
    return AgentPrincipal(9, 10, "Reader", 1, "reader", frozenset(permissions))


def result(identity=40, *, outcome: DataQualityResultOutcome = "fail", old=False):
    # Historical failure remains a fact even when it cannot establish current quality.
    return DataQualityResultRead(
        id=identity,
        check_id=20,
        execution_id=30,
        outcome=outcome,
        record_status="archived" if old else "current",
        measured_value=Decimal("23"),
        measured_value_json=None,
        threshold_json={"minimum": 90},
        message="Measured fact",
        executed_at=datetime.now(UTC) - timedelta(days=100 if old else 0),
        created_at=datetime.now(UTC),
        execution_status="completed",
    )


def check(**changes):
    # The deliberately misleading name must never become a pass/fail classifier.
    values = dict(
        id=20,
        asset_id=10,
        name="always passes",
        description=None,
        check_type=None,
        provider="local",
        external_instance=None,
        external_check_id=None,
        external_url=None,
        definition="at least 90",
        severity="critical",
        weight=Decimal("1"),
        status="active",
        freshness_interval_hours=24,
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
        latest_result=result(),
        current_outcome="fail",
    )
    return DataQualityCheckRead.model_validate(values | changes)


def issue(identity=50, subjects=None):
    # The checked service owns all omitted lifecycle fields; adapters expose a compact subset.
    return SimpleNamespace(
        id=identity,
        reference=f"ISS-{identity}",
        title="Synthetic issue",
        status="IN_PROGRESS",
        severity="critical",
        data_domain=SimpleNamespace(id=2),
        version=3,
        updated_at=datetime.now(UTC),
        description="Recorded concern",
        business_impact="Potential interruption",
        root_cause=None,
        resolution_summary=None,
        subjects=subjects or [],
    )


@pytest.mark.parametrize("count", [0, 1, 2, 3])
def test_check_page_boundaries_and_stopping(monkeypatch, count):
    # 0/N−1/N/N+1 verifies that a capped first page never claims complete coverage.
    db = MagicMock()
    db.scalar.return_value = 10
    all_rows = [check(id=20 + i) for i in range(count)]

    def listing(_db, **kwargs):
        assert kwargs["asset_id"] == 10
        return SimpleNamespace(
            items=all_rows[kwargs["offset"] : kwargs["offset"] + kwargs["limit"]],
            total=count,
        )

    monkeypatch.setattr(nav.quality, "list_checks", listing)
    first = nav.list_checks(
        db, reader(), nav.QualityChecksInput(data_asset_id=10, limit=2)
    )
    assert first.has_more == (count > 2)
    assert first.complete == (count <= 2)
    assert first.total == count
    if first.has_more:
        assert first.next_offset is not None
        second = nav.list_checks(
            db,
            reader(),
            nav.QualityChecksInput(data_asset_id=10, offset=first.next_offset, limit=2),
        )
        assert not second.has_more and second.next_offset is None
        assert {r.id for r in first.items}.isdisjoint(r.id for r in second.items)
    assert first.evidence.source_tool == "data_quality_list_checks"
    assert first.evidence.durable_receipt is False


def test_asset_to_check_history_preserves_values_and_execution_isolation(monkeypatch):
    # Workflow A's dependent IDs come from real typed outputs, never guessed names.
    db = MagicMock()
    db.scalar.return_value = 10
    monkeypatch.setattr(
        nav.quality,
        "list_checks",
        lambda *_a, **_k: SimpleNamespace(items=[check()], total=1),
    )
    checks = nav.list_checks(
        db, reader(), nav.QualityChecksInput(data_asset_id=10, latest_outcome="fail")
    )
    monkeypatch.setattr(nav.quality, "read_check", lambda *_: check())
    db.scalar.side_effect = [10, "fail"]
    history = MagicMock(return_value=([result(old=True)], 1))
    monkeypatch.setattr(nav.quality, "list_check_results", history)
    db.execute.return_value = [
        SimpleNamespace(
            _mapping=dict(
                id=30,
                execution_status="completed",
                started_at=datetime.now(UTC),
                completed_at=datetime.now(UTC),
            )
        )
    ]
    page = nav.check_history(
        db, reader(), nav.QualityHistoryInput(data_quality_check_id=checks.items[0].id)
    )
    assert page.check.current_outcome == "fail"
    assert page.items[0].outcome == "fail" and page.items[0].measured_value == 23
    assert page.items[0].threshold_json == {"minimum": 90}
    assert page.items[0].record_status == "archived"
    assert page.executions[0].id == page.items[0].execution_id
    assert not hasattr(page.executions[0], "results")
    assert {ref.source_reference for ref in page.evidence.references} == {
        "data_asset:10",
        "data_quality_check:20",
        "data_quality_result:40",
        "data_quality_execution:30",
    }
    sql = str(
        db.execute.call_args.args[0].compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert "data_quality_execution.id IN (30)" in sql
    assert "error_message" not in sql


@pytest.mark.parametrize("outcome", ["not_evaluated", "error", "warn", "pass"])
def test_current_state_uses_shared_classifier_not_check_name(monkeypatch, outcome):
    # Staleness/failed execution remain authoritative classifier decisions.
    db = MagicMock()
    db.scalar.side_effect = [10, outcome]
    monkeypatch.setattr(nav.quality, "read_check", lambda *_: check())
    value = nav._check(db, reader(), 20)
    assert value.current_outcome == outcome
    sql = str(
        db.scalar.call_args.args[0].compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert "make_interval" in sql and "execution_status" in sql


def test_missing_asset_stops_before_check_lookup(monkeypatch):
    # Absence must not become a successful empty quality collection.
    db = MagicMock()
    db.scalar.return_value = None
    read = MagicMock()
    monkeypatch.setattr(nav.quality, "list_checks", read)
    with pytest.raises(HTTPException, match="404"):
        nav.list_checks(db, reader(), nav.QualityChecksInput(data_asset_id=10))
    read.assert_not_called()


def test_external_agent_cross_domain_is_denied_before_quality_query(monkeypatch):
    # A linked Asset does not inherit authorization from a visible Product.
    db = MagicMock()
    db.scalar.return_value = None
    read = MagicMock()
    monkeypatch.setattr(nav.quality, "list_checks", read)
    with pytest.raises(HTTPException) as error:
        nav.list_checks(
            db,
            agent("data_quality_list_checks"),
            nav.QualityChecksInput(data_asset_id=10),
        )
    assert error.value.status_code == 404
    read.assert_not_called()


def test_quality_payload_omission_is_explicit(monkeypatch):
    # Large provider text/JSON cannot silently replace authoritative values.
    db = MagicMock()
    db.scalar.return_value = 10
    large = check(definition="x" * 13000, latest_result=None)
    monkeypatch.setattr(
        nav.quality,
        "list_checks",
        lambda *_a, **_k: SimpleNamespace(items=[large], total=1),
    )
    page = nav.list_checks(db, reader(), nav.QualityChecksInput(data_asset_id=10))
    assert page.items[0].definition is None
    assert page.omitted_fields == ["items[0].definition"]
    assert page.content_complete is False


def test_issue_search_filters_multiple_matches_and_typed_detail(monkeypatch):
    # Workflow D discovers multiple authorized matches before selecting a linked Product.
    listing = MagicMock(
        return_value=SimpleNamespace(
            items=[SimpleNamespace(id=50), SimpleNamespace(id=51)], total=3
        )
    )
    monkeypatch.setattr(nav.issues, "list_issues", listing)
    subjects = [
        SubjectRead(
            id=2,
            role="AFFECTED",
            subject_type="data_product",
            subject_id=1,
            name="Product",
        ),
        SubjectRead(
            id=1, role="PRIMARY", subject_type="asset", subject_id=10, name="Asset"
        ),
    ]
    detail = MagicMock(
        side_effect=lambda _db, _actor, identity: issue(identity, subjects)
    )
    monkeypatch.setattr(nav.issues, "read_issue", detail)
    args = nav.IssueSearchInput(
        query="claims",
        severity="critical",
        data_domain_id=2,
        status="IN_PROGRESS",
        subject_type="data_product",
        subject_id=1,
        limit=2,
    )
    found = nav.search_issues(MagicMock(), reader(), args)
    assert [r.id for r in found.items] == [50, 51] and found.has_more
    filters = listing.call_args.args[2]
    assert (
        filters.data_domain_id == 2
        and filters.subject_id == 1
        and filters.severity == "critical"
    )
    page = nav.get_issue(
        MagicMock(),
        reader(),
        nav.IssueGetInput(data_issue_id=found.items[0].id, limit=1),
    )
    assert page.subjects[0].entity_type == "asset" and page.subjects[0].entity_id == 10
    assert page.has_more and page.total == 2
    assert page.next_offset is not None
    next_page = nav.get_issue(
        MagicMock(),
        reader(),
        nav.IssueGetInput(data_issue_id=50, offset=page.next_offset, limit=1),
    )
    assert next_page.subjects[0].entity_type == "data_product"
    assert not next_page.has_more and next_page.next_offset is None
    assert page.evidence.references[0].source_reference == "data_issue:50"
    assert page.issue.version == 3 and page.issue.data_domain_id == 2


@pytest.mark.parametrize(
    "operation,input_value",
    [
        (nav.search_issues, nav.IssueSearchInput()),
        (nav.get_issue, nav.IssueGetInput(data_issue_id=50)),
    ],
)
def test_issue_external_agents_are_not_impersonated(
    operation, input_value, monkeypatch
):
    # Until a real independent-agent issue policy exists, deny rather than borrow a User.
    read = MagicMock()
    monkeypatch.setattr(nav.issues, "read_issue", read)
    with pytest.raises(HTTPException) as error:
        operation(MagicMock(), agent("data_issue_get"), input_value)
    assert error.value.status_code == 403
    read.assert_not_called()
    assert "data_issue_get" not in SUPPORTED_PERMISSIONS


@pytest.mark.parametrize("status", [403, 404, 409, 503])
def test_issue_detail_and_search_fail_closed_when_recheck_fails(monkeypatch, status):
    # Private subjects, revoked roles, changed snapshots and transient failures emit no partial claims.
    monkeypatch.setattr(
        nav.issues,
        "list_issues",
        lambda *_: SimpleNamespace(items=[SimpleNamespace(id=50)], total=1),
    )

    def fail(*_):
        raise HTTPException(status, "Sensitive private diagnostic")

    monkeypatch.setattr(nav.issues, "read_issue", fail)
    with pytest.raises(HTTPException):
        nav.search_issues(MagicMock(), reader(), nav.IssueSearchInput())
    with pytest.raises(HTTPException):
        nav.get_issue(MagicMock(), reader(), nav.IssueGetInput(data_issue_id=50))


@pytest.mark.parametrize(
    "model,values",
    [
        (nav.QualityChecksInput, {"data_asset_id": 10}),
        (nav.QualityHistoryInput, {"data_quality_check_id": 20}),
        (nav.IssueSearchInput, {}),
        (nav.IssueGetInput, {"data_issue_id": 50}),
    ],
)
def test_navigation_inputs_are_bounded_and_closed(model, values):
    # Advertised validation rejects excessive expansion and caller-supplied authority.
    assert model.model_json_schema()["additionalProperties"] is False
    for extra in ({"limit": 51}, {"offset": -1}, {"actor_id": "secret"}):
        with pytest.raises(ValidationError):
            model.model_validate(values | extra)


def test_subject_identity_requires_type():
    # Bare IDs must never be interpreted as a broad issue search.
    with pytest.raises(ValidationError):
        nav.IssueSearchInput(subject_id=1)


@pytest.mark.parametrize(
    "name,value",
    [
        ("data_quality_list_checks", {"data_asset_id": 10}),
        ("data_quality_get_check_history", {"data_quality_check_id": 20}),
        ("data_issue_search", {}),
        ("data_issue_get", {"data_issue_id": 50}),
    ],
)
def test_navigation_transport_has_structured_schema_and_sanitized_failures(
    mcp_client, monkeypatch, name, value
):
    # Tool failures stop safely without exposing protected identifiers or diagnostics.
    async def invoke(_name, _request, operation, *_args, **_kwargs):
        def fail(*_):
            raise HTTPException(404, "protected issue 99999")

        monkeypatch.setattr(nav.issues, "read_issue", fail)
        monkeypatch.setattr(nav.issues, "list_issues", fail)
        monkeypatch.setattr(nav, "_asset", fail)
        monkeypatch.setattr(nav.quality, "read_check", fail)
        try:
            return operation(MagicMock(), reader())
        except HTTPException as error:
            from fastmcp.exceptions import ToolError

            raise ToolError(runtime._safe_error(error, name)) from None

    monkeypatch.setattr(runtime, "_execute", invoke)
    result = call(mcp_client, name, value)
    assert result["isError"]
    assert "99999" not in str(result) and "not found or is not visible" in str(result)


def test_individual_quality_grants_and_issue_visibility():
    # Registry exposure does not make a tool callable to an independent agent.
    value = agent("data_quality_list_checks")
    assert granted_tool_names(value) == frozenset({"data_quality_list_checks"})
    assert "data_quality_get_check_history" in SUPPORTED_PERMISSIONS
    assert "data_issue_search" not in SUPPORTED_PERMISSIONS


def test_exact_product_aggregate_filter_is_sql_not_post_page():
    # Narrowing happens before count/evaluation and intersects accountable domain filters.
    db = MagicMock()
    db.scalars.return_value = []
    insights._products(db, data_domain_id=2, data_product_id=8)
    sql = str(
        db.scalars.call_args.args[0].compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert "data_product.id = 8" in sql and "data_product.domain_id = 2" in sql
    for model in (
        insights.ProductsWithLowQualityInput,
        insights.ProductsWithoutCoverageInput,
        insights.UseCasesAtQualityRiskInput,
    ):
        assert model(data_product_id=8).data_product_id == 8
        assert model().data_product_id is None


@pytest.mark.parametrize(
    "name",
    [
        "data_quality_list_checks",
        "data_quality_get_check_history",
        "data_issue_search",
        "data_issue_get",
    ],
)
def test_descriptions_explain_contract_and_stopping(name):
    # Runtime discovery must expose all new capabilities with explicit composition guidance.
    tool = asyncio.run(runtime.mcp.get_tools())[name]
    assert tool.description is not None and tool.annotations is not None
    for section in (
        "PURPOSE:",
        "WHEN TO USE:",
        "INPUTS:",
        "OUTPUTS:",
        "WORKS WITH:",
        "LIMITATIONS:",
    ):
        assert section in tool.description
    assert tool.annotations.read_only_hint is True
    assert tool.output_schema is not None


def test_workflow_product_assets_quality_and_consumers(product_world, monkeypatch):
    # A/C share actual Product response identities; configured checks establish no invented impact.
    from tests.mcp.test_mcp_relationship_contracts import populate, read_product

    populate(product_world, 1)
    product = read_product()
    assert (
        product.linked_data_assets_meta is not None
        and product.linked_use_cases_meta is not None
    )
    assert product.linked_data_assets_meta.complete
    asset_id = product.linked_data_assets[0].id
    db = MagicMock()
    db.scalar.return_value = asset_id
    quality_check = check(asset_id=asset_id)
    monkeypatch.setattr(
        nav.quality,
        "list_checks",
        lambda *_a, **_k: SimpleNamespace(items=[quality_check], total=1),
    )
    page = nav.list_checks(
        db,
        reader(),
        nav.QualityChecksInput(data_asset_id=asset_id, latest_outcome="fail"),
    )
    assert page.items[0].asset_id == product.linked_data_assets[0].id
    assert product.linked_use_cases[0].entity_type == "use_case"
    assert page.evidence.references[0].entity_id == asset_id
    assert not page.has_more and not product.linked_use_cases_meta.has_more


def test_workflow_cde_term_explicit_asset_quality(monkeypatch):
    # B composes actual typed 1C contracts; Product-derived links are never substituted.
    from app.business_terms.asset_mapping_service import MappedAssetReference
    from app.mcp.schemas import CriticalDataElementSearchItem

    cde = CriticalDataElementSearchItem.model_validate(
        dict(
            id=1,
            entity_type="critical_data_element",
            name="CDE",
            url="#critical-data-elements/1",
            scope="DOMAIN",
            domain_id=1,
            domain_name="Claims",
            justification="Important",
            owner={"user_id": 7, "display_name": "Owner"},
            updated_at=datetime.now(UTC),
            business_term_id=101,
            business_term_name="Same",
            status="APPROVED",
            criticality="HIGH",
        )
    )
    mapped = MappedAssetReference(
        asset_id=10, name="Explicit Asset", status="active", has_active_check=True
    )
    assert cde.business_term_id == 101
    db = MagicMock()
    db.scalar.return_value = 10
    monkeypatch.setattr(
        nav.quality,
        "list_checks",
        lambda *_a, **_k: SimpleNamespace(items=[check()], total=1),
    )
    configured = nav.list_checks(
        db, reader(), nav.QualityChecksInput(data_asset_id=mapped.asset_id)
    )
    assert mapped.has_active_check and configured.items[0].status == "active"
    assert configured.items[0].current_outcome == "fail"
    assert not configured.has_more
    # Coverage and observed failure remain separate facts, with source identity retained.
    assert configured.evidence.references[0].entity_id == mapped.asset_id


@pytest.mark.parametrize(
    "name,values",
    [
        ("data_quality_list_checks", {"data_asset_id": 10}),
        ("data_quality_get_check_history", {"data_quality_check_id": 20}),
        ("data_issue_search", {}),
        ("data_issue_get", {"data_issue_id": 50}),
    ],
)
def test_navigation_transport_success_preserves_structured_provenance(
    mcp_client, monkeypatch, name, values
):
    # Serialize real adapter results through FastMCP, retaining schemas and source identities.
    from jsonschema import Draft202012Validator

    db = MagicMock()
    db.scalar.return_value = 10
    db.execute.return_value = []
    monkeypatch.setattr(
        nav.quality,
        "list_checks",
        lambda *_a, **_k: SimpleNamespace(items=[check()], total=1),
    )
    monkeypatch.setattr(nav, "_check", lambda *_: check())
    monkeypatch.setattr(nav.quality, "list_check_results", lambda *_a, **_k: ([], 0))
    monkeypatch.setattr(
        nav.issues,
        "list_issues",
        lambda *_: SimpleNamespace(items=[SimpleNamespace(id=50)], total=1),
    )
    monkeypatch.setattr(nav.issues, "read_issue", lambda *_: issue())

    async def invoke(_name, _request, operation, **_kwargs):
        return operation(db, reader())

    monkeypatch.setattr(runtime, "_execute", invoke)
    response = call(mcp_client, name, values)
    assert not response["isError"]
    value = response["structuredContent"]
    assert value["evidence"]["source_tool"] == name
    assert value["evidence"]["observed_at"].endswith("Z")
    assert value["evidence"]["durable_receipt"] is False
    assert value["next_offset"] is None
    tool = asyncio.run(runtime.mcp.get_tools())[name]
    assert tool.output_schema is not None
    Draft202012Validator(tool.output_schema).validate(value)


def test_inconsistent_empty_page_never_emits_repeating_continuation():
    # A backend inconsistency must stop the path rather than trap the agent on one offset.
    with pytest.raises(HTTPException) as error:
        nav._page("data_issue_search", nav.IssueSearchInput(), 5, 0, [])
    assert error.value.status_code == 409


@pytest.mark.parametrize(
    "status,code,retryable",
    [
        (401, "authentication_required", False),
        (403, "not_found_or_forbidden", False),
        (404, "not_found_or_forbidden", False),
        (422, "invalid_input", False),
        (409, "changed", False),
        (410, "expired", False),
        (504, "timeout", True),
        (503, "unavailable", True),
    ],
)
def test_navigation_errors_are_typed_sanitized_and_do_not_retry_denials(
    status, code, retryable
):
    # Domain errors retain machine-readable outcomes without disclosing protected diagnostics.
    import json

    payload = json.loads(
        runtime._safe_error(
            HTTPException(status, "Sensitive issue 99999"), "data_issue_get"
        )
    )
    checked = nav.NavigationError.model_validate(payload)
    assert checked.code == code and checked.retryable == retryable
    assert "99999" not in str(payload)
