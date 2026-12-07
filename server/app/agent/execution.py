"""Bounded reliability around existing SDK tools; no result cache or alternate planner."""

import asyncio
import hashlib
import json
import logging
import re
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from time import perf_counter
from typing import Literal
from uuid import uuid4

from agents import FunctionTool
from fastapi import HTTPException
from pydantic import BaseModel, ValidationError
from sqlalchemy import event
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.authorization import policy
from app.core.database.errors import (
    RETRYABLE_TRANSACTION_STATES,
    disconnected,
    sqlstate,
)
from app.core.database.session import engine
from app.semantic_index.retrieval.errors import Code, RetrievalError
from app.semantic_index.retrieval.schemas import RetrievalContext
from app.users.model import User

logger = logging.getLogger(__name__)


class ToolFailure(BaseModel):
    """Fixed public outcomes never echo source identities, rejected values or internal diagnostics."""

    error: Literal["marketplace_tool_unavailable"] = "marketplace_tool_unavailable"
    code: Literal[
        "invalid_input",
        "not_found_or_forbidden",
        "domain_contribution_disabled",
        "ambiguous_identity",
        "transient_failure",
        "timeout",
        "partial_result",
        "duplicate_call",
        "result_limit",
        "unavailable",
        "mutation_committed",
    ]
    message: str
    retryable: bool = False


class ToolBudgetExceeded(ValueError):
    """A model cannot escape call limits by requesting repeats or a batch in one turn."""


@dataclass
class QueryCount:
    statements: int = 0


_active_queries: ContextVar[QueryCount | None] = ContextVar(
    "agent_tool_queries", default=None
)


def _count_query(_connection, _cursor, _statement, _parameters, _context, _many):
    # Count only statements inside this request's tool execution; never retain SQL or parameters.
    counter = _active_queries.get()
    if counter is not None:
        counter.statements += 1


def install_query_counter() -> None:
    """Context-local counters propagate into the existing drained worker-thread execution."""
    if not event.contains(engine, "before_cursor_execute", _count_query):
        event.listen(engine, "before_cursor_execute", _count_query)


@dataclass
class ToolMeasurement:
    tool: str
    outcome: str
    elapsed_ms: float
    sql_statements: int
    result_bytes: int
    context_characters: int
    attempts: int


@dataclass
class RunExecution:
    """Ephemeral per-run accounting contains neither raw arguments nor cached tool results."""

    charged_calls: int = 0
    requested_calls: int = 0
    backend_attempts: int = 0
    duplicates: int = 0
    retries: int = 0
    measurements: list[ToolMeasurement] = field(default_factory=list)
    seen: dict[str, tuple[float, int]] = field(default_factory=dict)
    salt: str = field(default_factory=lambda: uuid4().hex)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    def reserve(self, maximum: int) -> None:
        # Reserve before awaiting any work, including a duplicate response or retry.
        if self.charged_calls >= maximum:
            raise ToolBudgetExceeded("Agent tool-call limit reached")
        self.charged_calls += 1


def failure(error: Exception) -> ToolFailure:
    """Preserve useful distinctions while deliberately concealing missing versus forbidden identities."""
    if isinstance(error, HTTPException):
        # Native mutations share MCP's durable receipt boundary and must distinguish lost responses from failure.
        detail: object = error.detail
        if isinstance(detail, dict) and detail.get("code") == "mutation_committed":
            return ToolFailure(
                code="mutation_committed",
                message="The mutation committed. Recover the existing result using its original request key; do not create a new intent.",
                retryable=False,
            )
        if (
            error.status_code == 403
            and isinstance(detail, dict)
            and detail.get("code") == "DOMAIN_CONTRIBUTION_DISABLED"
        ):
            # Services establish ordinary authority before this policy denial; explain the restriction without echoing source identities.
            return ToolFailure(
                code="domain_contribution_disabled",
                message="Contributions to this group are disabled for the accountable Data Domain. Existing content remains readable under your normal permissions.",
            )
        if error.status_code in {401, 403, 404}:
            return ToolFailure(
                code="not_found_or_forbidden",
                message="The requested information is unavailable or not visible.",
            )
        if error.status_code == 422:
            return ToolFailure(
                code="invalid_input", message="Check the tool's input contract."
            )
        if error.status_code == 409:
            return ToolFailure(
                code="ambiguous_identity",
                message="Identity or evidence changed; clarify or refresh before proceeding.",
            )
        if error.status_code in {429, 502, 503}:
            return ToolFailure(
                code="transient_failure",
                message="The read is temporarily unavailable.",
                retryable=True,
            )
        if error.status_code in {408, 504}:
            return ToolFailure(
                code="timeout",
                message="The read timed out; narrow or refresh the investigation.",
            )
    if isinstance(error, RetrievalError):
        if error.code == Code.INPUT:
            return ToolFailure(
                code="invalid_input", message="Check the discovery input."
            )
        if error.code == Code.AUTHORIZATION:
            return ToolFailure(
                code="not_found_or_forbidden",
                message="The requested information is unavailable or not visible.",
            )
        if error.code == Code.TIMEOUT:
            return ToolFailure(code="timeout", message="The read timed out.")
        if error.transient:
            return ToolFailure(
                code="transient_failure",
                message="Discovery is temporarily unavailable.",
                retryable=True,
            )
    if isinstance(error, TimeoutError):
        return ToolFailure(
            code="timeout",
            message="The read timed out; pending worker transactions must drain before new work.",
        )
    if isinstance(error, (ValidationError, ValueError)):
        return ToolFailure(
            code="invalid_input", message="Check the input or narrow the investigation."
        )
    if isinstance(error, OperationalError) and (
        disconnected(error) or sqlstate(error) in RETRYABLE_TRANSACTION_STATES
    ):
        return ToolFailure(
            code="transient_failure",
            message="The database read is temporarily unavailable.",
            retryable=True,
        )
    return ToolFailure(
        code="unavailable",
        message="The tool could not complete; preserve valid evidence and report the limitation.",
    )


