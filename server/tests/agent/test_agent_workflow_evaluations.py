"""A–J: actual SDK + registered adapters, scripted provider and synthetic observations.

This test-only MCP bridge is not a native assistant integration or a live planning benchmark.
"""

import asyncio
import json
import os
from dataclasses import asdict
from pathlib import Path
from time import perf_counter
from types import SimpleNamespace
from typing import get_type_hints

import pytest
from agents import FunctionTool, ModelResponse, RunConfig, Runner
from agents.usage import Usage
from fastapi import HTTPException
from pydantic import TypeAdapter
from starlette.requests import Request

from app.agent import execution
from app.agent.settings import AgentSettings
from app.data_management_maturity.metric_catalogue import BY_ID
from app.investigations.contracts import InvestigationContext
from app.investigations.orchestration import coordinator
from app.mcp import catalog, runtime
from app.mcp.tools import mcp
from tests.agent_fakes import ScriptedModel
from tests.agent_workflow_fixtures import observations, shared

REGISTRY = asyncio.run(mcp.get_tools())
CATALOG = {entry.name: entry for entry in catalog.build_catalog(REGISTRY)}
OWNER_KPI = "data_assets_without_effective_data_owner"
ROWS: list[dict] = []


def chain(outputs, producer, field, consumer, parameter):
    # Dependent arguments come from real typed catalog edges, not guessed identifiers.
    edge = next(
        e
        for e in CATALOG[producer].downstream
        if e.output_field == field
        and e.consumer == consumer
        and e.input_field == parameter
    )
    return catalog.argument_fragments(edge, outputs[producer])[0]


def plan(case):
    # The oracle path is prescribed; SDK intermediate outputs still determine each dependent argument.
    checks = (
        "data_quality_list_checks",
        lambda o: chain(
            o,
            "data_product_get",
            "linked_data_assets[].id",
            "data_quality_list_checks",
            "data_asset_id",
        ),
    )
    history = (
        "data_quality_get_check_history",
        lambda o: chain(
            o,
            "data_quality_list_checks",
            "items[].id",
            "data_quality_get_check_history",
            "data_quality_check_id",
        ),
    )
    known = ("data_product_get", lambda _: {"data_product_id": 42})
    records = (
        "data_management_list_maturity_records",
        lambda _: {"kpi_key": OWNER_KPI, "domain_ids": [1]},
    )

    # KPI-conditioned anonymous entity_id is not inferred from a matching integer.
    # The current catalog omits this conditional edge; validate the specific KPI and record type.
    def ownership_explanation(o):
        record = o["data_management_list_maturity_records"]["records"][0]
        assert record["entity_type"] == "data_asset"
        assert (
            o["data_management_list_maturity_records"]["definition"]["key"] == OWNER_KPI
        )
        return {"entity_id": record["id"], "kpi_key": OWNER_KPI}

    explain = ("data_management_analyze_maturity_record", ownership_explanation)
    return {
        "A": [
            ("data_product_list_low_quality", lambda _: {"data_domain_id": 1}),
            (
                "data_product_get",
                lambda o: chain(
                    o,
                    "data_product_list_low_quality",
                    "items[].entity_id",
                    "data_product_get",
                    "data_product_id",
                ),
            ),
            checks,
            history,
        ],
        "B": [
            (
                "cde_search",
                lambda _: {"query": "Claims", "statuses": ["APPROVED"]},
            ),
            (
                "business_term_get",
                lambda o: {
                    **chain(
                        o,
                        "cde_search",
                        "items[].business_term_id",
                        "business_term_get",
                        "business_term_id",
                    ),
                    "include_mapped_assets": True,
                },
            ),
            (
                "data_quality_list_checks",
                lambda o: chain(
                    o,
                    "business_term_get",
                    "mapped_assets[].asset_id",
                    "data_quality_list_checks",
                    "data_asset_id",
                ),
            ),
            (
                "data_management_get_metric",
                lambda o: {
                    "metric_id": "cde.configured_quality_coverage_pct",
                    "domain_ids": [o["cde_search"]["items"][0]["domain_id"]],
                },
            ),
        ],
        "C": [
            known,
            checks,
            (
                "use_case_get",
                lambda o: chain(
                    o,
                    "data_product_get",
                    "linked_use_cases[].id",
                    "use_case_get",
                    "use_case_id",
                ),
            ),
        ],
        "D": [
            (
                "data_issue_search",
                lambda _: {"severity": "critical", "data_domain_id": 1},
            ),
            (
                "data_issue_get",
                lambda o: chain(
                    o,
                    "data_issue_search",
                    "items[].id",
                    "data_issue_get",
                    "data_issue_id",
                ),
            ),
            (
                "data_product_get",
                lambda o: chain(
                    o,
                    "data_issue_get",
                    "subjects[].entity_id",
                    "data_product_get",
                    "data_product_id",
                ),
            ),
        ],
        "E": [records, explain],
        "F": [
            (
                "data_management_get_maturity",
                lambda _: {"domain_ids": [1], "kpi_keys": [OWNER_KPI]},
            ),
            records,
            explain,
        ],
        "G": [
            ("data_product_search", lambda _: {"query": "Customer"}),
            (
                "data_management_get_metric",
                lambda o: {
                    "metric_id": "cde.configured_quality_coverage_pct",
                    "domain_ids": [o["data_product_search"]["items"][0]["domain_id"]],
                },
            ),
            (
                "data_management_get_metric",
                lambda o: {
                    "metric_id": "cde.configured_quality_coverage_pct",
                    "domain_ids": [o["data_product_search"]["items"][1]["domain_id"]],
                },
            ),
        ],
        "H": [("data_product_search", lambda _: {"query": "Customer"})],
        "I": [known, checks],
        "J": [known, checks, checks, history],
    }[case]


