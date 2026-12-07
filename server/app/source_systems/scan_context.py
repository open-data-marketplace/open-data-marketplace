"""Pinned source, scope and lease shared by the phases of one scan."""

from dataclasses import dataclass
from datetime import datetime

from pydantic import JsonValue

from app.connectors.base import SyncPolicy
from app.connectors.models import DiscoveryScope
from app.source_systems.execution_lease import RunLease
from app.source_systems.model import SourceSystem
from app.source_systems.scan_evaluator import EvaluationPolicy
from app.source_systems.scan_schemas import NamespaceKind, PolicyInput
from app.source_systems.scan_service import chain_for_name
from app.source_systems.schemas import SourceSystemConnectionRead


class SyncFailure(Exception):
    """Carry the safe failure code and message shared by scan phases."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


@dataclass(frozen=True)
class RunContext:
    """Retain the Source System identity and policy pinned during preparation."""

    run_id: int
    source_id: int
    source_code: str
    started_at: datetime
    scope: DiscoveryScope
    configuration: SourceSystemConnectionRead
    policy: SyncPolicy
    lease: RunLease
    scan_policy_id: int | None = None
    evaluation: EvaluationPolicy = EvaluationPolicy(PolicyInput())
    source_domain_id: int | None = None
    job_kind: str = "sync"
    lineage_snapshot: dict[str, JsonValue] | None = None
    namespace_kinds: tuple[NamespaceKind, ...] | None = None
    discovery_mode: str = "legacy"
    connection_key: str = ""
    batch_size: int = 100
    prior_scope_roots: tuple[str, ...] = ()
    prior_warning: bool = False
    staging_input_hash: str = ""
    performance_settings: dict[str, JsonValue] | None = None
    application_batch_bytes: int = 8388608


def namespace_chain(
    context: RunContext, source: SourceSystem, name: str | None, kind: str | None = None
):
    # Connector namespace syntax is invariant for the entire pinned execution.
    return chain_for_name(source, name, kind, container_kinds=context.namespace_kinds)
