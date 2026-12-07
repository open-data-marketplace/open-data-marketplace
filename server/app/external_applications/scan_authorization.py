"""Prove one catalog can be scanned entirely within an application's Data Domain."""

import hashlib
import json
import re
from dataclasses import dataclass

from fastapi import HTTPException
from pydantic import JsonValue, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.assets.model import Asset
from app.connectors.registry import ConnectorRegistry
from app.source_systems.filter_group_service import evaluation
from app.source_systems.model import SourceSystem, SourceSystemConnection
from app.source_systems.scan_evaluator import EvaluationPolicy, evaluate
from app.source_systems.scan_model import DiscoveredContainer, ScanPolicy
from app.source_systems.scan_schemas import Decision
from app.source_systems.scan_service import chain_for_name


def unavailable() -> HTTPException:
    # Foreign, hidden and missing catalog references have the same external representation.
    return HTTPException(
        404,
        {
            "code": "SCAN_SCOPE_UNAVAILABLE",
            "message": "Catalog scan scope is unavailable",
        },
    )


def digest(value: object) -> str:
    # Revisions and retry fingerprints never expose their underlying configuration values.
    return hashlib.sha256(
        json.dumps(
            value, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode()
    ).hexdigest()


@dataclass(frozen=True)
class AuthorizedCatalog:
    # Internal proof material is deliberately separate from the application's restricted response.
    source: SourceSystem
    catalog: DiscoveredContainer
    policy: ScanPolicy
    evaluation: EvaluationPolicy
    revision: str
    inputs: dict[str, JsonValue]


@dataclass(frozen=True)
class CatalogSource:
    # Request-local preparation is shared across catalog reads, never cached as permission to submit or commit.
    source: SourceSystem
    policy: ScanPolicy
    evaluation: EvaluationPolicy
    registry: ConnectorRegistry
    configuration_digest: str
    settings_json: dict[str, JsonValue]
    mapping_json: dict[str, JsonValue] | None


def prepare_catalog_source(
    db: Session,
    source_id: int,
    *,
    lock: bool = False,
    source: SourceSystem | None = None,
) -> CatalogSource:
    # Validate the same current source/connection/published policy once for a listing's source window.
    source = source or db.get(
        SourceSystem,
        source_id,
        populate_existing=True,
        with_for_update={"of": SourceSystem} if lock else False,
    )
    if (
        source is None
        or not source.is_active
        or source.is_deleting
        or source.active_scan_policy_id is None
    ):
        raise unavailable()
    connection_statement = (
        select(SourceSystemConnection)
        .where(SourceSystemConnection.source_system_id == source_id)
        .execution_options(populate_existing=True)
    )
    connection = db.scalar(
        connection_statement.with_for_update() if lock else connection_statement
    )
    policy = db.get(
        ScanPolicy,
        source.active_scan_policy_id,
        populate_existing=True,
        with_for_update=lock,
    )
    if (
        connection is None
        or not connection.is_enabled
        or connection.connector_type != "unity_catalog"
        or source.source_type not in {"unity_catalog", "databricks_unity_catalog"}
        or policy is None
        or policy.status != "published"
        or policy.source_system_id != source_id
    ):
        raise unavailable()
    # Reuse adapter validation without performing remote discovery or testing credentials over the network.
    from app.connectors import create_default_registry
    from app.source_systems.schemas import (
        SourceSystemConnectionCreate,
        SourceSystemConnectionRead,
        anonymous_connection,
    )

    try:
        configuration = SourceSystemConnectionRead.model_validate(connection)
        SourceSystemConnectionCreate.model_validate(
            {
                key: getattr(configuration, key)
                for key in (
                    "connector_type",
                    "host",
                    "port",
                    "database_name",
                    "username",
                    "connection_options_json",
                    "ssl_mode",
                    "is_enabled",
                )
            }
        )
    except ValidationError:
        raise unavailable() from None
    registry = create_default_registry()
    if "unity_catalog" not in registry.registered_types() or (
        not connection.encrypted_password and not anonymous_connection(configuration)
    ):
        raise unavailable()
    composed = evaluation(db, source)
    if lock:
        # Authentication may have opened an older MySQL snapshot; writers require current policy/grant reads.
        from dataclasses import replace

        from app.source_systems.filter_group_service import snapshot
        from app.source_systems.scan_service import policy_settings

        composed = replace(
            policy_settings(db, policy, compose=False, current=True),
            delegation=snapshot(db, source, lock=True),
        )
    configuration_digest = digest(
        [
            source.code,
            source.source_type,
            source.data_domain_id,
            source.import_lineage,
            source.lineage_configuration,
            connection.host,
            connection.port,
            connection.username,
            connection.database_name,
            connection.ssl_mode,
            connection.connection_options_json,
            connection.credential_version,
            connection.encrypted_password,
        ]
    )
    return CatalogSource(
        source,
        policy,
        composed,
        registry,
        configuration_digest,
        composed.settings.model_dump(mode="json"),
        composed.delegation.model_dump(mode="json") if composed.delegation else None,
    )


def catalog_decision(
    context: CatalogSource, catalog: DiscoveredContainer | None, domain_id: int
) -> Decision:
    # Catalog identity, exclusions, future-schema uncertainty and delegation use the existing evaluator.
    source, composed = context.source, context.evaluation
    if (
        catalog is None
        or catalog.source_system_id != source.id
        or catalog.kind != "catalog"
        or not re.fullmatch(r"uc:catalog:id:[0-9a-f]{64}", catalog.external_id or "")
        or (catalog.diagnostics or {}).get("state") == "missing"
    ):
        raise unavailable()
    root = chain_for_name(
        source, catalog.qualified_name, "catalog", registry=context.registry
    )
    if (
        len(root) != 1
        or root[0].canonical_identity != catalog.canonical_identity
        or root[0].name != catalog.name
    ):
        raise unavailable()
    decision = evaluate(composed, root, source.data_domain_id)
    if (
        not decision.eligible
        or decision.pending
        or decision.conflict
        or decision.domain_kind != "domain"
        or decision.domain_id != domain_id
    ):
        raise unavailable()
    settings = composed.settings
    # Group overlays only exclude metadata; the source policy remains the assignment authority.
    # Inspect all applicable future-schema rules; uncertain shadowing is conservatively rejected.
    if any(
        rule.enabled
        and rule.kind == "schema"
        and rule.parent_identity in {None, catalog.qualified_name}
        and (rule.action != "domain" or rule.domain_id != domain_id)
        for rule in settings.domain_rules
    ):
        raise unavailable()
    return decision


def catalog_proof(
    context: CatalogSource,
    catalog: DiscoveredContainer,
    domain_id: int,
    overrides: list[JsonValue],
) -> AuthorizedCatalog:
    # Keep the existing opaque revision contract; display pagination cannot change submission freshness checks.
    source, policy, composed = context.source, context.policy, context.evaluation
    inputs: dict[str, JsonValue] = {
        "policy_id": policy.id,
        "policy_version": policy.version,
        "settings": context.settings_json,
        "mapping": context.mapping_json,
        "domain_id": domain_id,
        "catalog": [catalog.id, catalog.qualified_name, catalog.external_id],
        "source_configuration": context.configuration_digest,
        "overrides": sorted(overrides, key=lambda item: str(item)),
    }
    return AuthorizedCatalog(source, catalog, policy, composed, digest(inputs), inputs)


def authorize_catalog(
    db: Session, domain_id: int, source_id: int, catalog_id: int, *, lock: bool = False
) -> AuthorizedCatalog:
    # Submission, polling and commit fences still prepare and authorize independently at every live boundary.
    # Retain Source → catalog → connection/policy lock order for all live mutation checks.
    source = db.get(
        SourceSystem,
        source_id,
        populate_existing=True,
        with_for_update={"of": SourceSystem} if lock else False,
    )
    catalog = db.get(
        DiscoveredContainer, catalog_id, populate_existing=True, with_for_update=lock
    )
    if (
        source is None
        or not source.is_active
        or source.is_deleting
        or source.active_scan_policy_id is None
        or catalog is None
        or catalog.source_system_id != source_id
        or catalog.kind != "catalog"
        or not re.fullmatch(r"uc:catalog:id:[0-9a-f]{64}", catalog.external_id or "")
        or (catalog.diagnostics or {}).get("state") == "missing"
    ):
        raise unavailable()
    context = prepare_catalog_source(db, source_id, lock=lock, source=source)
    catalog_decision(context, catalog, domain_id)
    overrides: list[JsonValue] = []
    retained_statement = (
        select(Asset)
        .where(
            Asset.source_system_id == source_id,
            (Asset.external_qualified_name == catalog.qualified_name)
            | Asset.external_qualified_name.collate("C").startswith(
                catalog.qualified_name + "/", autoescape=True
            ),
        )
        .execution_options(include_excluded_assets=True, populate_existing=True)
    )
    retained = db.scalars(
        retained_statement.with_for_update(of=Asset) if lock else retained_statement
    )
    for asset in retained:
        # Explicit assignments survive reconciliation; they must never be scanned for another domain.
        if asset.data_domain_id is not None or asset.assignment_mode != "inherited":
            if asset.data_domain_id != domain_id or asset.assignment_mode in {
                "enterprise_shared",
                "unassigned",
            }:
                raise unavailable()
            overrides.append([asset.id, asset.data_domain_id, asset.assignment_mode])
    return catalog_proof(context, catalog, domain_id, overrides)