def normalize(
    arguments: object, schema: dict, root: dict | None = None, depth: int = 0
) -> object:
    """Fill real schema defaults and canonicalize only known set-valued filters."""
    root = schema if root is None else root
    if depth > 20:
        return arguments
    if "$ref" in schema:
        target = root
        for key in schema["$ref"].removeprefix("#/").split("/"):
            target = target[key]
        schema = {
            **target,
            **{key: value for key, value in schema.items() if key != "$ref"},
        }
    if "anyOf" in schema and arguments is not None:
        schema = next(
            (variant for variant in schema["anyOf"] if variant.get("type") != "null"),
            schema,
        )
        return normalize(arguments, schema, root, depth + 1)
    if isinstance(arguments, dict):
        values = dict(arguments)
        for key, child in schema.get("properties", {}).items():
            if key not in values and "default" in child:
                values[key] = child["default"]
            if key in values:
                value = normalize(values[key], child, root, depth + 1)
                if isinstance(value, list) and (
                    key.endswith("_ids")
                    or key
                    in {
                        "statuses",
                        "entity_types",
                        "classifications",
                        "kpi_keys",
                        "rag_status",
                    }
                ):
                    value = sorted(
                        {
                            json.dumps(item, sort_keys=True): json.dumps(
                                item, sort_keys=True
                            )
                            for item in value
                        }.values()
                    )
                    value = [json.loads(item) for item in value]
                values[key] = value
        return values
    if isinstance(arguments, list):
        return [
            normalize(value, schema.get("items", {}), root, depth + 1)
            for value in arguments
        ]
    return arguments


def _scope(state) -> dict:
    # Selected records do not silently change analytical scope; explicit/default scopes remain separate.
    investigation = getattr(state, "investigation", None)
    result = {}
    for name in ("explicit_scope", "page_context"):
        value = getattr(investigation, name, None)
        result[name] = value.model_dump(mode="json") if value else None
    current = getattr(state, "scope", None)
    if isinstance(current, BaseModel):
        result["scope"] = current.model_dump(mode="json")
    result["metric_id"] = getattr(investigation, "selected_metric_id", None)
    return result


def _progress(state) -> str:
    """Retry only when a failed read has produced no context, scope, source or receipt progress."""
    return json.dumps(
        {
            "scope": _scope(state),
            "characters": getattr(state, "used_characters", 0),
            "sources": sorted(getattr(state, "sources", {})),
            "blocks": sorted(getattr(state, "blocks", {})),
            "refs": getattr(getattr(state, "investigation", None), "evidence_refs", []),
        },
        sort_keys=True,
        default=str,
    )


def _partial(value: object) -> bool:
    # Keep successful partial payloads intact; they are different from failed/empty requests.
    if isinstance(value, dict):
        if (
            value.get("has_more") is True
            or value.get("context_limit_reached") is True
            or value.get("complete") is False
            or value.get("content_complete") is False
            or value.get("related_entities_truncated") is True
            or value.get("candidate_limit_reached") is True
            or value.get("business_values_truncated") is True
            or value.get("completeness") in ("partial", "unknown")
        ):
            return True
        return any(_partial(child) for child in value.values())
    return any(_partial(child) for child in value) if isinstance(value, list) else False