def conclusion(case, outputs):
    # Claims cite real observations and preserve limitations; labels do not establish failure or loss.
    if case in {"A", "J"}:
        item = outputs["data_quality_get_check_history"]["items"][0]
        return {
            "facts": {
                "outcome": item["outcome"],
                "actual": item["measured_value"],
                "minimum": item["threshold_json"]["minimum"],
            },
            "source": "data_quality_get_check_history",
            "complete": case != "J",
            "limitation": "Only the returned page is established."
            if case == "J"
            else None,
        }
    if case in {"B", "G"}:
        # A numerically identical Product-derived metric is still the wrong business measurement.
        expected = BY_ID["cde.configured_quality_coverage_pct"]
        for value in outputs["metric_results"]:
            assert value["metric_id"] == expected.metric_id
            assert value["definition_version"] == expected.definition_version
            assert (
                value["definition"]["relationship_path"] == expected.relationship_path
            )
        return {
            "facts": [
                [v["numerator"], v["denominator"], v["percentage"]]
                for v in outputs["metric_results"]
            ],
            "source": "data_management_get_metric",
            "basis": "explicit_business_term_asset_mapping",
            "complete": all(
                v["completeness"] == "complete" for v in outputs["metric_results"]
            ),
        }
    if case == "C":
        return {
            "facts": {
                "use_case_id": outputs["use_case_get"]["id"],
                "asset_outcome": outputs["data_quality_list_checks"]["items"][0][
                    "current_outcome"
                ],
            },
            "source": "use_case_get",
            "impact": "potential exposure; no quantified loss established",
            "complete": True,
        }
    if case == "D":
        return {
            "facts": {
                "issue_id": outputs["data_issue_get"]["issue"]["id"],
                "status": outputs["data_issue_get"]["issue"]["status"],
            },
            "source": "data_issue_get",
            "complete": True,
        }
    if case in {"E", "F"}:
        value = outputs["data_management_analyze_maturity_record"]["explanation"]
        return {
            "facts": {
                "asset_id": value["entity"]["entity_id"],
                "effective_owner_gap": value["matches_numerator"],
            },
            "source": "data_management_analyze_maturity_record",
            "complete": False,
            "limitation": "Bounded records are not an exhaustive domain explanation.",
        }
    if case == "H":
        return {
            "needs_clarification": True,
            "candidates": [v["id"] for v in outputs["data_product_search"]["items"]],
            "complete": False,
        }
    return {
        "complete": False,
        "limitation": outputs["data_quality_list_checks"]["code"],
    }


