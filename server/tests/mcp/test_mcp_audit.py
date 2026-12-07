"""Receipt tests keep caller attribution separate from operation transactions and payloads."""

import asyncio
import json
from datetime import UTC, datetime
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

from app.authorization.principal import AgentPrincipal
from app.mcp import audit
from app.mcp.runtime import _safe_error
from app.mcp.schemas import CreateUseCaseInput
from app.users.model import User


@pytest.mark.parametrize(
    "failure,status",
    [
        (None, 200),
        (HTTPException(403, "denied"), 403),
        (RuntimeError("secret diagnostic"), 500),
    ],
)
def test_user_receipt_snapshots_identity_and_survives_failure(
    monkeypatch, failure, status
):
    # The audit session commits only the receipt, even when the business operation fails.
    db = MagicMock()
    monkeypatch.setattr(audit, "SessionLocal", lambda: db)
    actor = User(username="reader", email="reader@example.test")
    before = datetime.now(UTC).replace(tzinfo=None)

    def invoke():
        # Later profile changes cannot rewrite the identity of an earlier invocation.
        with audit.invocation_log(
            actor, "data_asset_search", correlation_id="audit-test"
        ):
            actor.username = "renamed"
            if failure:
                raise failure

    if failure:
        with pytest.raises(type(failure)):
            invoke()
    else:
        invoke()
    receipt = db.__enter__.return_value.add.call_args.args[0]
    assert receipt.caller_kind == "user"
    assert receipt.username == "reader" and receipt.email == "reader@example.test"
    assert receipt.agent_id is None and receipt.agent_name is None
    assert receipt.tool_name == "data_asset_search" and receipt.status_code == status
    assert receipt.created_at >= before
    assert receipt.correlation_id == "audit-test"
    db.__enter__.return_value.commit.assert_called_once()


def test_agent_receipt_has_agent_identity_without_user_impersonation(monkeypatch):
    # Independent agent credentials remain attributable to the stable agent and never to its issuer.
    db = MagicMock()
    monkeypatch.setattr(audit, "SessionLocal", lambda: db)
    actor = AgentPrincipal(9, 12, "Catalogue assistant", 3, "reader", frozenset())
    with audit.invocation_log(actor, "data_asset_get_lineage"):
        pass
    receipt = db.__enter__.return_value.add.call_args.args[0]
    assert receipt.caller_kind == "agent"
    assert (receipt.agent_id, receipt.agent_name) == (9, "Catalogue assistant")
    assert receipt.username is None and receipt.email is None
    assert receipt.outcome == "succeeded"


@pytest.mark.parametrize("fails", [False, True])
def test_business_checkout_is_released_before_receipt(monkeypatch, fails):
    # Receipt persistence can reuse the operation's connection, even after rollback-worthy failures.
    business = MagicMock()
    writer = MagicMock()
    actor = User(username="original", email="original@example.test")

    def audit_session():
        # Opening a receipt session while the operation still owns its checkout would deadlock a small pool.
        business.close.assert_called_once_with()
        return writer

    monkeypatch.setattr(audit, "SessionLocal", audit_session)

    def invoke():
        # The captured caller must remain stable after business state is detached or changed.
        with audit.invocation_log(actor, "read", business_session=business):
            actor.username = "changed"
            if fails:
                raise HTTPException(403, "denied")

    if fails:
        with pytest.raises(HTTPException):
            invoke()
    else:
        invoke()
    receipt = writer.__enter__.return_value.add.call_args.args[0]
    assert receipt.username == "original"
    assert receipt.status_code == (403 if fails else 200)
    business.commit.assert_not_called()
    writer.__enter__.return_value.commit.assert_called_once_with()


def test_receipt_failure_is_not_silently_discarded(monkeypatch):
    # A caller must learn that required logging failed instead of receiving an unaudited success.
    business = MagicMock()
    writer = MagicMock()
    writer.__enter__.return_value.commit.side_effect = RuntimeError(
        "receipt unavailable"
    )
    monkeypatch.setattr(audit, "SessionLocal", lambda: writer)
    with pytest.raises(RuntimeError, match="receipt unavailable"):
        with audit.invocation_log(
            User(username="reader", email=""), "read", business_session=business
        ):
            pass
    business.close.assert_called_once_with()


@pytest.mark.parametrize(
    "name", ["business_term_get", "data_product_get", "use_case_get"]
)
def test_native_receipts_use_public_capability_names(monkeypatch, name):
    # Native calls write the current public identity directly, without historical-name translation.
    writer = MagicMock()
    monkeypatch.setattr(audit, "SessionLocal", lambda: writer)
    with audit.invocation_log(User(username="reader", email=""), name):
        pass
    receipt = writer.__enter__.return_value.add.call_args.args[0]
    assert receipt.tool_name == name


def test_cancellation_before_commit_keeps_independent_failure_receipt(monkeypatch):
    # Cancellation without durable work still records the attempt and never commits the operation's session.
    business = MagicMock()
    writer = MagicMock()
    monkeypatch.setattr(audit, "SessionLocal", lambda: writer)
    with pytest.raises(asyncio.CancelledError):
        with audit.invocation_log(
            User(username="reader", email=""),
            "use_case_create",
            business_session=business,
        ):
            raise asyncio.CancelledError()
    business.commit.assert_not_called()
    business.close.assert_called_once()
    receipt = writer.__enter__.return_value.add.call_args.args[0]
    assert receipt.status_code == 500 and receipt.outcome == "failed"


def test_committed_outcome_is_explicit_and_never_suggests_a_new_mutation():
    # Sanitized MCP errors distinguish lost response content from a mutation that never completed.
    problem = json.loads(
        _safe_error(audit.committed_outcome("known-reference"), "use_case_create")
    )
    assert problem["code"] == "mutation_committed"
    assert problem["retryable"] is False
    assert problem["correlation_id"] == "known-reference"
    assert "known-reference" in problem["message"]
    assert "original request ID" in problem["message"]
    # Native publication/Issue tools must retain the same committed distinction without leaking error details.
    from app.agent.execution import failure

    native = failure(audit.committed_outcome("known-reference"))
    assert native.code == "mutation_committed" and native.retryable is False


def test_creation_request_key_is_optional_and_uuid_validated():
    # Legacy callers remain valid, but malformed recovery keys are rejected before business work.
    from pydantic import ValidationError

    payload = dict(
        name="Intent",
        description="Purpose",
        business_objective="Value",
        type="offensive",
        domain_id=1,
        use_case_owner_id=1,
    )
    assert CreateUseCaseInput.model_validate(payload).request_id is None
    with pytest.raises(ValidationError):
        CreateUseCaseInput.model_validate({**payload, "request_id": "not-a-uuid"})
