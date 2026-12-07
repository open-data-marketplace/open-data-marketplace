"""Typed MCP/native registration, safe errors and SDK evidence grounding without a provider."""

import asyncio
import json
from datetime import UTC, datetime
from unittest.mock import AsyncMock

import pytest
from agents import RunConfig, Runner
from fastapi import HTTPException
from pydantic import ValidationError

from app.agent import read_tools, service, tools
from app.authorization.principal import AgentPrincipal
from app.data_quality import scoring
from app.data_quality.schemas import DataQualityAssetAggregate, DataQualityScoreSummary
from app.external_agents.permissions import granted_tool_names, require_tool
from app.investigations import composition, orchestration
from app.mcp import asset_quality
from app.mcp.asset_quality import AssetQualityInput
from app.mcp.tools import mcp
from app.users.model import User
from tests.data_management_maturity.test_maturity_assistant import NativeScriptedModel
from tests.investigations.test_unified_native_reads import native as native
from tests.mcp.test_mcp_contract_audit import call
from tests.mcp.test_mcp_contract_audit import mcp_client as mcp_client


def empty_evidence(asset_id=10):
    # Use the real backend no-data contract rather than inventing a successful zero score.
    now = datetime.now(UTC)
    summary = DataQualityScoreSummary.model_validate(
        scoring.calculate_asset_quality([], {}, now.replace(tzinfo=None))
    )
    empty = {"items": [], "total": 0, "complete": True}
    return asset_quality.AssetQualityEvidence.model_validate(
        dict(
            asset=dict(
                id=asset_id,
                name="Checked Asset",
                asset_type_id=1,
                asset_type_name="Table",
                source_system_id=None,
                source_system_name=None,
                data_domain_id=None,
                data_domain_name=None,
                description=None,
                status="active",
                parents=empty,
                products=empty,
            ),
            quality=DataQualityAssetAggregate(
                **summary.model_dump(),
                asset_id=asset_id,
                aggregation_type="direct",
                direct=summary,
                descendant_assets=0,
                contributing_assets=0,
                contributing_descendant_assets=0,
                assets=[],
                offset=0,
                limit=5,
            ),
            monitored=False,
            has_active_configuration=False,
            ever_observed=False,
            status_reason="no_eligible_evidence",
            policy=dict(
                policy_version=scoring.POLICY_VERSION,
                outcome_scores=scoring.OUTCOME_SCORES,
                minimum_evidence_coverage=scoring.MINIMUM_COVERAGE,
                default_freshness_hours=scoring.DEFAULT_FRESHNESS_HOURS,
                definition="Authoritative scorer",
            ),
            coverage=None,
            checks=empty,
            history=dict(availability="available", period_days=30, results=empty),
            business_terms=empty,
            critical_data_elements=empty,
            cde_coverage_definition={
                "metric_id": "cde.configured_quality_coverage_pct",
                "definition_version": "1.0.0",
            },
            issues=empty,
            complete=True,
            content_complete=True,
            omitted_fields=[],
            limitations=[],
            evidence=dict(
                source_tool="data_quality_get_asset",
                arguments=AssetQualityInput(asset_id=asset_id, limit=5).model_dump(),
                observed_at=now,
                references=[
                    dict(
                        entity_type="data_asset",
                        entity_id=asset_id,
                        source_reference=f"data_asset:{asset_id}",
                    )
                ],
            ),
        )
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"asset_id": 0},
        {"asset_id": "Customer"},
        {"history_days": 0},
        {"history_days": 91},
        {"limit": 51},
        {"offset": -1},
        {"assignee_id": 7},
        {"execute": True},
    ],
)
def test_input_contract_rejects_invalid_or_mutating_arguments(changes):
    with pytest.raises(ValidationError):
        AssetQualityInput.model_validate({"asset_id": 10, **changes})


def test_registered_read_only_contract_and_default_deny():
    # Adding a read capability never auto-grants it to existing independent Agents.
    registry = asyncio.run(mcp.get_tools())
    tool = registry["data_quality_get_asset"]
    assert tool.annotations is not None and tool.description is not None
    assert tool.annotations.read_only_hint and not tool.annotations.destructive_hint
    assert tool.parameters["properties"]["input"]["additionalProperties"] is False
    assert tool.output_schema is not None
    actor = AgentPrincipal(1, 2, "Reader", 3, "reader", frozenset())
    assert tool.name not in granted_tool_names(actor)
    with pytest.raises(HTTPException):
        require_tool(actor, tool.name, None)
    allowed = AgentPrincipal(1, 2, "Reader", 3, "reader", frozenset({tool.name}))
    require_tool(allowed, tool.name, None)
    assert tool.name in granted_tool_names(allowed)
    assert tool.name in {t.name for t in tools.tool_registry()}
    assert "author_user_id" not in json.dumps(tool.parameters)
    for section in (
        "PURPOSE",
        "WHEN TO USE",
        "INPUTS",
        "OUTPUTS",
        "WORKS WITH",
        "WORKFLOW GUIDANCE",
        "LIMITATIONS",
    ):
        assert section + ":" in tool.description


