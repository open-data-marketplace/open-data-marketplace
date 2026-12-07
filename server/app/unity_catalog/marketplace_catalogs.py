"""Administrator assignments of Unity Catalog deployment destinations by Data Domain."""

import hashlib
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, SecretStr
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.service import set_audit_actor
from app.authorization.policy import is_admin
from app.connectors import create_default_registry
from app.connectors.errors import ConnectorError
from app.core.config import EncryptionConfigurationError, job_settings
from app.core.credentials import CredentialDecryptionError, decrypt_password
from app.core.dependencies import CurrentUser, DatabaseSession
from app.domains.model import Domain
from app.source_systems.connection_identity import configuration_key
from app.source_systems.connection_service import _load
from app.source_systems.model import SourceSystem
from app.source_systems.operations_service import _ready
from app.source_systems.scan_evaluator import evaluate
from app.source_systems.scan_model import ScanPolicy
from app.source_systems.scan_schemas import ContainerInput
from app.source_systems.scan_service import policy_settings
from app.unity_catalog.configuration import UnityCatalogConnectionOptions
from app.unity_catalog.connector.mapping import qualified_name
from app.unity_catalog.marketplace_catalog_model import (
    MarketplaceCatalogAssignment,
    SharingKind,
)
from app.users.model import User

CatalogName = Annotated[str, Field(min_length=1, max_length=255)]
UNITY_SOURCE_TYPES = frozenset({"unity_catalog", "databricks_unity_catalog"})


class MarketplaceCatalogRow(BaseModel):
    domain_id: int
    domain_name: str
    within_domain: CatalogName | None
    cross_domain: CatalogName | None


class MarketplaceCatalogSettings(BaseModel):
    revision: str
    domains: list[MarketplaceCatalogRow]


class MarketplaceCatalogUpdate(BaseModel):
    revision: str
    domains: list[MarketplaceCatalogRow]


class MarketplaceCatalogOptions(BaseModel):
    catalogs: list[str]
    eligible_domain_ids: list[int]
    catalogs_by_domain: dict[int, list[str]]


router = APIRouter(prefix="/source-systems/{system_id}/marketplace-catalogs")


def connection_identity(host: str, port: int, protocol: str) -> list[str]:
    # Host changes require a new assignment, while token rotations retain it.
    return [protocol, host.lower(), str(port)]


def _source(
    db: Session, system_id: int, actor: User, *, lock: bool = False
) -> SourceSystem:
    # Deployment governance is reserved for administrators.
    if not is_admin(actor):
        raise HTTPException(403, "Only administrators can manage Marketplace catalogs")
    source, _ = _load(system_id, db, actor, for_update=lock)
    if source.source_type not in UNITY_SOURCE_TYPES:
        raise HTTPException(422, "Marketplace catalogs require a Unity Catalog Source")
    return source


def _settings(
    db: Session, system_id: int
) -> tuple[MarketplaceCatalogSettings, list[MarketplaceCatalogAssignment]]:
    # Draw rows from the Data Domain register so previously unconfigured domains are visible.
    assignments = list(
        db.scalars(
            select(MarketplaceCatalogAssignment)
            .where(MarketplaceCatalogAssignment.source_system_id == system_id)
            .order_by(MarketplaceCatalogAssignment.id)
        )
    )
    values = {
        (row.domain_id, row.sharing_kind): row.catalog_name for row in assignments
    }
    domains = [
        MarketplaceCatalogRow(
            domain_id=domain.id,
            domain_name=domain.name,
            within_domain=values.get((domain.id, "within_domain")),
            cross_domain=values.get((domain.id, "cross_domain")),
        )
        for domain in db.scalars(select(Domain).order_by(Domain.name, Domain.id))
    ]
    revision = hashlib.sha256(
        repr(
            [
                (row.id, row.catalog_name, row.connection_identity, row.updated_at)
                for row in assignments
            ]
        ).encode()
    ).hexdigest()
    return MarketplaceCatalogSettings(revision=revision, domains=domains), assignments