def wrap_tool(
    tool: FunctionTool, settings, *, read_only: bool, authorize
) -> FunctionTool:
    """Serialize the installed SDK callback, retaining its validation, services and transaction lifecycle."""
    original = tool.on_invoke_tool

    async def invoke(context, arguments):
        # Each conversation request owns its ledger; no cross-user/result cache is possible.
        state = context.context
        ledger = state.execution
        async with ledger.lock:
            ledger.requested_calls += 1
            ledger.reserve(settings.max_tool_calls)
            counter = QueryCount()
            token = _active_queries.set(counter)
            started = perf_counter()
            before = getattr(state, "used_characters", 0)
            attempts = 0
            outcome = "unavailable"
            size = 0
            try:
                try:
                    parsed = json.loads(arguments)
                except (ValueError, TypeError):
                    outcome = "invalid_input"
                    if hasattr(state, "degraded"):
                        state.degraded = True
                    return failure(ValueError()).model_dump_json()
                try:
                    authority = await authorize(state, tool.name)
                except HTTPException as error:
                    outcome = failure(error).code
                    if hasattr(state, "degraded"):
                        state.degraded = True
                    if hasattr(state, "identity"):
                        raise
                    return failure(error).model_dump_json()
                scope = _scope(state)
                # A fully specified metric call does not depend on the previously selected metric.
                if tool.name == "data_management_get_metric":
                    scope.pop("metric_id", None)
                key = hashlib.sha256(
                    json.dumps(
                        [
                            ledger.salt,
                            tool.name,
                            normalize(parsed, tool.params_json_schema),
                            authority,
                            scope,
                        ],
                        sort_keys=True,
                        default=str,
                    ).encode()
                ).hexdigest()
                question = getattr(state, "question", "") or getattr(
                    getattr(state, "request", None), "message", ""
                )
                fresh = bool(
                    re.search(
                        r"\b(refresh|fresh|latest|recheck|re-check|ververs|opnieuw)\b",
                        question.casefold(),
                    )
                )
                deduplicate = (
                    read_only
                    and tool.name not in {"continue_investigation"}
                    and not fresh
                    and settings.read_duplicate_window_seconds > 0
                )
                previous = ledger.seen.get(key)
                if (
                    deduplicate
                    and previous
                    and perf_counter() - previous[0]
                    <= settings.read_duplicate_window_seconds
                ):
                    ledger.duplicates += 1
                    outcome = "duplicate_call"
                    if previous[1] >= 1:
                        raise ToolBudgetExceeded(
                            "Repeated equivalent tool call; stop or refine the question"
                        )
                    ledger.seen[key] = (previous[0], previous[1] + 1)
                    return ToolFailure(
                        code="duplicate_call",
                        message="Equivalent evidence is already in this turn. Use its references or change the selector; no new read was performed.",
                    ).model_dump_json()
                progress = _progress(state)
                flags = {
                    name: getattr(state, name)
                    for name in ("failed", "tool_error", "degraded")
                    if hasattr(state, name)
                }
                while True:
                    attempts += 1
                    ledger.backend_attempts += 1
                    caught = None
                    try:
                        output = await original(context, arguments)
                        try:
                            value = (
                                json.loads(output) if isinstance(output, str) else None
                            )
                        except ValueError:
                            value = None
                        problem = (
                            ToolFailure.model_validate(value)
                            if isinstance(value, dict)
                            and value.get("error") == "marketplace_tool_unavailable"
                            and "code" in value
                            else None
                        )
                    except asyncio.CancelledError:
                        outcome = "cancelled"
                        raise
                    except ToolBudgetExceeded:
                        raise
                    except Exception as error:
                        caught = error
                        problem = failure(error)
                    if problem:
                        can_retry = (
                            read_only
                            and problem.retryable
                            and attempts <= settings.tool_read_retries
                            and _progress(state) == progress
                        )
                        if can_retry:
                            ledger.reserve(settings.max_tool_calls)
                            ledger.retries += 1
                            for name, value in flags.items():
                                setattr(state, name, value)
                            await asyncio.sleep(settings.tool_retry_delay_seconds)
                            continue
                        outcome = problem.code
                        if hasattr(state, "degraded"):
                            state.degraded = True
                        if caught is not None and hasattr(state, "identity"):
                            # Analytical HTTP/security failures keep their existing fail-closed API contract.
                            raise caught
                        return problem.model_dump_json()
                    size = len(output.encode()) if isinstance(output, str) else 0
                    if size > settings.max_tool_result_bytes:
                        outcome = "result_limit"
                        if hasattr(state, "degraded"):
                            state.degraded = True
                        return ToolFailure(
                            code="result_limit",
                            message="The result exceeds the configured bound; narrow the scope. No complete result was delivered.",
                        ).model_dump_json()
                    outcome = "partial_result" if _partial(value) else "success"
                    if deduplicate and not (
                        isinstance(value, dict) and "error" in value
                    ):
                        ledger.seen[key] = (perf_counter(), 0)
                    return output
            finally:
                _active_queries.reset(token)
                measurement = ToolMeasurement(
                    tool.name,
                    outcome,
                    (perf_counter() - started) * 1000,
                    counter.statements,
                    size,
                    max(0, getattr(state, "used_characters", 0) - before),
                    attempts,
                )
                ledger.measurements.append(measurement)
                logger.info(
                    "event=agent_tool tool=%s outcome=%s elapsed_ms=%.3f sql_statements=%d result_bytes=%d context_characters=%d attempts=%d",
                    measurement.tool,
                    measurement.outcome,
                    measurement.elapsed_ms,
                    measurement.sql_statements,
                    measurement.result_bytes,
                    measurement.context_characters,
                    measurement.attempts,
                )

    return replace(tool, on_invoke_tool=invoke)