def test_transport_exposes_structured_output_and_safe_validation(
    mcp_client, monkeypatch, caplog
):
    from app.mcp import runtime

    expected = empty_evidence()
    execute = AsyncMock(return_value=expected)
    monkeypatch.setattr(runtime, "_execute", execute)
    result = call(mcp_client, "data_quality_get_asset", {"asset_id": 10})
    assert result["structuredContent"]["quality"]["score"] is None
    assert result["structuredContent"]["asset"]["id"] == 10
    assert execute.call_args.args[0] == "data_quality_get_asset"
    invalid = call(
        mcp_client, "data_quality_get_asset", {"asset_id": "SECRET-IDENTIFIER"}
    )
    assert "SECRET-IDENTIFIER" not in json.dumps(invalid)
    assert "SECRET-IDENTIFIER" not in caplog.text
    assert "invalid_input" in json.dumps(invalid)


def test_native_sdk_uses_shared_reader_and_citable_receipt(native, monkeypatch):
    ctx, calls = native
    observed = []

    def read(_db, user, data):
        # Verify trusted identity and exact selectors, without imposing the analytical root domain on Asset evidence.
        observed.append((user.id, data))
        return empty_evidence(data.asset_id)

    def capture_result(kind, conversation, owner, name, selectors):
        # The SDK adapter consumes one checked observation paired with its original receipt.
        value = read(
            None,
            User(id=owner),
            AssetQualityInput.model_validate(selectors.model_dump(exclude_none=True)),
        )
        reference = read_tools.composition.capture_navigation(
            kind, conversation, owner, name, selectors
        )
        return value, reference

    monkeypatch.setattr(
        read_tools.composition, "capture_navigation_result", capture_result
    )

    async def run():
        model = NativeScriptedModel(
            [
                ("data_quality_get_asset", {"input": {"asset_id": 10}}),
                (
                    "answer",
                    "Quality is unavailable; no active checks are configured [data_asset:10].",
                ),
            ]
        )
        selected = [
            t for t in tools.tool_registry() if t.name == "data_quality_get_asset"
        ]
        agent = orchestration.coordinator(
            context_type=tools.AgentContext,
            name="Asset evidence regression",
            instructions="Use checked evidence and citations",
            model=model,
            tools=selected,
            settings=ctx.settings,
        )
        result = await Runner.run(
            agent,
            "Inspect Asset 10",
            context=ctx,
            max_turns=4,
            run_config=RunConfig(tracing_disabled=True),
        )
        assert service.validate_answer(result.final_output, ctx)
        assert ctx.execution.charged_calls == 1 and list(ctx.sources) == [
            "data_asset:10"
        ]

    asyncio.run(run())
    assert observed[0][0] == 7 and observed[0][1].asset_id == 10
    assert calls[0][0] == "data_quality_get_asset" and calls[0][1].asset_id == 10
    assert len(
        ctx.new_evidence_refs
    ) == 1 and ctx.investigation.explicit_scope.domain_ids == [1]


def test_replay_detects_changed_evidence_and_uses_same_checked_reader(monkeypatch):
    from unittest.mock import MagicMock

    value = empty_evidence()
    reader = MagicMock(return_value=value)
    monkeypatch.setattr(asset_quality, "read_asset_quality", reader)
    selectors = composition.Selectors(
        asset_id=10, history_days=30, include_issues=False
    )
    assert (
        composition._navigation_read(
            MagicMock(), MagicMock(), "data_quality_get_asset", selectors
        )
        is value
    )
    assert reader.call_args.args[2].include_issues is False
    # Replay ignores only observation time; changes in score/configuration/visibility invalidate disclosure.
    digest = composition._digest(value)
    value.evidence.observed_at = datetime.now(UTC)
    assert composition._digest(value) == digest
    value.has_active_configuration = True
    assert composition._digest(value) != digest
