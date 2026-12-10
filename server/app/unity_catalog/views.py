"""Deploy approved Data Use Contract projections to Unity Catalog."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import unicodedata
from collections.abc import AsyncIterator, Callable
from contextlib import ExitStack, asynccontextmanager, closing
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import partial
from time import monotonic
from urllib.parse import quote, urlsplit

import httpx2 as httpx
from pydantic import SecretStr
from sqlalchemy import and_, cast, or_, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session

from app.audit.context import AuditContext, bind_audit_context
from app.connectors.egress import SourceDestinationDenied, require_source_destination
from app.connectors.http_logs import private_source_http_logs
from app.core.config import unity_catalog_http_settings
from app.core.credentials import decrypt_password
from app.core.database.locks import AdvisoryLock
from app.core.database.session import SessionLocal
from app.core.outbound_http import outbound_tls_context
from app.data_use_contracts.deployment_state import (
    UNSUPPORTED_BUNDLE_DEPLOYMENT,
    deployment_lock_name,
    deployment_now,
)
from app.data_use_contracts.filter_predicates import (
    FilterExpression,
    FilterGroup,
    Scalar,
)
from app.data_use_contracts.masking_catalog import RedactionParameters
from app.data_use_contracts.models import DataUseContract, DataUseContractRevision
from app.data_use_contracts.odcs_extension import (
    ASSET_PROPERTY,
    AssetIdentity,
    EffectiveTableAccess,
    custom_value,
    effective_access,
)
from app.data_use_contracts.physical_locations import PhysicalLocation
from app.data_use_contracts.revision_diff import snapshot
from app.data_use_contracts.schemas import DataUseContractDeployedViews
from app.domains.model import Domain
from app.external_agents.model import ExternalAgent
from app.source_systems.model import SourceSystem, SourceSystemConnection
from app.source_systems.schemas import SourceSystemConnectionRead
from app.unity_catalog.configuration import (
    UnityCatalogConnectionOptions,
    databricks_host,
)
from app.unity_catalog.marketplace_catalog_model import (
    MarketplaceCatalogAssignment,
    SharingKind,
)
from app.unity_catalog.marketplace_catalogs import (
    UNITY_SOURCE_TYPES,
    connection_identity,
)
from app.unity_catalog.statement_client import RuntimeQueryError, RuntimeSqlClient
from app.users.domain_responsibility import UserDomainResponsibility

logger = logging.getLogger(__name__)
CONTRACT_PROPERTY = "marketplace.contract_id"
CASE_PROPERTY = "marketplace.use_case_id"
ACTIVITY_PROPERTY = "marketplace.use_case_activity_id"
PRODUCT_PROPERTY = "marketplace.data_product_id"
TABLE_PROPERTY = "marketplace.table_asset_id"
REVISION_PROPERTY = "marketplace.revision_id"
IDENTIFIER_LIMIT = 255
OPERATORS = {
    "eq": "=",
    "ne": "<>",
    "gt": ">",
    "gte": ">=",
    "lt": "<",
    "lte": "<=",
    "in": "IN",
    "not_in": "NOT IN",
    "is_null": "IS NULL",
    "is_not_null": "IS NOT NULL",
}


@dataclass(frozen=True)
class UnityViewSettings:
    # The explicitly designated source must belong to the same Unity Catalog as the target.
    url: str
    source_system_id: int
    catalog: str
    token: str | None = None
    warehouse_id: str | None = None

    @property
    def uses_databricks_sql(self) -> bool:
        return databricks_host(urlsplit(self.url).hostname or "")

    def receipt(self, namespace: ViewNamespace) -> dict[str, int | str]:
        # Persist the metastore identity without retaining its credential.
        return {
            "source_system_id": self.source_system_id,
            "catalog": self.catalog,
            "schema": namespace.name,
            "url": self.url,
            "use_case_id": int(namespace.owners[CASE_PROPERTY]),
            "activity_id": int(namespace.owners[ACTIVITY_PROPERTY]),
        }


class DeploymentNameCollision(ValueError):
    """A destination name is ambiguous or already belongs to another object."""


class DeploymentNamespaceBusy(Exception):
    """Another worker is selecting names for the same activity or catalog."""


@dataclass(frozen=True)
class ViewNamespace:
    name: str
    owners: dict[str, str]


def _name_part(name: str, fallback: str) -> str:
    # Strip accents and normalize separators without removing identifier boundaries.
    name = "".join(
        char
        for char in unicodedata.normalize("NFKD", name)
        if not unicodedata.combining(char)
    )
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or fallback


def _schema_name(use_case: str, activity: str, activity_id: int | None = None) -> str:
    left = _name_part(use_case, "use_case")
    right = _name_part(activity, "activity")
    suffix = f"_{activity_id}" if activity_id is not None else ""
    budget = IDENTIFIER_LIMIT - len("duc____") - len(suffix)
    # Share the budget when both names are long; let a short name leave room for the other.
    left_budget = min(len(left), max(budget // 2, budget - len(right)))
    return f"duc__{left[:left_budget].rstrip('_')}__{right[: budget - left_budget].rstrip('_')}{suffix}"


def _view_name(table: str, contract_id: int) -> str:
    suffix = f"_{contract_id}"
    part = _name_part(table, "table")[: IDENTIFIER_LIMIT - len("vw_") - len(suffix)]
    return f"vw_{part.rstrip('_')}{suffix}"


def _owned(stored: dict, owners: dict[str, str]) -> bool:
    properties = stored.get("properties") or {}
    return isinstance(properties, dict) and all(
        properties.get(key) == value for key, value in owners.items()
    )


def _schema_path(catalog: str, schema: str) -> str:
    return "/schemas/" + quote(f"{catalog}.{schema}", safe="")


def _activity_schemas(
    client: httpx.Client, catalog: str, owners: dict[str, str]
) -> set[str]:
    # The catalog retains the name even if the last contract receipt was deleted.
    names = set()
    token = ""
    while True:
        page = _request(
            client,
            "GET",
            "/schemas?"
            + str(httpx.QueryParams(catalog_name=catalog, page_token=token)),
        )
        if page is None:
            raise ValueError("Configured deployment catalog does not exist")
        for schema in page.get("schemas", []):
            if _owned(schema, owners):
                names.add(schema["name"])
        token = page.get("next_page_token")
        if not token:
            return names


def _select_namespace(
    client: httpx.Client,
    catalog: str,
    use_case: str,
    activity: str,
    use_case_id: int,
    activity_id: int,
    records: dict[str, set[int]],
) -> ViewNamespace:
    # Prefer the recorded name even if the Activity or its Use Case has since been renamed.
    owners = {CASE_PROPERTY: str(use_case_id), ACTIVITY_PROPERTY: str(activity_id)}
    recorded = {name for name, ids in records.items() if activity_id in ids}
    if not recorded:
        recorded = _activity_schemas(client, catalog, owners)
    if len(recorded) > 1:
        raise DeploymentNameCollision("Multiple schemas are recorded for this Activity")
    base = _schema_name(use_case, activity)
    names = list(recorded) or [base, _schema_name(use_case, activity, activity_id)]
    for name in names:
        reserved_elsewhere = bool(records.get(name, set()) - {activity_id})
        stored = _request(client, "GET", _schema_path(catalog, name))
        if not reserved_elsewhere and (stored is None or _owned(stored, owners)):
            return ViewNamespace(name, owners)
        properties = (stored or {}).get("properties") or {}
        other_case, other_activity = (
            (properties.get(CASE_PROPERTY), properties.get(ACTIVITY_PROPERTY))
            if isinstance(properties, dict)
            else (None, None)
        )
        known_other = (
            isinstance(other_case, str)
            and other_case.isdecimal()
            and isinstance(other_activity, str)
            and other_activity.isdecimal()
            and other_activity != str(activity_id)
        )
        if (
            not recorded
            and name == base
            and (known_other or (stored is None and reserved_elsewhere))
        ):
            continue
        raise DeploymentNameCollision(
            "Destination schema ownership could not be verified"
        )
    raise DeploymentNameCollision("No unambiguous schema name is available")


def _identifier(value: str) -> str:
    # Quote each physical identifier independently so names cannot change SQL structure.
    return "`" + value.replace("`", "``") + "`"


def _literal(value: Scalar) -> str:
    # Hex encoding preserves arbitrary approved text independently of Spark string escape settings.
    if isinstance(value, str):
        return f"decode(unhex('{value.encode().hex()}'), 'UTF-8')"
    if value is None:
        raise ValueError("Use an explicit null predicate")
    return json.dumps(value, allow_nan=False)


def _predicate(
    node: FilterExpression,
    names: dict[int, str],
    parameters: dict[str, Scalar | list[Scalar]],
) -> str:
    # Render only the reviewed operators and preserve every explicit group.
    if isinstance(node, FilterGroup):
        separator = f" {node.op.upper()} "
        return (
            "("
            + separator.join(
                _predicate(child, names, parameters) for child in node.arguments
            )
            + ")"
        )
    text = f"{_identifier(names[node.column_asset_id])} {OPERATORS[node.op]}"
    if node.parameter is None:
        return text
    value = parameters[node.parameter]
    if isinstance(value, list):
        return text + " (" + ", ".join(map(_literal, value)) + ")"
    return text + " " + _literal(value)


def _views(
    revision: DataUseContractRevision,
    settings: UnityViewSettings,
    client: httpx.Client,
    namespace: ViewNamespace,
) -> dict[str, dict[str, object]]:
    # Compile the whole revision before writing anything to Unity Catalog.
    scope = snapshot(revision)
    if revision.revision_status != "approved" or not scope.bindings_complete:
        raise ValueError("Deployment requires a fully approved, bound revision")
    bindings = {(t.data_product_id, t.table_asset_id): t for t in scope.tables}
    policies = scope.policies
    decisions = {
        (c.data_product_id, c.table_asset_id, c.column_asset_id): c
        for c in policies.columns
    }
    outputs: dict[str, tuple[EffectiveTableAccess, PhysicalLocation]] = {}
    for access in effective_access(policies):
        product, table = access.data_product_id, access.table_asset_id
        binding = bindings[product, table]
        identity = AssetIdentity.model_validate(
            custom_value(binding.properties, ASSET_PROPERTY)
        )
        location = identity.location
        if location.source_system_id != settings.source_system_id:
            continue
        if (
            (identity.data_product_id, identity.table_asset_id) != (product, table)
            or identity.column_asset_id is not None
            or location.column is not None
            or location.source_type != "databricks_unity_catalog"
            or not location.catalog
            or not location.schema_name
            or location.catalog == settings.catalog
        ):
            raise ValueError(
                "Approved table is outside the configured Unity Catalog source"
            )
        name = _view_name(location.table, revision.data_use_contract_id)
        if name in outputs:
            raise DeploymentNameCollision(
                "Requested tables generate duplicate view names"
            )
        outputs[name] = (access, location)

    views: dict[str, dict[str, object]] = {}
    for view_name, (access, location) in outputs.items():
        product, table = access.data_product_id, access.table_asset_id
        binding = bindings[product, table]
        assert location.catalog and location.schema_name
        parts = [location.catalog, location.schema_name, location.table]
        live = _request(client, "GET", _table_path(".".join(parts)))
        if (
            live is None
            or live["table_type"] not in {"MANAGED", "EXTERNAL"}
            or [live["catalog_name"], live["schema_name"], live["name"]] != parts
        ):
            raise ValueError("Approved source table was not found")
        live_columns = {col["name"]: col for col in live["columns"]}
        if len(live_columns) != len(live["columns"]):
            raise ValueError("Approved source table has ambiguous column metadata")
        filters = [
            row
            for row in policies.row_filters
            if (row.data_product_id, row.table_asset_id) == (product, table)
        ]
        required_columns = set(access.column_asset_ids)
        for row in filters:
            required_columns.update(row.referenced_column_asset_ids)
        names: dict[int, str] = {}
        # A changed or missing live column can invalidate a reviewed restriction, even if it is excluded from output.
        for column in binding.columns:
            if column.column_asset_id not in required_columns:
                continue
            identity = AssetIdentity.model_validate(
                custom_value(column.properties, ASSET_PROPERTY)
            )
            physical = identity.location
            # A matching name and type cannot substitute for the approved table/column identity.
            if (
                (
                    identity.data_product_id,
                    identity.table_asset_id,
                    identity.column_asset_id,
                )
                != (product, table, column.column_asset_id)
                or physical.source_system_id != location.source_system_id
                or physical.source_type != location.source_type
                or [physical.catalog, physical.schema_name, physical.table] != parts
            ):
                raise ValueError(
                    "Approved source column belongs to a different physical table or binding"
                )
            name = physical.column
            metadata = live_columns.get(name)
            live_type = metadata.get("type_text") if metadata is not None else None
            if (
                name is None
                or not isinstance(column.physical_type, str)
                or not isinstance(live_type, str)
                or live_type.strip().lower() != column.physical_type.strip().lower()
            ):
                raise ValueError(
                    "Approved source column is missing or its type changed"
                )
            names[column.column_asset_id] = name
        expressions, columns = [], []
        # Excluded columns stay outside the projection even when the source schema grows.
        for column in access.column_asset_ids:
            name = names[column]
            metadata = live_columns[name]
            expression = _identifier(name)
            decision = decisions[product, table, column]
            if decision.action == "mask":
                if (decision.masking_policy_id, decision.masking_policy_version) != (
                    "redact",
                    "1",
                ):
                    raise ValueError("Unsupported masking policy")
                replacement = RedactionParameters.model_validate(
                    decision.parameters
                ).replacement
                expression = f"CASE WHEN {expression} IS NULL THEN NULL ELSE {_literal(replacement)} END"
                metadata = {
                    "name": name,
                    "type_text": "string",
                    "type_name": "STRING",
                    "type_json": json.dumps(
                        {
                            "name": name,
                            "type": "string",
                            "nullable": True,
                            "metadata": {},
                        }
                    ),
                    "nullable": True,
                }
            expressions.append(f"{expression} AS {_identifier(name)}")
            columns.append(
                {
                    **{
                        k: metadata[k]
                        for k in (
                            "name",
                            "type_text",
                            "type_name",
                            "type_json",
                            "nullable",
                            "type_precision",
                            "type_scale",
                        )
                        if k in metadata
                    },
                    "position": len(columns),
                }
            )
        query = (
            "SELECT "
            + ", ".join(expressions)
            + " FROM "
            + ".".join(map(_identifier, parts))
        )
        if filters:
            query += " WHERE " + " AND ".join(
                _predicate(row.predicate, names, row.parameters) for row in filters
            )
        views[view_name] = {
            "name": view_name,
            "catalog_name": settings.catalog,
            "schema_name": namespace.name,
            "table_type": "VIEW",
            "data_source_format": "DELTA",
            "columns": columns,
            "properties": {
                CONTRACT_PROPERTY: str(revision.data_use_contract_id),
                REVISION_PROPERTY: str(revision.id),
                **namespace.owners,
                PRODUCT_PROPERTY: str(product),
                TABLE_PROPERTY: str(table),
            },
            "view_definition": query,
            "view_dependencies": {
                "dependencies": [{"table": {"table_full_name": ".".join(parts)}}]
            },
        }
    if not views:
        raise ValueError("The approved revision contains no deployable projection")
    return views


def _table_path(name: str) -> str:
    # Encode the REST path separately from the SQL identifier.
    return "/tables/" + quote(name, safe="")


@private_source_http_logs()
def _request(
    client: httpx.Client,
    method: str,
    path: str,
    payload: dict[str, object] | None = None,
) -> dict | None:
    # An explicitly absent object can be created; permission and transport errors must stop deployment.
    deadline = monotonic() + 10
    limit = unity_catalog_http_settings().max_response_bytes
    body = bytearray()
    with client.stream(method, path, json=payload, timeout=10) as response:
        if monotonic() >= deadline:
            raise httpx.ReadTimeout(
                "Unity Catalog deployment response exceeded its deadline"
            )
        if method == "GET" and response.status_code == 404:
            return None
        response.raise_for_status()
        if method == "DELETE":
            return None
        for chunk in response.iter_bytes():
            if monotonic() >= deadline:
                raise httpx.ReadTimeout(
                    "Unity Catalog deployment response exceeded its deadline"
                )
            if len(body) + len(chunk) > limit:
                raise ValueError(
                    "Unity Catalog deployment response exceeds its byte limit"
                )
            body.extend(chunk)
    try:
        result = json.loads(body)
    except (ValueError, RecursionError):
        raise ValueError("Invalid Unity Catalog response") from None
    if not isinstance(result, dict):
        raise ValueError("Invalid Unity Catalog response")
    return result


def _managed_views(
    client: httpx.Client, contract_id: int, catalog: str, namespace: ViewNamespace
) -> dict[str, dict]:
    # Discover partial deployments and removed tables without trusting the last implemented revision.
    result: dict[str, dict] = {}
    token = ""
    seen: set[str] = set()
    deadline = monotonic() + 60
    for _ in range(1000):
        if monotonic() >= deadline:
            raise httpx.ReadTimeout(
                "Unity Catalog view inventory exceeded its deadline"
            )
        response = _request(
            client,
            "GET",
            "/tables?"
            + str(
                httpx.QueryParams(
                    catalog_name=catalog, schema_name=namespace.name, page_token=token
                )
            ),
        )
        if response is None:
            raise ValueError(
                "Unity Catalog did not return the deployment view inventory"
            )
        for entry in response.get("tables", []):
            if _owns_view(entry, contract_id, namespace, entry["name"]):
                result[entry["name"]] = entry
        following = response.get("next_page_token")
        if following is None or following == "":
            return result
        if not isinstance(following, str) or following in seen:
            raise ValueError("Invalid Unity Catalog view inventory continuation")
        seen.add(following)
        token = following
    raise ValueError("Unity Catalog view inventory exceeds its page limit")


def _owns_view(
    stored: dict, contract_id: int, namespace: ViewNamespace, name: str
) -> bool:
    if stored.get("table_type") != "VIEW" or not _owned(
        stored, {**namespace.owners, CONTRACT_PROPERTY: str(contract_id)}
    ):
        return False
    properties = stored["properties"]
    return (
        name.startswith("vw_")
        and name.endswith(f"_{contract_id}")
        and all(
            isinstance(properties.get(key), str) and properties[key].isdecimal()
            for key in (PRODUCT_PROPERTY, TABLE_PROPERTY)
        )
    )


def _remove_view(
    client: httpx.Client,
    contract_id: int,
    catalog: str,
    namespace: ViewNamespace,
    name: str,
    expected: dict,
) -> None:
    # Listing is not proof that the current object still belongs to this deployment.
    path = _table_path(f"{catalog}.{namespace.name}.{name}")
    stored = _request(client, "GET", path)
    if stored is not None:
        if (
            not _owns_view(stored, contract_id, namespace, name)
            or not _owned(
                stored,
                {
                    key: expected["properties"][key]
                    for key in (PRODUCT_PROPERTY, TABLE_PROPERTY)
                },
            )
            or (
                expected.get("table_id")
                and stored.get("table_id") != expected["table_id"]
            )
        ):
            raise DeploymentNameCollision(
                "Refusing to delete an unexpected destination object"
            )
        _request(client, "DELETE", path)


def _matches_view(
    stored: dict, expected: dict[str, object], *, databricks: bool = False
) -> bool:
    # Confirm the server stored the approved definition and its contract and revision markers.
    expected_columns = expected["columns"]
    expected_properties = expected["properties"]
    assert isinstance(expected_columns, list) and isinstance(expected_properties, dict)
    properties = stored.get("properties") or {}
    return (
        [col["name"] for col in stored.get("columns", [])]
        == [col["name"] for col in expected_columns]
        and stored.get("table_type") == "VIEW"
        and stored.get("view_definition") == expected["view_definition"]
        and (
            all(properties.get(k) == v for k, v in expected_properties.items())
            if databricks
            else properties == expected_properties
        )
    )


def _locked_contract(db: Session, contract_id: int) -> DataUseContract | None:
    # Keep overlapping workers and contract amendments from writing competing revisions.
    return db.scalar(
        select(DataUseContract)
        .where(DataUseContract.id == contract_id)
        .with_for_update(skip_locked=True)
        .execution_options(populate_existing=True)
    )


def _sharing_kind(db: Session, contract: DataUseContract) -> SharingKind:
    # Human membership follows the Data Domain roster; an agent has one configured domain.
    domain = contract.use_case.domain_id
    if contract.requested_by_user_id is not None:
        belongs = (
            db.scalar(
                select(UserDomainResponsibility.id)
                .where(
                    UserDomainResponsibility.user_id == contract.requested_by_user_id,
                    UserDomainResponsibility.domain_id == domain,
                )
                .limit(1)
            )
            is not None
        ) or db.scalar(
            select(Domain.functional_owner_id).where(Domain.id == domain)
        ) == contract.requested_by_user_id
    else:
        agent = (
            db.get(ExternalAgent, contract.requested_by_agent_id)
            if contract.requested_by_agent_id
            else None
        )
        belongs = agent is not None and agent.domain_id == domain
    return (
        "within_domain"
        if belongs
        and all(
            item.data_product.domain_id == domain for item in contract.data_products
        )
        else "cross_domain"
    )


def _connection(
    db: Session, source_id: int, *, lock: bool = True
) -> tuple[SourceSystemConnection, UnityCatalogConnectionOptions] | None:
    # Pin the registration while resolving the destination and recording its reservation.
    query = select(SourceSystem).where(SourceSystem.id == source_id)
    if lock:
        query = query.with_for_update(of=SourceSystem)
    source = db.scalar(query)
    if (
        source is None
        or not source.is_active
        or source.is_deleting
        or source.source_type not in UNITY_SOURCE_TYPES
    ):
        return None
    stored = db.scalar(
        select(SourceSystemConnection).where(
            SourceSystemConnection.source_system_id == source_id
        )
    )
    if (
        stored is None
        or not stored.is_enabled
        or stored.connector_type != "unity_catalog"
    ):
        return None
    config = SourceSystemConnectionRead.model_validate(stored)
    options = config.connection_options_json
    return stored, options if isinstance(
        options, UnityCatalogConnectionOptions
    ) else UnityCatalogConnectionOptions()


def _settings(
    stored: SourceSystemConnection, options: UnityCatalogConnectionOptions, catalog: str
) -> UnityViewSettings:
    # Match the configured Source endpoint and its existing credential transport policy.
    try:
        require_source_destination(stored.host, stored.port)
    except SourceDestinationDenied as error:
        raise ValueError(error.user_message) from None
    token = None
    if options.protocol == "http" and (
        stored.host.lower() not in {"localhost", "127.0.0.1"}
        or options.authentication != "none"
    ):
        raise ValueError("HTTP deployment requires a local anonymous Unity Catalog")
    if options.authentication == "bearer":
        if not stored.encrypted_password:
            raise ValueError("Unity Catalog credentials are required")
        token = decrypt_password(stored.encrypted_password).get_secret_value()
    _, host, port = connection_identity(stored.host, stored.port, options.protocol)
    return UnityViewSettings(
        f"{options.protocol}://{host}:{port}",
        stored.source_system_id,
        catalog,
        token,
        options.sql_warehouse_id,
    )


def read_deployed_views(
    db: Session, contract: DataUseContract
) -> DataUseContractDeployedViews | None:
    # Reservations can describe partial writes; only a completed revision has an inventory.
    revision_id = contract.implemented_revision_id
    if contract.deployment_state != "deployed" or revision_id is None:
        return None
    receipts = [
        item for item in contract.unity_view_targets or [] if "activity_id" in item
    ]
    if not receipts:
        return None
    contract_id = contract.id
    for receipt in receipts:
        connection = _connection(db, int(receipt["source_system_id"]), lock=False)
        if connection is None:
            continue
        target = _settings(*connection, str(receipt["catalog"]))
        if target.url != receipt["url"]:
            continue
        namespace = ViewNamespace(
            str(receipt["schema"]),
            {
                CASE_PROPERTY: str(receipt["use_case_id"]),
                ACTIVITY_PROPERTY: str(receipt["activity_id"]),
            },
        )
        # Release the read transaction before reaching out to the recorded metastore.
        db.rollback()
        with _client(target) as client:
            views = _managed_views(client, contract_id, target.catalog, namespace)
        return DataUseContractDeployedViews(
            catalog=target.catalog,
            schema_name=namespace.name,
            views=sorted(
                name
                for name, view in views.items()
                if _owned(view, {REVISION_PROPERTY: str(revision_id)})
            ),
        )
    raise ValueError("No matching deployment connection is available")


def _destinations(
    db: Session, contract: DataUseContract, revision: DataUseContractRevision
) -> list[UnityViewSettings] | None:
    # Every approved output needs an assignment to the same physical deployment catalog.
    scope = snapshot(revision)
    if revision.revision_status != "approved" or not scope.bindings_complete:
        return None
    access_keys = {
        (item.data_product_id, item.table_asset_id)
        for item in effective_access(scope.policies)
    }
    locations = [
        AssetIdentity.model_validate(
            custom_value(item.properties, ASSET_PROPERTY)
        ).location
        for item in scope.tables
        if (item.data_product_id, item.table_asset_id) in access_keys
    ]
    source_ids = set()
    for location in locations:
        if (
            location.source_type != "databricks_unity_catalog"
            or location.source_system_id is None
        ):
            return None
        source_ids.add(location.source_system_id)
    if not source_ids:
        return None
    kind = _sharing_kind(db, contract)
    targets = []
    for source_id in sorted(source_ids):
        connection = _connection(db, source_id)
        if connection is None:
            return None
        stored, options = connection
        assignment = db.scalar(
            select(MarketplaceCatalogAssignment).where(
                MarketplaceCatalogAssignment.source_system_id == source_id,
                MarketplaceCatalogAssignment.domain_id == contract.use_case.domain_id,
                MarketplaceCatalogAssignment.sharing_kind == kind,
            )
        )
        if assignment is None or assignment.connection_identity != connection_identity(
            stored.host, stored.port, options.protocol
        ):
            return None
        targets.append(_settings(stored, options, assignment.catalog_name))
    # Different registrations can contribute views only when their assignments converge.
    if len({(item.url, item.catalog) for item in targets}) != 1:
        raise ValueError("All approved tables must share one deployment catalog")
    return targets


def _obsolete_destinations(
    db: Session,
    previous: list[dict[str, int | str]],
    target: UnityViewSettings,
    namespace: ViewNamespace,
) -> dict[tuple[str, str, str], tuple[UnityViewSettings, ViewNamespace]]:
    obsolete: dict[tuple[str, str, str], tuple[UnityViewSettings, ViewNamespace]] = {}
    for item in previous:
        previous_schema = str(item["schema"])
        if (item["url"], item["catalog"], previous_schema) == (
            target.url,
            target.catalog,
            namespace.name,
        ):
            continue
        connection = _connection(db, int(item["source_system_id"]))
        if connection is None:
            raise ValueError("Previous deployment connection is unavailable")
        stored, options = connection
        settings = _settings(stored, options, str(item["catalog"]))
        if settings.url != item["url"]:
            raise ValueError("Previous deployment connection has changed")
        owners = {
            CASE_PROPERTY: str(item["use_case_id"]),
            ACTIVITY_PROPERTY: str(item["activity_id"]),
        }
        obsolete[settings.url, settings.catalog, previous_schema] = (
            settings,
            ViewNamespace(previous_schema, owners),
        )
    return obsolete


def _recorded_schemas(db: Session, target: UnityViewSettings) -> dict[str, set[int]]:
    # Registrations that converge on this catalog share the same namespace reservations.
    records: dict[str, set[int]] = {}
    target_key = {"url": target.url, "catalog": target.catalog}
    for activity_id, receipts in db.execute(
        select(
            DataUseContract.use_case_activity_id, DataUseContract.unity_view_targets
        ).where(cast(DataUseContract.unity_view_targets, JSONB).contains([target_key]))
    ):
        for receipt in receipts or []:
            if "activity_id" in receipt and all(
                receipt.get(k) == v for k, v in target_key.items()
            ):
                schema = str(receipt["schema"])
                records.setdefault(schema, set()).add(activity_id)
    return records


def _client(settings: UnityViewSettings) -> httpx.Client:
    # Authorize only the selected registration and never follow redirects with its credential.
    return httpx.Client(
        base_url=settings.url + "/api/2.1/unity-catalog",
        headers={"Authorization": f"Bearer {settings.token}"} if settings.token else {},
        timeout=10,
        trust_env=False,
        verify=outbound_tls_context(),
        follow_redirects=False,
    )


def _execute_view_ddl(settings: UnityViewSettings, statement: str) -> None:
    # Run the approved projection on the registration's own Databricks warehouse.
    endpoint = urlsplit(settings.url)
    if not endpoint.hostname or not settings.token:
        raise ValueError("Databricks view deployment requires a workspace credential")
    options = UnityCatalogConnectionOptions(sql_warehouse_id=settings.warehouse_id)
    with closing(
        RuntimeSqlClient(
            endpoint.hostname, endpoint.port or 443, SecretStr(settings.token), options
        )
    ) as sql:
        sql.execute_view_ddl(statement)


def _publish(
    client: httpx.Client,
    contract_id: int,
    catalog: str,
    views: dict[str, dict[str, object]],
    *,
    namespace: ViewNamespace,
    execute_ddl: Callable[[str], None] | None = None,
    reserve: Callable[[], None] | None = None,
) -> None:
    # Validate all names and live destination objects before the first remote mutation.
    schema = namespace.name
    if any(
        len(name) > IDENTIFIER_LIMIT or not re.fullmatch(r"[a-z0-9_]+", name)
        for name in (schema, *views)
    ):
        raise DeploymentNameCollision("Generated Unity Catalog identifier is invalid")
    if _request(client, "GET", "/catalogs/" + quote(catalog, safe="")) is None:
        raise ValueError("Configured deployment catalog does not exist")
    schema_path = _schema_path(catalog, schema)
    stored_schema = _request(client, "GET", schema_path)
    if stored_schema is not None and not _owned(stored_schema, namespace.owners):
        raise DeploymentNameCollision(
            "Target schema is not managed by the expected owner"
        )
    current_views = {}
    existing = (
        _managed_views(client, contract_id, catalog, namespace) if stored_schema else {}
    )
    for name, view in views.items():
        properties = view["properties"]
        assert isinstance(properties, dict)
        owners = {
            key: str(properties[key])
            for key in (
                CONTRACT_PROPERTY,
                *namespace.owners,
                PRODUCT_PROPERTY,
                TABLE_PROPERTY,
            )
        }
        current = (
            _request(client, "GET", _table_path(f"{catalog}.{schema}.{name}"))
            if stored_schema
            else None
        )
        if current is not None and (
            not _owns_view(current, contract_id, namespace, name)
            or not _owned(current, owners)
        ):
            raise DeploymentNameCollision(
                "Target view name is occupied by an unexpected object"
            )
        current_views[name] = current
    if reserve is not None:
        reserve()
    if stored_schema is None:
        stored_schema = _request(
            client,
            "POST",
            "/schemas",
            {
                "catalog_name": catalog,
                "name": schema,
                "properties": namespace.owners,
            },
        )
    if stored_schema is None or not _owned(stored_schema, namespace.owners):
        raise DeploymentNameCollision(
            "Target schema is not managed by the expected owner"
        )
    # Revision markers let retries resume; use Databricks SQL rather than its table registration API.
    for name, view in views.items():
        path = _table_path(f"{catalog}.{schema}.{name}")
        current = current_views[name]
        if current is not None and _matches_view(
            current, view, databricks=execute_ddl is not None
        ):
            continue
        if current is not None:
            _remove_view(client, contract_id, catalog, namespace, name, current)
        if execute_ddl is not None:
            properties = view["properties"]
            query = view["view_definition"]
            assert isinstance(properties, dict) and isinstance(query, str)
            qualified = ".".join(map(_identifier, (catalog, schema, name)))
            markers = ", ".join(
                f"'{key}' = '{int(value)}'" for key, value in properties.items()
            )
            execute_ddl(f"CREATE VIEW {qualified} TBLPROPERTIES ({markers}) AS {query}")
        else:
            _request(client, "POST", "/tables", view)
        stored = _request(client, "GET", path)
        if stored is None or not _matches_view(
            stored, view, databricks=execute_ddl is not None
        ):
            raise ValueError(
                "Unity Catalog did not confirm the approved view definition"
            )
    for name in sorted(existing.keys() - views.keys()):
        _remove_view(client, contract_id, catalog, namespace, name, existing[name])
    if _managed_views(client, contract_id, catalog, namespace).keys() != views.keys():
        raise ValueError("Unity Catalog did not confirm the approved view inventory")


class DeploymentSuperseded(Exception):
    """The worker no longer owns the approved deployment."""


def _due(now: datetime):
    # Recover crashed claims only after their lease is stale, and respect scheduled retries.
    contract = DataUseContract
    return and_(
        contract.effective_revision_id.is_not(None),
        contract.effective_revision_id.is_distinct_from(
            contract.implemented_revision_id
        ),
        contract.status.in_(("approved", "implemented")),
        ~contract.deletion_pending,
        or_(
            and_(
                contract.deployment_state.in_(("queued", "retry_scheduled")),
                contract.deployment_next_attempt_at <= now,
            ),
            and_(
                contract.deployment_state == "deploying",
                contract.deployment_lease_until <= now,
            ),
        ),
    )


def _failure_code(error: Exception) -> tuple[str, bool]:
    # Persist only stable error codes. Provider diagnostics can contain confidential scope.
    if isinstance(error, DeploymentNameCollision):
        return "name_collision", False
    if isinstance(error, DeploymentNamespaceBusy):
        return "catalog_unavailable", True
    if isinstance(error, httpx.TransportError):
        return "catalog_unreachable", True
    if isinstance(error, RuntimeQueryError):
        if error.code in {"authentication_failed", "permission_denied"}:
            return "catalog_permission", False
        if error.code in {"timeout", "cancelled"}:
            return "catalog_unavailable", True
        return "invalid_destination", False
    if isinstance(error, httpx.HTTPStatusError):
        code = error.response.status_code
        if code in {408, 409, 429} or code >= 500:
            return "catalog_unavailable", True
        if code in {401, 403}:
            return "catalog_permission", False
        if 400 <= code < 500:
            return "invalid_destination", False
    if isinstance(error, ValueError):
        return "invalid_destination", False
    return "deployment_error", True


def deploy_pending(db: Session, contract_id: int) -> None:
    # A session-level fence serializes remote writes even if a lease expires mid-call.
    engine = db.get_bind().engine
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        fence = AdvisoryLock.acquire(connection, deployment_lock_name(contract_id))
        if fence is None:
            return
        try:
            _run_deployment(db, contract_id, fence)
        finally:
            fence.release()


def _run_deployment(db: Session, contract_id: int, fence: AdvisoryLock) -> None:
    # Reserve the approved revision and commit before calling Unity Catalog.
    contract = db.scalar(
        select(DataUseContract)
        .where(DataUseContract.id == contract_id, _due(deployment_now()))
        .with_for_update(skip_locked=True)
        .execution_options(populate_existing=True)
    )
    if contract is None or contract.effective_revision_id is None:
        db.rollback()
        return
    revision_id = contract.effective_revision_id
    attempt = contract.deployment_attempts + 1
    contract.deployment_attempts = attempt
    contract.deployment_state = "deploying"
    contract.deployment_next_attempt_at = None
    contract.deployment_lease_until = deployment_now() + timedelta(minutes=2)
    contract.deployment_error = None
    db.commit()

    def current_claim() -> DataUseContract:
        # Reject obsolete workers before changing remote data or advancing the implemented pointer.
        if not fence.owned():
            raise DeploymentSuperseded()
        current = _locked_contract(db, contract_id)
        if (
            current is None
            or current.deletion_pending
            or current.effective_revision_id != revision_id
            or current.deployment_state != "deploying"
            or current.deployment_attempts != attempt
        ):
            raise DeploymentSuperseded()
        return current

    def renew_claim() -> None:
        # Recheck the revision before each external mutation, with no row locks held during HTTP.
        claim = current_claim()
        claim.deployment_lease_until = deployment_now() + timedelta(minutes=2)
        db.commit()

    def fence_write(request: httpx.Request) -> None:
        if request.method != "GET":
            renew_claim()

    def execute_ddl(target: UnityViewSettings, statement: str) -> None:
        renew_claim()
        _execute_view_ddl(target, statement)

    try:
        contract = current_claim()
        revision = db.get(DataUseContractRevision, revision_id)
        if revision is None:
            raise ValueError("Approved revision is unavailable")
        if snapshot(revision).bundles:
            # Bundle scopes are never routed through SQL or whole-volume privileges.
            contract.deployment_state = "blocked"
            contract.deployment_error = UNSUPPORTED_BUNDLE_DEPLOYMENT
            contract.deployment_lease_until = None
            db.commit()
            return
        plan = _destinations(db, contract, revision)
        if plan is None:
            contract.deployment_state = "blocked"
            contract.deployment_error = "missing_destination"
            contract.deployment_lease_until = None
            db.commit()
            return
        targets = plan
        if any(t.uses_databricks_sql and not t.warehouse_id for t in targets):
            raise ValueError("Databricks view deployment requires a SQL warehouse")
        previous = [
            item for item in contract.unity_view_targets or [] if "activity_id" in item
        ]
        activity = contract.use_case_activity
        activity_name, activity_id = activity.name, activity.id
        case_name, case_id = contract.use_case.name, activity.use_case_id
        target = targets[0]
        with ExitStack() as stack:
            # Different contracts targeting this catalog must agree on shared schema reservations.
            catalog_lock = AdvisoryLock.acquire(
                fence.connection, f"duc-view-catalog:{target.url}:{target.catalog}"
            )
            if catalog_lock is None:
                raise DeploymentNamespaceBusy()
            stack.callback(catalog_lock.release)
            records = _recorded_schemas(db, target)
            # Detach immutable evidence so provider calls do not hold a database transaction.
            db.expunge(revision)
            db.commit()
            client = stack.enter_context(_client(target))
            client.event_hooks["request"].append(fence_write)
            namespace = _select_namespace(
                client,
                target.catalog,
                case_name,
                activity_name,
                case_id,
                activity_id,
                records,
            )
            obsolete = _obsolete_destinations(db, previous, target, namespace)
            db.commit()
            receipts = [destination.receipt(namespace) for destination in targets]

            def reserve() -> None:
                # Keep the physical destination on record if the worker stops midway through writing.
                claim = current_claim()
                claim.unity_view_targets = [
                    *previous,
                    *(receipt for receipt in receipts if receipt not in previous),
                ]
                db.commit()

            views = _views(revision, target, client, namespace)
            for registration in targets[1:]:
                source_client = stack.enter_context(_client(registration))
                compiled = _views(revision, registration, source_client, namespace)
                if views.keys() & compiled.keys():
                    raise DeploymentNameCollision(
                        "Requested tables generate duplicate view names"
                    )
                views.update(compiled)
            # Verify new destinations before removing previous managed views.
            _publish(
                client,
                contract_id,
                target.catalog,
                views,
                namespace=namespace,
                execute_ddl=partial(execute_ddl, target)
                if target.uses_databricks_sql
                else None,
                reserve=reserve,
            )
            for target, old_namespace in obsolete.values():
                client = stack.enter_context(_client(target))
                client.event_hooks["request"].append(fence_write)
                old_schema = _request(
                    client, "GET", _schema_path(target.catalog, old_namespace.name)
                )
                if old_schema is None:
                    continue
                if not _owned(old_schema, old_namespace.owners):
                    raise DeploymentNameCollision(
                        "Previous deployment schema has unexpected ownership"
                    )
                for name, view in _managed_views(
                    client, contract_id, target.catalog, old_namespace
                ).items():
                    _remove_view(
                        client, contract_id, target.catalog, old_namespace, name, view
                    )
                if _managed_views(client, contract_id, target.catalog, old_namespace):
                    raise ValueError(
                        "Unity Catalog did not confirm removal of superseded views"
                    )
        contract = current_claim()
        contract.unity_view_targets = receipts
        contract.implemented_revision_id = revision_id
        contract.deployment_state = "deployed"
        contract.deployment_lease_until = None
        if contract.status == "approved":
            contract.status = "implemented"
        db.commit()
    except DeploymentSuperseded:
        db.rollback()
    except Exception as error:
        db.rollback()
        try:
            contract = current_claim()
        except DeploymentSuperseded:
            db.rollback()
            return
        code, retry = _failure_code(error)
        contract.deployment_state = "retry_scheduled" if retry else "blocked"
        contract.deployment_error = code
        contract.deployment_lease_until = None
        if retry:
            contract.deployment_next_attempt_at = deployment_now() + timedelta(
                seconds=min(900, 15 * 2 ** min(attempt - 1, 6))
            )
        db.commit()
        logger.warning(
            "Unity Catalog deployment for contract %s failed (%s)", contract_id, code
        )


def _deploy_batch() -> None:
    # Process due claims independently so a failed contract never stops the batch.
    with SessionLocal() as db:
        ids = list(
            db.scalars(
                select(DataUseContract.id)
                .where(_due(deployment_now()))
                .order_by(
                    DataUseContract.deployment_next_attempt_at, DataUseContract.id
                )
                .limit(50)
            )
        )
    for contract_id in ids:
        with SessionLocal() as db:
            try:
                bind_audit_context(db, AuditContext.for_system("background-worker"))
                deploy_pending(db, contract_id)
            except Exception as error:
                logger.warning(
                    "Unity Catalog deployment for contract %s failed (%s)",
                    contract_id,
                    type(error).__name__,
                )


@asynccontextmanager
async def unity_view_lifespan() -> AsyncIterator[None]:
    # Approved revisions are durable work; the poller can resume after an interruption.
    stop = asyncio.Event()

    async def run() -> None:
        while not stop.is_set():
            try:
                await asyncio.to_thread(_deploy_batch)
            except Exception as error:
                logger.warning(
                    "Unity Catalog deployment polling failed (%s)", type(error).__name__
                )
            try:
                await asyncio.wait_for(stop.wait(), timeout=10)
            except TimeoutError:
                pass

    task = asyncio.create_task(run())
    try:
        yield
    finally:
        stop.set()
        await task