def _fetch_available(
    db: Session, system_id: int, actor: User, operation_id: int
) -> tuple[list[str], str, list[str]]:
    # A catalog picker only lists provider catalogs. It never starts or cancels a metadata scan.
    source, stored, config = _ready(system_id, db, actor, lock=False)
    if config.connector_type != "unity_catalog":
        raise HTTPException(
            422, "Marketplace catalogs require a Unity Catalog connection"
        )
    key = configuration_key(source, stored)
    code, credential = source.code, stored.encrypted_password
    options = config.connection_options_json
    protocol = (
        options.protocol
        if isinstance(options, UnityCatalogConnectionOptions)
        else "https"
    )
    identity = connection_identity(config.host, config.port, protocol)
    db.rollback()
    try:
        settings = job_settings()
        connector = create_default_registry().create(
            "unity_catalog",
            configuration=config,
            source_system_code=code,
            password=decrypt_password(credential) if credential else SecretStr(""),
            batch_size=settings.batch_size,
            connection_timeout=settings.connection_timeout_seconds,
        )
        try:
            from app.source_systems.scan_history import read_listing

            return (
                sorted(
                    {
                        item.name
                        for item in read_listing(
                            db, operation_id, connector.discover_catalogs()
                        )
                    },
                    key=str.casefold,
                ),
                key,
                identity,
            )
        finally:
            connector.close()
    except (EncryptionConfigurationError, ConnectorError, CredentialDecryptionError):
        # Classification and durable failure publication belong to the listing boundary.
        raise


def _available(
    db: Session, system_id: int, actor: User, origin: str = "manual"
) -> tuple[list[str], str, list[str]]:
    # Catalog pickers and assignment validation receive receipts without entering or cancelling the scan queue.
    from app.source_systems.scan_diagnostics import exception_code, failure_message
    from app.source_systems.scan_history import (
        begin_listing,
        finish_listing,
        listing_measurement,
    )

    source = _source(db, system_id, actor)
    operation = begin_listing(db, source, actor.id, "marketplace_catalogs", origin)
    operation_id = operation.id
    with listing_measurement():
        try:
            result = _fetch_available(db, system_id, actor, operation_id)
            current_source, connection, _ = _ready(system_id, db, actor, lock=False)
            if result[1] != configuration_key(current_source, connection):
                raise HTTPException(
                    409, "Source connection changed. Refresh catalogs and retry."
                )
            finish_listing(db, operation_id, count=len(result[0]))
            return result
        except Exception as error:
            db.rollback()
            code = exception_code(error)
            finish_listing(db, operation_id, code=code)
            if isinstance(
                error,
                (
                    EncryptionConfigurationError,
                    ConnectorError,
                    CredentialDecryptionError,
                ),
            ):
                raise HTTPException(
                    503 if isinstance(error, EncryptionConfigurationError) else 502,
                    failure_message(code),
                    headers={
                        "X-Scan-Operation-ID": str(operation_id),
                        "X-Scan-Correlation-ID": operation.correlation_id or "",
                    },
                ) from None
            raise


@router.get("", response_model=MarketplaceCatalogSettings)
def read_marketplace_catalogs(
    system_id: int, db: DatabaseSession, actor: CurrentUser
) -> MarketplaceCatalogSettings:
    """Read current assignments independently of connections and provider availability."""
    _source(db, system_id, actor)
    return _settings(db, system_id)[0]


