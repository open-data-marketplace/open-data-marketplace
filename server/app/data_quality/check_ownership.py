"""Provider identity and Asset eligibility for governed Check registration."""

from sqlalchemy.sql.elements import ColumnElement

from app.assets.model import Asset
from app.data_quality.model import DataQualityCheck

AGENT_CHECK_PROVIDER = "external_agent"


def agent_check_instance(agent_id: int) -> str:
    # The registered identity survives credential rotation and is distinct from an application ID.
    return f"external-agent:{agent_id}"


def agent_owns_check(check: DataQualityCheck, agent_id: int) -> bool:
    # Knowledge of a Check ID or a shared Asset does not confer producer authority.
    return (
        check.provider == AGENT_CHECK_PROVIDER
        and check.external_instance == agent_check_instance(agent_id)
    )


def check_registration_asset_scope(domain_id: int) -> ColumnElement[bool]:
    # Integration Checks attach to existing eligible Assets in the exact effective Data Domain.
    return (Asset.effective_domain_id == domain_id) & Asset.status.in_(
        ("active", "deprecated")
    )