class WorkflowModel(ScriptedModel):
    def __init__(self, case):
        # Read the SDK's accumulated outputs rather than supplying identifiers from the fixture oracle.
        super().__init__([])
        self.case, self.path = case, plan(case)
        self.outputs: dict = {"metric_results": []}

    async def get_response(self, *args, **kwargs) -> ModelResponse:
        incoming = args[1] if len(args) > 1 else kwargs["input"]
        calls = {}
        outputs: dict = {"metric_results": []}
        for raw in incoming:
            value = raw.model_dump() if hasattr(raw, "model_dump") else raw
            if value.get("type") == "function_call":
                calls[value["call_id"]] = value["name"]
            elif value.get("type") == "function_call_output":
                name, payload = calls[value["call_id"]], json.loads(value["output"])
                if payload.get("code") == "duplicate_call":
                    continue
                outputs[name] = payload
                if name == "data_management_get_metric":
                    outputs["metric_results"].append(payload)
        self.outputs = outputs
        index = len(self.inputs)
        if index < len(self.path):
            name, arguments = self.path[index]
            self.steps.append((name, {"input": arguments(outputs)}))
        else:
            self.steps.append(("answer", json.dumps(conclusion(self.case, outputs))))
        async for event in super().stream_response(*args, **kwargs):
            if event.type == "response.completed":
                return ModelResponse(
                    output=event.response.output,
                    usage=Usage(),
                    response_id=event.response.id,
                )
        raise AssertionError("Provider did not complete")


@pytest.fixture(scope="module", autouse=True)
def report():
    # Write measured artifacts only for an explicitly selected benchmark command.
    ROWS.clear()
    yield
    if destination := os.environ.get("MARKETPLACE_EVALUATION_REPORT"):
        path = Path(destination)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {
                    "boundary": "scripted provider + SDK + MCP adapters; synthetic observations; not live planning or DB",
                    "scenarios": ROWS,
                },
                indent=2,
            )
            + "\n"
        )