def mapped_catalogs_by_domain(
    db: Session, source: SourceSystem, catalogs: list[str]
) -> dict[int, list[str]]:
    # Only published, included catalog mappings with current matches supply a domain's choices.
    record = (
        db.get(ScanPolicy, source.active_scan_policy_id)
        if source.active_scan_policy_id
        else None
    )
    if record is None or record.status != "published":
        return {}
    policy = policy_settings(db, record, source=source)
    domains: dict[int, list[str]] = {}
    for name in catalogs:
        decision = evaluate(
            policy,
            [
                ContainerInput(
                    kind="catalog",
                    name=name,
                    canonical_identity=qualified_name(source.code, name),
                )
            ],
            source.data_domain_id,
        )
        # Source defaults, exclusions, unresolved mappings and conflicts do not establish a catalog mapping.
        if (
            decision.eligible
            and decision.domain_kind == "domain"
            and decision.domain_id is not None
            and decision.domain_rule_id is not None
        ):
            domains.setdefault(decision.domain_id, []).append(name)
    return domains


@router.get("/available", response_model=MarketplaceCatalogOptions)
def list_marketplace_catalogs(
    system_id: int,
    db: DatabaseSession,
    actor: CurrentUser,
    trigger: Literal["manual", "api"] = "manual",
) -> MarketplaceCatalogOptions:
    """List live catalog names from the selected Source registration only."""
    source = _source(db, system_id, actor)
    catalogs, _, _ = _available(db, system_id, actor, trigger)
    domains = mapped_catalogs_by_domain(db, source, catalogs)
    return MarketplaceCatalogOptions(
        catalogs=catalogs,
        eligible_domain_ids=sorted(domains),
        catalogs_by_domain=domains,
    )


@router.put("", response_model=MarketplaceCatalogSettings)
def save_marketplace_catalogs(
    system_id: int,
    data: MarketplaceCatalogUpdate,
    db: DatabaseSession,
    actor: CurrentUser,
    trigger: Literal["manual", "api"] = "manual",
) -> MarketplaceCatalogSettings:
    """Save assignments atomically and reject stale edits or names unavailable in this Source."""
    _source(db, system_id, actor)
    kinds: tuple[SharingKind, ...] = ("within_domain", "cross_domain")
    wanted = {
        (row.domain_id, kind): name
        for row in data.domains
        for kind in kinds
        if (name := getattr(row, kind)) is not None
    }
    if len({row.domain_id for row in data.domains}) != len(data.domains):
        raise HTTPException(422, "Each Data Domain must appear once")
    available, key, identity = (
        _available(db, system_id, actor, trigger) if wanted else ([], None, None)
    )
    source = _source(db, system_id, actor, lock=True)
    if key is not None:
        source, stored, _ = _ready(system_id, db, actor, lock=True)
        if key != configuration_key(source, stored):
            raise HTTPException(
                409, "Source connection changed. Refresh catalogs and retry."
            )
    current, assignments = _settings(db, system_id)
    if current.revision != data.revision:
        raise HTTPException(409, "Catalog assignments changed. Reload and retry.")
    if {row.domain_id for row in data.domains} != {
        row.domain_id for row in current.domains
    }:
        raise HTTPException(409, "Data Domains changed. Reload and retry.")
    if set(wanted.values()) - set(available):
        raise HTTPException(422, "A selected catalog is unavailable from this Source")
    # Retain historical selections, but new or changed destinations must belong to the requesting Domain.
    mapped = mapped_catalogs_by_domain(db, source, available)
    previous = {
        (row.domain_id, row.sharing_kind): row.catalog_name for row in assignments
    }
    if any(
        name != previous.get(target) and name not in mapped.get(target[0], [])
        for target, name in wanted.items()
    ):
        raise HTTPException(
            422,
            "A selected catalog is not included in this Data Domain's published catalog mappings",
        )
    set_audit_actor(db, actor)
    for row in assignments:
        name = wanted.pop((row.domain_id, row.sharing_kind), None)
        if name is None:
            db.delete(row)
        elif identity is not None:
            row.catalog_name, row.connection_identity = name, identity
    if identity is not None:
        db.add_all(
            [
                MarketplaceCatalogAssignment(
                    source_system_id=system_id,
                    domain_id=domain,
                    sharing_kind=kind,
                    catalog_name=name,
                    connection_identity=identity,
                )
                for (domain, kind), name in wanted.items()
            ]
        )
    db.commit()
    return _settings(db, system_id)[0]
