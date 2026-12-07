"""Read-only live namespace counts bound to the reviewed source policy."""

from collections.abc import Generator
from datetime import UTC, datetime
from time import monotonic

from fastapi import HTTPException
from pydantic import SecretStr
from sqlalchemy.orm import Session

from app.connectors import create_default_registry
from app.connectors.errors import ConnectorError
from app.connectors.models import DiscoveredAsset
from app.core.config import EncryptionConfigurationError
from app.core.credentials import CredentialDecryptionError, decrypt_password
from app.source_systems import scan_service
from app.source_systems.connection_identity import configuration_key
from app.source_systems.operations_service import _ready
from app.source_systems.scan_evaluator import evaluate, may_enumerate_children
from app.source_systems.scan_model import ScanPolicy
from app.source_systems.scan_schemas import ScopeCountDomain, ScopeCountsRead
from app.users.model import User


def scope_counts(
    db: Session, actor: User, source_id: int, policy_id: int, token: str
) -> ScopeCountsRead:
    # Source administration protects provider names and connection access, including guessed policy identifiers.
    source, stored, configuration = _ready(source_id, db, actor, lock=False)
    registry = create_default_registry()
    profile = registry.configuration(configuration.connector_type)
    if profile is None or not profile.scope_preview_supported:
        raise HTTPException(422, "Live scope counts are unavailable for this connector")
    policy = scan_service.get_policy(db, source_id, policy_id)
    reviewed = scan_service.preview(db, source, policy)
    if reviewed.token != token:
        raise HTTPException(409, "Preview is stale; preview the policy again")
    evaluation = scan_service.policy_settings(db, policy)
    active = (
        db.get(ScanPolicy, source.active_scan_policy_id)
        if source.active_scan_policy_id is not None
        else None
    )
    published = scan_service.policy_settings(db, active, source=source)
    source_domain_id, source_code = source.data_domain_id, source.code
    connection_key = configuration_key(source, stored)
    ciphertext = stored.encrypted_password
    actor_id, session_version = actor.id, actor.session_version
    rows = {
        (group.domain_kind, group.domain_id): ScopeCountDomain(
            domain_kind=group.domain_kind, domain_id=group.domain_id
        )
        for group in reviewed.domain_summary
    }
    # Never hold a repository transaction or source write lock while contacting the provider.
    db.rollback()
    deadline = monotonic() + 60
    diagnostics: set[str] = set()
    seen: set[str] = set()
    complete = False
    try:
        connector = registry.create(
            configuration.connector_type,
            configuration=configuration,
            password=decrypt_password(ciphertext) if ciphertext else SecretStr(""),
            source_system_code=source_code,
            batch_size=100,
            connection_timeout=5,
            is_cancelled=lambda: monotonic() >= deadline,
        )
        try:

            def container_filter(item: DiscoveredAsset) -> bool:
                chain = scan_service.chain_for_name(
                    source, item.external_qualified_name, item.asset_type_code
                )
                if not may_enumerate_children(
                    evaluation, chain, source_domain_id, resolved_catalogs_only=True
                ):
                    return False
                # Draft previews may count names, but cannot retrieve assets outside published authority.
                if evaluation.catalog_opt_in and not may_enumerate_children(
                    published, chain, source_domain_id
                ):
                    diagnostics.add("unpublished_catalog_scope")
                    return False
                return True

            connector.container_filter = container_filter
            observations = connector.preview_scope()
            try:
                for batch in observations:
                    complete |= batch.is_complete
                    for enumeration in batch.enumerations:
                        if enumeration.status not in {
                            "complete",
                            "excluded",
                            "not_requested",
                        }:
                            diagnostics.add(
                                enumeration.diagnostic or "incomplete_enumeration"
                            )
                    for item in batch.assets:
                        identity = item.external_qualified_name
                        if identity in seen:
                            continue
                        seen.add(identity)
                        if len(seen) > 50000 or monotonic() >= deadline:
                            diagnostics.add("preview_limit_reached")
                            break
                        decision = evaluate(
                            evaluation,
                            scan_service.chain_for_name(
                                source, identity, item.asset_type_code
                            ),
                            source_domain_id,
                        )
                        if not decision.eligible:
                            continue
                        key = (decision.domain_kind, decision.domain_id)
                        group = rows.setdefault(
                            key, ScopeCountDomain(domain_kind=key[0], domain_id=key[1])
                        )
                        field = {
                            "catalog": "catalogs",
                            "schema": "schemas",
                            "table": "tables",
                            "view": "views",
                        }.get(item.asset_type_code)
                        if field:
                            setattr(group, field, getattr(group, field) + 1)
                    if "preview_limit_reached" in diagnostics:
                        break
            finally:
                if isinstance(observations, Generator):
                    observations.close()
        finally:
            connector.close()
    except (CredentialDecryptionError, EncryptionConfigurationError):
        raise HTTPException(503, "Source credentials are unavailable") from None
    except ConnectorError as error:
        # Only fixed categories are returned: never credentials, definitions or provider exception messages.
        diagnostics.add(error.error_code)
    if not complete:
        diagnostics.add("incomplete_enumeration")
    if monotonic() >= deadline:
        diagnostics.add("metadata_timeout")
    # Reject results from obsolete rules, grants, connection changes or revoked source access.
    db.rollback()
    current_actor = db.get(User, actor_id, populate_existing=True)
    if (
        current_actor is None
        or current_actor.is_disabled
        or current_actor.session_version != session_version
    ):
        raise HTTPException(403, "Source configuration access changed")
    current_source, current_connection, _ = _ready(
        source_id, db, current_actor, lock=False
    )
    current_policy = scan_service.get_policy(db, source_id, policy_id)
    if (
        configuration_key(current_source, current_connection) != connection_key
        or scan_service.preview(db, current_source, current_policy).token != token
    ):
        raise HTTPException(409, "Source or policy changed; refresh the policy preview")
    return ScopeCountsRead(
        preview_token=token,
        observed_at=datetime.now(UTC),
        status="partial" if diagnostics else "complete",
        domains=list(rows.values()),
        diagnostics=sorted(diagnostics),
    )