@pytest.mark.parametrize("case", list("ABCDEFGHIJ"))
def test_workflow(case, monkeypatch):
    async def run():
        facts, seen, errors = observations(partial=case == "J"), [], []
        request = Request({"type": "http"})
        settings = AgentSettings(tool_retry_delay_seconds=0)
        state = SimpleNamespace(
            execution=execution.RunExecution(),
            used_characters=0,
            investigation=InvestigationContext(),
            question="Investigate synthetic metadata",
        )

        async def authorize(_state, name):
            # Real policy and revocation are tested separately; this adapter gate uses synthetic grants.
            assert name in REGISTRY
            annotations = REGISTRY[name].annotations
            assert annotations is not None and annotations.read_only_hint
            return {"user": 7, "role": "central_data_steward", "scope": [1]}

        monkeypatch.setattr(execution, "native_authority", authorize)

        async def execute(name, _request, _callback, **_kwargs):
            # Replace only the checked-service transaction boundary; no database side effects occur.
            if case == "I" and name == "data_quality_list_checks":
                raise HTTPException(403, "PRIVATE_SUBJECT_MUST_NOT_APPEAR")
            if case == "J" and name == "data_quality_get_check_history" and not errors:
                errors.append(name)
                raise HTTPException(503, "INTERNAL_DIAGNOSTIC_MUST_NOT_APPEAR")
            return facts[name]

        monkeypatch.setattr(runtime, "_execute", execute)

        def bridge(name, registered):
            # Both schemas come from real registration/type metadata, with no duplicated signatures.
            hints = get_type_hints(registered.fn)

            async def invoke(_ctx, arguments):
                data = hints["input"].model_validate(json.loads(arguments)["input"])
                selectors = data.model_dump(mode="json")
                seen.append((name, selectors))
                if name == "data_management_get_metric":
                    facts[name] = shared(selectors["domain_ids"][0])
                value = await registered.fn(data, request)
                validated = TypeAdapter(hints["return"]).validate_python(
                    value.model_dump(mode="json")
                )
                payload = validated.model_dump_json()
                state.used_characters += len(payload)
                assert state.used_characters <= settings.max_context_characters
                return payload

            return FunctionTool(
                name=name,
                description=registered.description,
                params_json_schema=registered.parameters,
                strict_json_schema=False,
                on_invoke_tool=invoke,
            )

        tools = [
            bridge(n, t)
            for n, t in REGISTRY.items()
            if t.annotations is not None and t.annotations.read_only_hint
        ]
        model = WorkflowModel(case)
        agent = coordinator(
            context_type=SimpleNamespace,
            name="Deterministic MCP regression",
            instructions="Use authorized evidence only.",
            model=model,
            tools=tools,
            settings=settings,
        )
        assert agent.model_settings.parallel_tool_calls is False
        required = {n for n, _ in model.path}
        advertised = {t.name for t in agent.tools}
        assert required <= advertised
        started = perf_counter()
        result = await Runner.run(
            agent,
            "Investigate approved synthetic data",
            context=state,
            max_turns=settings.max_turns,
            run_config=RunConfig(tracing_disabled=True),
        )
        elapsed = (perf_counter() - started) * 1000
        answer = json.loads(result.final_output)
        assert answer == conclusion(case, model.outputs)
        assert (
            "PRIVATE_SUBJECT" not in result.final_output
            and "INTERNAL_DIAGNOSTIC" not in result.final_output
        )
        requested = [step[0] for step in model.steps if step[0] != "answer"]
        assert requested == [name for name, _ in model.path]
        for _name, selectors in seen:
            # Independent oracle identities catch incorrect cross-entity chaining.
            for key, expected in {
                "data_product_id": 42,
                "data_asset_id": 10,
                "data_quality_check_id": 20,
                "business_term_id": 60,
                "use_case_id": 70,
                "data_issue_id": 50,
                "entity_id": 10,
            }.items():
                if key in selectors and selectors[key] is not None:
                    assert selectors[key] == expected
        if case in {"A", "J"}:
            assert answer["facts"] == {"outcome": "fail", "actual": "23", "minimum": 90}
        if case == "B":
            assert (
                answer["facts"] == [[1, 2, "50.0"]]
                and len(model.outputs["cde_search"]["items"]) == 2
            )
        if case == "C":
            assert answer["facts"] == {"use_case_id": 70, "asset_outcome": "fail"}
        if case == "D":
            assert answer["facts"] == {"issue_id": 50, "status": "IN_PROGRESS"}
        if case in {"E", "F"}:
            assert answer["facts"] == {"asset_id": 10, "effective_owner_gap": True}
            assert answer["complete"] is False
        if case == "G":
            assert answer["facts"] == [[1, 2, "50.0"], [3, 4, "75.0"]]
        if case == "H":
            assert answer["needs_clarification"] and len(seen) == 1
        if case == "I":
            assert answer == {"complete": False, "limitation": "not_found_or_forbidden"}
        if case == "J":
            assert state.execution.duplicates == 1 and state.execution.retries == 1
            assert answer["complete"] is False
        for name in (
            "data_quality_list_checks",
            "data_quality_get_check_history",
            "data_issue_get",
        ):
            payload = model.outputs.get(name, {})
            if "evidence" in payload:
                assert (
                    payload["evidence"]["source_tool"] == name
                    and payload["evidence"]["references"]
                )
                assert payload["evidence"]["disclosure_policy"] == "reauthorize_on_read"
        ROWS.append(
            {
                "scenario": case,
                "status": "pass",
                "sdk_calls": len(requested),
                "model_turns": len(model.inputs),
                "expected_path": [name for name, _ in model.path],
                "wrong_ids": 0,
                "unauthorized_disclosures": 0,
                "charged_calls": state.execution.charged_calls,
                "backend_attempts": state.execution.backend_attempts,
                "selection_recall": len(required & advertised) / len(required),
                "script_adherence": 1.0,
                "elapsed_ms": round(elapsed, 3),
                "context_characters": state.used_characters,
                "provider_tokens": result.context_wrapper.usage.total_tokens,
                "measurements": [asdict(v) for v in state.execution.measurements],
            }
        )

    asyncio.run(run())


def test_metric_substitution_and_partial_coverage_grading():
    # Mutation gates reject a wrong measurement even when the counts look plausible.
    observation = shared().model_dump(mode="json")
    wrong = dict(observation, metric_id="data_product.registered_reuse_pct")
    with pytest.raises(AssertionError):
        conclusion("B", {"metric_results": [wrong]})
    partial = dict(observation, completeness="partial")
    assert conclusion("B", {"metric_results": [partial]})["complete"] is False