def log_usage(state, usage) -> None:
    """Record SDK usage counts only; token cost is not inferred from characters or fake providers."""
    logger.info(
        "event=agent_usage requests=%d input_tokens=%d output_tokens=%d total_tokens=%d charged_calls=%d duplicates=%d retries=%d",
        usage.requests,
        usage.input_tokens,
        usage.output_tokens,
        usage.total_tokens,
        state.execution.charged_calls,
        state.execution.duplicates,
        state.execution.retries,
    )


def current_browser_actor(db: Session, principal: RetrievalContext) -> User:
    # A running conversation loses its authority when the account or browser session changes.
    actor = db.get(User, principal.principal_id)
    version = principal.session_version
    if (
        actor is None
        or actor.is_disabled
        or (version is not None and actor.session_version != version)
    ):
        raise HTTPException(401, "Authentication changed; refresh this investigation")
    if principal.is_administrator != policy.is_admin(actor):
        raise HTTPException(401, "Authorization changed; refresh this investigation")
    return actor


async def native_authority(state, name: str) -> object:
    """Read live role/session/responsibility facts; grants remain enforced by existing policies."""
    from sqlalchemy import select

    from app.agent.tools import MATURITY_READ_TOOLS
    from app.semantic_index.indexing.resources import offload
    from app.users.domain_responsibility import UserDomainResponsibility

    def read():
        # Each check uses a separate short session, never a session held across model work.
        if hasattr(state, "identity"):
            from app.data_management_maturity.assistant_tools import (
                SessionLocal,
                current_actor,
            )

            with SessionLocal() as db:
                actor = current_actor(db, state.identity)
                responsibilities = list(
                    db.execute(
                        select(
                            UserDomainResponsibility.domain_id,
                            UserDomainResponsibility.role,
                        )
                        .where(UserDomainResponsibility.user_id == actor.id)
                        .order_by(
                            UserDomainResponsibility.domain_id,
                            UserDomainResponsibility.role,
                        )
                    )
                )
        else:
            from app.agent.service import SessionLocal

            with SessionLocal() as db:
                actor = current_browser_actor(db, state.principal)
                if (
                    name in MATURITY_READ_TOOLS
                    and not policy.can_read_data_management_maturity(actor)
                ):
                    raise HTTPException(403, "The capability is unavailable")
                responsibilities = list(
                    db.execute(
                        select(
                            UserDomainResponsibility.domain_id,
                            UserDomainResponsibility.role,
                        )
                        .where(UserDomainResponsibility.user_id == actor.id)
                        .order_by(
                            UserDomainResponsibility.domain_id,
                            UserDomainResponsibility.role,
                        )
                    )
                )
        principal = getattr(state, "principal", None)
        return {
            "user_id": actor.id,
            "role": actor.role,
            "session_version": actor.session_version,
            "responsibilities": [tuple(row) for row in responsibilities],
            "retrieval_context": principal.model_dump(mode="json")
            if principal
            else None,
        }

    return await offload(read)


def prioritize(tools: list[FunctionTool], question: str) -> list[FunctionTool]:
    """Order authorized capabilities by intent while retaining cross-subject reachability."""
    from app.agent.tools import CAPABILITY_GROUPS

    words = {
        "discovery": r"product|asset|term|source|find|search|customer|zoeken",
        "governance": r"maturity|reuse|owner|steward|coverage|cde|domain|compare",
        "quality": r"quality|check|failure|score|kwaliteit",
        "issues": r"issue|critical|severity|incident|access",
    }
    relevant = {
        name
        for group, pattern in words.items()
        if re.search(pattern, question, re.I)
        for name in CAPABILITY_GROUPS[group][1]
    }
    return sorted(tools, key=lambda tool: tool.name not in relevant)
