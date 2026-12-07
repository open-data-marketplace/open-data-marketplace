"""Exercise maturity snapshots through real browser and agent authentication on PostgreSQL."""

import asyncio
from typing import cast
from uuid import uuid4

import pytest
from fastmcp.exceptions import ToolError
from fastmcp.tools import FunctionTool
from sqlalchemy import event, select, text
from starlette.requests import Request

from app.core.database.session import SessionLocal, engine
from app.core.dependencies import SESSION_COOKIE
from app.core.security import create_session_token
from app.domains.model import Domain
from app.external_agents.model import AgentInvocation
from app.external_agents.schemas import ExternalAgentTokenCreate
from app.external_agents.service import create_token
from app.mcp import runtime, service
from app.mcp.maturity_schemas import MaturityOverviewInput, MaturityOverviewResponse
from app.users.model import User

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL database ending in _test",
)


@pytest.fixture
def maturity_callers(mysql_catalogue) -> dict[str, tuple[str | None, str | None]]:
    # The module-owned catalogue contains independent browser and agent grants, never demo accounts.
    with SessionLocal() as db:
        identity = uuid4().hex
        administrator = User(
            username=f"maturity-admin-{identity}",
            email="admin@example.test",
            password="unused",
            role="admin",
        )
        guest = User(
            username=f"maturity-guest-{identity}",
            email="guest@example.test",
            password="unused",
            role="guest",
        )
        db.add_all([administrator, guest])
        db.flush()
        domain = Domain(
            name=identity,
            description="Maturity snapshot regression fixture",
            functional_owner_id=administrator.id,
        )
        db.add(domain)
        db.commit()
        callers: dict[str, tuple[str | None, str | None]] = {
            "browser": (create_session_token(administrator.id), None),
            "guest": (create_session_token(guest.id), None),
        }
        # Enterprise analysis requires its grant even when the agent can invoke the tool itself.
        for kind, enterprise in (("agent", True), ("limited_agent", False)):
            permissions = [
                "data_management_get_maturity",
                "data_management_maturity:read",
            ]
            if enterprise:
                permissions.append("data_management_maturity:enterprise_read")
            _, token = create_token(
                db,
                administrator,
                ExternalAgentTokenCreate(
                    name=f"{kind}-{identity}",
                    description="Maturity snapshot regression fixture",
                    domain_id=domain.id,
                    permissions=permissions,
                ),
            )
            callers[kind] = (None, f"Bearer {token}")
        return callers


def maturity_request(cookie: str | None, authorization: str | None) -> Request:
    # Present real caller credentials to the same adapter used by MCP requests.
    headers = []
    if cookie is not None:
        headers.append((b"cookie", f"{SESSION_COOKIE}={cookie}".encode()))
    if authorization is not None:
        headers.append((b"authorization", authorization.encode()))
    return Request({"type": "http", "headers": headers})


def read_maturity(
    cookie: str | None, authorization: str | None
) -> MaturityOverviewResponse:
    # A bounded designation KPI tests snapshot ordering independently of ownership-query performance.
    tool = cast(
        FunctionTool,
        asyncio.run(runtime.mcp.get_tools())["data_management_get_maturity"],
    )
    return asyncio.run(
        tool.fn(
            MaturityOverviewInput(kpi_keys=["approved_cdes"]),
            maturity_request(cookie, authorization),
        )
    )


@pytest.mark.parametrize("caller", ["browser", "agent"])
def test_maturity_snapshot_precedes_real_authentication_and_records_success(
    maturity_callers, caller: str
) -> None:
    # The adapter must select isolation before the first caller lookup, and still persist its receipt.
    statements: list[str] = []

    def capture(_connection, _cursor, statement, _parameters, _context, _many):
        # Observe SQL ordering without replacing authentication, measurements or audit persistence.
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", capture)
    try:
        response = read_maturity(*maturity_callers[caller])
    finally:
        event.remove(engine, "before_cursor_execute", capture)
    assert statements[0] == "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"
    assert response.overview.evaluation.snapshot_isolation == "REPEATABLE READ"
    assert response.overview.summary[0].denominator == 0
    with SessionLocal() as db:
        receipt = db.scalar(select(AgentInvocation).order_by(AgentInvocation.id.desc()))
        assert receipt is not None
        assert receipt.tool_name == "data_management_get_maturity"
        assert receipt.status_code == 200 and receipt.outcome == "succeeded"


@pytest.mark.parametrize("caller", ["guest", "limited_agent"])
def test_maturity_snapshot_preserves_enterprise_denial_and_receipt(
    maturity_callers, caller: str
) -> None:
    # Consistent reads must not grant enterprise analysis to unauthorized people or agents.
    with pytest.raises(ToolError):
        read_maturity(*maturity_callers[caller])
    with SessionLocal() as db:
        receipt = db.scalar(select(AgentInvocation).order_by(AgentInvocation.id.desc()))
        assert receipt is not None
        assert receipt.tool_name == "data_management_get_maturity"
        assert receipt.status_code == 403 and receipt.outcome == "denied"


def test_ordinary_mcp_read_keeps_default_isolation(maturity_callers) -> None:
    # Catalogue reads and mutations retain their existing transaction behavior outside maturity scope.
    cookie, authorization = maturity_callers["browser"]
    isolation = service.run_authenticated(
        cookie,
        lambda db, _actor: db.scalar(text("SHOW transaction_isolation")),
        authorization,
        tool_name="data_product_get",
    )
    assert isolation == "read committed"
