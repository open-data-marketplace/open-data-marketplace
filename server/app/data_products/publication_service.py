"""One checked publication workflow serves API, MCP and the native assistant."""

import hashlib
import json
from collections.abc import Iterator
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

import yaml
from fastapi import HTTPException
from pydantic import JsonValue, TypeAdapter, ValidationError
from sqlalchemy import ColumnElement, Integer, cast, func, select
from sqlalchemy.exc import DatabaseError, IntegrityError
from sqlalchemy.orm import Session

from app.assets.access import can_manage_data_asset
from app.assets.model import (
    Asset,
    AssetRelationship,
    AssetRelationshipType,
)
from app.assets.service import stage_asset_description
from app.audit.service import set_audit_actor
from app.authorization import policy
from app.authorization.contribution_catalogue import ContributionAction
from app.authorization.principal import AgentPrincipal, ApplicationPrincipal
from app.authorization.principal import PublicationPrincipal as Principal
from app.core.database.errors import INVARIANT_CONFLICT_STATES, sqlstate
from app.data_products import okf_assets, ownership_transfer
from app.data_products.contributions import (
    product_contribution_decision,
    require_product_contribution,
)
from app.data_products.declaration_errors import (
    DeclarationIssue,
    declaration_error,
    pointer,
)
from app.data_products.membership import (
    lock_membership_assets,
    require_asset_domain,
    require_membership_retention,
    stage_memberships,
)
from app.data_products.model import (
    DataProduct,
    DataProductAsset,
    DataProductFamily,
    DataProductOwnershipTask,
    DataProductRelease,
)
from app.data_products.odps_validation import (
    SCHEMA_SHA256,
    parse_declaration,
    validate_profile,
)
from app.data_products.publication_declaration import (
    extension,
    extension_path,
    invalid,
    mapping_path,
    qualified_name_key,
    text,
)
from app.data_products.publication_declaration import (
    set_asset_change_motivation as set_asset_change_motivation,
)
from app.data_products.publication_schema_evidence import (
    column_parent as column_parent,
)
from app.data_products.publication_schema_evidence import (
    complete_schema_outputs as complete_schema_outputs,
)
from app.data_products.publication_schema_evidence import (
    qualified_name_snapshot,
    schema_snapshot,
    validate_schema_evidence,
)
from app.data_products.publication_schemas import (
    POLICY_VERSION,
    PROFILE,
    AffectedMajor,
    Channel,
    ComparedRelease,
    CompatibilityReport,
    DriftResponse,
    OutputElement,
    PortProfile,
    ProgrammaticPortProfile,
    ProgrammaticRootProfile,
    PublicationApprovalRequirements,
    PublicationAssetReference,
    PublicationMembershipChanges,
    PublicationOwnerReference,
    PublicationRequest,
    PublicationValidation,
    PublishRequest,
    ReleaseChange,
    ReleaseHistoryPage,
    ReleasePage,
    ReleaseProvenance,
    ReleaseResponse,
    ReleaseSummary,
    RootProfile,
    UiPublicationRequest,
    semantic_version,
)
from app.data_products.publication_ui import build_ui_publication
from app.data_products.release_compatibility import (
    SCHEMA_ATTRIBUTES,
    compare_metadata_release,
    compare_release,
    document_changes,
    element_parent_key,
    normalize_schema_facts,
    same_schema_value,
    snapshot_asset_ids,
)
from app.data_products.review import enqueue_review
from app.data_products.schemas import DataProductResponse, DataProductWrite
from app.data_products.status import require_status_transition
from app.domains.model import Domain
from app.external_agents.permissions import require_tool
from app.semantic_index.indexing import catalogue
from app.semantic_index.model import SemanticEntityType
from app.users.model import User

PRODUCT_TYPE = TypeAdapter(
    Literal["source-system aligned", "subject-oriented", "use case-specific"]
)
LIMITATIONS = [
    "Immutable catalog evidence does not preserve an old physical schema when live Assets are shared.",
    "Catalog drift checks cannot detect physical changes not yet discovered by connectors.",
    "Publication does not provision access, create lineage or upgrade existing consumer contracts.",
]

OKF_LIMITATION = (
    "OKF validation evidence and knowledge content compatibility were not assessed."
)


@contextmanager
def publication_operation(db: Session) -> Iterator[None]:
    # Generation and nested writes belong to the caller's transaction, including unexpected failures.
    completed = False
    try:
        yield
        completed = True
    except DatabaseError as exc:
        if (
            not isinstance(exc, IntegrityError)
            and sqlstate(exc) not in INVARIANT_CONFLICT_STATES
        ):
            raise
        raise declaration_error(
            "Product operation conflicts with current catalogue state",
            "PUBLICATION_CONFLICT",
            status=409,
        ) from None
    finally:
        if not completed:
            db.rollback()


def lock_product(product_id: int, db: Session) -> DataProduct:
    # All publication-related writers acquire the Family before its major entry.
    product = db.get(DataProduct, product_id)
    if product is None:
        raise HTTPException(404, "Data product not found")
    db.get(DataProductFamily, product.family_id, with_for_update=True)
    product = db.get(
        DataProduct, product_id, with_for_update=True, populate_existing=True
    )
    if product is None:
        raise HTTPException(404, "Data product not found")
    return product


@dataclass
class AssetDescriptionIntent:
    # A resolved intent retains the live before value, including explicit null, independently of snapshots.
    asset: Asset
    before: str | None
    after: str | None
    path: str


@dataclass
class Plan:
    document: dict[str, JsonValue]
    root: RootProfile
    owner: User
    family_public_id: str
    version: str
    target: DataProduct | None
    predecessor: DataProduct | None
    family: DataProductFamily | None
    outputs: dict[str, tuple[OutputElement, Asset]]
    snapshot: dict[str, JsonValue]
    previous_release: DataProductRelease | None
    evidence_issues: list[DeclarationIssue]
    comparison: CompatibilityReport
    existing_release: DataProductRelease | None = None
    description_intents: list[AssetDescriptionIntent] = dataclass_field(
        default_factory=list
    )


def profile_errors(error: ValidationError, path: str) -> HTTPException:
    return declaration_error(
        "Declaration does not satisfy Marketplace profile v1",
        "PUBLICATION_PROFILE",
        issues=[
            DeclarationIssue(
                code="PUBLICATION_PROFILE",
                path=path.rstrip("/") + pointer(issue["loc"]),
                message=f"Profile constraint: {issue['type']}",
            )
            for issue in error.errors(include_input=False, include_context=False)[:50]
        ],
    )


def content_hash(value: dict[str, JsonValue]) -> str:
    # Hash normalized evidence, independent of submitted YAML whitespace or JSON key order.
    try:
        canonical = json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )
    except ValueError:
        raise invalid("Publication evidence requires finite JSON values") from None
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def next_major_version(product: DataProduct) -> str:
    # A successor advances the selected major entry, regardless of its patch or minor release.
    return f"{product.major_version + 1}.0.0"


def require_successor_predecessor(
    product_id: int,
    db: Session,
    actor: Principal,
    *,
    publish: bool = True,
    draft: bool = False,
) -> DataProduct:
    # Every creation adapter serializes on the same family and refuses a duplicate immediate successor.
    predecessor = readable_product(product_id, db, actor)
    require_publisher(db, actor, predecessor.domain_id, publish=publish, draft=draft)
    predecessor = lock_product(predecessor.id, db)
    # Authentication may have an older repeatable-read snapshot than this locked Product's current release.
    if (
        predecessor.current_published_version is None
        or db.scalar(
            select(DataProductRelease.id)
            .where(
                DataProductRelease.data_product_id == predecessor.id,
                DataProductRelease.version == predecessor.current_published_version,
            )
            .with_for_update()
        )
        is None
    ):
        raise invalid(
            "Select a predecessor with a current published release",
            "PREDECESSOR_NOT_PUBLISHED",
            "/predecessor_id",
            status=409,
        )
    existing = db.scalar(
        select(DataProduct)
        .where(
            DataProduct.family_id == predecessor.family_id,
            DataProduct.environment == predecessor.environment,
            DataProduct.major_version == predecessor.major_version + 1,
        )
        .with_for_update()
    )
    if existing is not None:
        raise HTTPException(
            409,
            {
                "code": "SUCCESSOR_EXISTS",
                "message": "The immediate successor already exists. Open that proposal or select the latest eligible published predecessor.",
                "existing_successor": {
                    "id": existing.id,
                    "name": existing.name,
                    "url": f"/#products/{existing.id}",
                    "status": existing.status,
                }
                if isinstance(actor, User) or existing.domain_id == actor.domain_id
                else None,
            },
        )
    return predecessor


def require_application_permission(
    actor: ApplicationPrincipal, permission: str, domain_id: int
) -> None:
    # Admin-assigned application publication capability is exact-domain and never an MCP or user role.
    if actor.domain_id != domain_id or permission not in actor.permissions:
        raise HTTPException(
            403,
            "Application publication requires its assigned Data Domain and publication capability",
        )


def require_publisher(
    db: Session, actor: Principal, domain_id: int, *, publish: bool, draft: bool = False
) -> None:
    if isinstance(actor, User) and actor.is_disabled:
        raise HTTPException(401, "Not authenticated")
    if isinstance(actor, ApplicationPrincipal):
        require_application_permission(
            actor,
            "data_product_create_publication_draft"
            if draft
            else (
                "data_product_publish"
                if publish
                else "data_product_validate_publication"
            ),
            domain_id,
        )
        return
    if isinstance(actor, AgentPrincipal):
        require_tool(
            actor,
            "data_product_publish" if publish else "data_product_validate_publication",
            None,
        )
    if not policy.can_publish_data_product(db, actor, domain_id):
        raise HTTPException(403, "Publication requires domain publication authority")


def resolve_owner(
    document: dict[str, JsonValue],
    root: RootProfile,
    db: Session,
    actor: Principal,
    *,
    nominating: bool,
    reference: str | None = None,
    reference_path: str | None = None,
) -> User:
    if reference is None:
        # Steward declarations and historical receipts retain their standard team-member references.
        team = document.get("team")
        members = team.get("members") if isinstance(team, dict) else None
        owner_members = (
            [
                (index, member)
                for index, member in enumerate(members)
                if isinstance(member, dict) and member.get("role") == "owner"
            ]
            if isinstance(members, list)
            else []
        )
        if len(owner_members) != 1:
            raise invalid(
                "Declare exactly one human team member as owner",
                "OWNER_REFERENCE",
                "/team/members",
            )
        index, member = owner_members[0]
        reference_path = f"/team/members/{index}/username"
        reference = text(member, "username", path=reference_path)
    column = User.username if root.owner_reference_kind == "username" else User.email
    owners = list(
        db.scalars(
            select(User).where(column.collate("C") == reference).with_for_update()
        )
    )
    if len(owners) != 1 or owners[0].is_disabled:
        raise invalid(
            f"No unique enabled owner was found for this {root.owner_reference_kind}. Check the reference against an existing user account.",
            "OWNER_REFERENCE",
            reference_path or "/customProperties",
        )
    owner = owners[0]
    if nominating:
        require_owner_nomination(owner, actor)
    return owner


def publication_root(
    document: dict[str, JsonValue],
    actor: Principal,
    *,
    programmatic: bool,
    trusted_domain_id: int | None = None,
) -> tuple[RootProfile, str | None, str | None]:
    # Only an authenticated application can supply an omitted Data Domain; the declaration cannot widen its scope.
    value = extension(document.get("customProperties"))
    path = extension_path(document.get("customProperties"), "/customProperties")
    legacy = (
        value.get("owner_reference_kind") in ("username", "email")
        and "owner_email_reference_kind" not in value
        and isinstance(document.get("team"), dict)
        and "domain_id" in value
    )
    if legacy or (
        not programmatic
        and "owner_email_reference_kind" not in value
        and value.get("owner_reference_kind") in ("username", "email")
    ):
        validate_profile(value, "root", path)
        return RootProfile.model_validate(value), None, None
    try:
        submitted = ProgrammaticRootProfile.model_validate(value)
    except ValidationError as exc:
        raise declaration_error(
            "Provide a valid publication profile with exactly one owner_reference_kind (username) or owner_email_reference_kind (email address).",
            "PUBLICATION_PROFILE",
            issues=[
                DeclarationIssue(
                    code="PUBLICATION_PROFILE",
                    path=path + pointer(issue["loc"]),
                    message=issue["msg"],
                )
                for issue in exc.errors(include_input=False, include_context=False)
            ],
        ) from None
    validate_profile(value, "programmatic_root", path)
    domain_id = submitted.domain_id
    if domain_id is None and not programmatic:
        # A steward retry of original application YAML uses the selected Product, not a rewritten declaration.
        domain_id = trusted_domain_id
    if isinstance(actor, ApplicationPrincipal):
        if domain_id is not None and domain_id != actor.domain_id:
            raise invalid(
                "The declared Data Domain does not match the external application's assigned Data Domain.",
                "ASSET_DOMAIN",
                path + "/domain_id",
            )
        domain_id = actor.domain_id
    if domain_id is None:
        raise invalid(
            "Provide domain_id when publishing without an external application token.",
            "DOMAIN_REFERENCE",
            path + "/domain_id",
        )
    email = submitted.owner_email_reference_kind is not None
    reference = (
        submitted.owner_email_reference_kind
        if email
        else submitted.owner_reference_kind
    )
    field = "owner_email_reference_kind" if email else "owner_reference_kind"
    root = RootProfile.model_validate(
        {
            **submitted.model_dump(
                exclude={field, "owner_reference_kind", "owner_email_reference_kind"}
            ),
            "domain_id": domain_id,
            "owner_reference_kind": "email" if email else "username",
        }
    )
    return root, reference, path + "/" + field


def require_owner_nomination(owner: User, actor: Principal) -> None:
    # Machine publishers can nominate a human but can never acknowledge ownership for that person.
    if isinstance(actor, ApplicationPrincipal):
        require_application_permission(
            actor, "data_product_publish.nominate_owner", actor.domain_id
        )
    elif isinstance(actor, AgentPrincipal):
        require_tool(actor, "data_product_publish", "nominate_owner")
    elif (
        isinstance(actor, User)
        and not policy.can_transfer_data_product_ownership(actor)
        and actor.id != owner.id
    ):
        raise HTTPException(403, "You can only nominate yourself as owner")


def resolve_asset(
    db: Session, actor: Principal, root: RootProfile, mapping: OutputElement
) -> Asset:
    # Binary equality is deliberate: the catalog's broader collation is not declaration identity.
    statement = select(Asset).where(
        Asset.external_qualified_name.collate("C") == mapping.qualified_name
    )
    if isinstance(actor, AgentPrincipal | ApplicationPrincipal):
        # Foreign and missing Qualified Names have the same resolution result for scoped credentials.
        statement = statement.where(Asset.effective_domain_id == actor.domain_id)
    assets = list(db.scalars(statement.order_by(Asset.id)))
    if len(assets) != 1 or (
        isinstance(actor, AgentPrincipal | ApplicationPrincipal)
        and assets[0].effective_domain_id != actor.domain_id
    ):
        raise invalid(
            "The Qualified Name was not found or is ambiguous in the catalog. Copy the exact Qualified Name from an existing, available Asset.",
            "QUALIFIED_NAME",
        )
    asset = assets[0]
    if asset.external_qualified_name != mapping.qualified_name:
        raise HTTPException(409, "Mapped Asset identity changed; retry publication")
    if isinstance(actor, AgentPrincipal | ApplicationPrincipal):
        source = asset.source_system
        if (
            source is None
            or asset.effective_domain_id != root.domain_id
            or not source.is_active
        ):
            raise invalid(
                "The Asset must belong to the publisher's Data Domain and have an active Source System.",
                "ASSET_DOMAIN",
            )
    if (
        asset.status != "active"
        or not asset.asset_type.is_active
        or asset.asset_type.code != mapping.kind
    ):
        raise invalid(
            "The catalog Asset and its type must be active, and its type must match the declared kind. Check the selected Qualified Name and Asset status.",
            "ASSET_UNAVAILABLE",
        )
    if asset.source_system is not None and not asset.source_system.is_active:
        raise invalid("Mapped Asset Source System must be active")
    return asset


def port_profile(
    port: dict[str, JsonValue], path: str = "/", *, programmatic: bool = False
) -> PortProfile | ProgrammaticPortProfile:
    # Every output and dependency uses the same explicit, bounded Marketplace mapping contract.
    try:
        value = extension(
            port.get("customProperties"), path.rstrip("/") + "/customProperties"
        )
        if programmatic:
            elements = value.get("elements")
            if isinstance(elements, list):
                for index, element in enumerate(elements):
                    if isinstance(element, dict) and element.get("kind") not in (
                        "table",
                        *okf_assets.BUNDLE_TYPES,
                    ):
                        raise invalid(
                            "Programmatic publication supports tables and OKF volumes or directories.",
                            "ASSET_TYPE_UNSUPPORTED",
                            extension_path(
                                port.get("customProperties"),
                                path.rstrip("/") + "/customProperties",
                            )
                            + f"/elements/{index}/kind",
                        )
        validate_profile(
            value,
            "programmatic_port" if programmatic else "port",
            extension_path(
                port.get("customProperties"), path.rstrip("/") + "/customProperties"
            ),
        )
        return (
            ProgrammaticPortProfile.model_validate(value)
            if programmatic
            else PortProfile.model_validate(value)
        )
    except ValidationError as exc:
        raise profile_errors(
            exc,
            extension_path(
                port.get("customProperties"), path.rstrip("/") + "/customProperties"
            ),
        ) from None


def lock_declaration_assets(
    document: dict[str, JsonValue],
    db: Session,
    family_id: int | None,
    historical_asset_ids: set[int] | None = None,
    *,
    programmatic: bool = False,
) -> None:
    # Resolve identifiers without locks, then acquire all existing Family claims and declared Assets in ID order.
    qualified_names: set[str] = set()
    for field in ("outputPorts", "inputPorts"):
        ports = document.get(field, [])
        if not isinstance(ports, list) or len(ports) > 50:
            raise invalid("Declare at most 50 ports per direction")
        count = 0
        for index, port in enumerate(ports):
            if not isinstance(port, dict):
                raise invalid("Port must be an object")
            profile = port_profile(port, f"/{field}/{index}", programmatic=programmatic)
            count += len(profile.elements)
            if count > 500:
                raise invalid("A declaration supports at most 500 schema elements")
            qualified_names.update(
                element.qualified_name for element in profile.elements
            )
    asset_ids = list(
        db.scalars(
            select(Asset.id).where(
                Asset.external_qualified_name.collate("C").in_(qualified_names)
            )
        )
    )
    lock_membership_assets(
        db,
        family_ids=[family_id] if family_id is not None else [],
        asset_ids=sorted(set(asset_ids) | (historical_asset_ids or set())),
    )


def port_mappings(
    document: dict[str, JsonValue],
    field: str,
    db: Session,
    actor: Principal,
    root: RootProfile,
    *,
    programmatic: bool = False,
) -> dict[str, tuple[OutputElement, Asset]]:
    ports = document.get(field, [])
    if (
        not isinstance(ports, list)
        or (field == "outputPorts" and not ports)
        or len(ports) > 50
    ):
        raise invalid("Declare between one and 50 output ports; inputs are optional")
    result: dict[str, tuple[OutputElement, Asset]] = {}
    names: set[str] = set()
    qnames: set[str] = set()
    okf_output = root.data_format == "unstructured" and field == "outputPorts"
    for index, port in enumerate(ports):
        path = f"/{field}/{index}"
        if not isinstance(port, dict):
            raise invalid("Port must be an object", path=path)
        name = text(port, "name")
        if "/" in name or name in names:
            raise invalid(
                "Port names must be unique and contain no slash",
                "DUPLICATE_MAPPING",
                path + "/name",
            )
        names.add(name)
        profile = (
            port_profile(port, path, programmatic=programmatic)
            if programmatic
            else port_profile(port, path)
        )
        local = {element.logical_name: element for element in profile.elements}
        for element_index, element in enumerate(profile.elements):
            element_path = (
                extension_path(port.get("customProperties"), path + "/customProperties")
                + f"/elements/{element_index}"
            )
            if okf_output:
                if (
                    element.kind not in okf_assets.BUNDLE_TYPES
                    or element.format != "okf"
                    or element.entry_point != okf_assets.MARKERS[0]
                    or element.validation_evidence != okf_assets.MARKERS[1]
                    or element.schema_assertions
                    or element.parent is not None
                ):
                    raise invalid(
                        "Unstructured outputs require an OKF volume or directory with both marker references",
                        path=element_path,
                    )
            elif element.kind in okf_assets.BUNDLE_TYPES or any(
                value is not None
                for value in (
                    element.format,
                    element.entry_point,
                    element.validation_evidence,
                )
            ):
                raise invalid(
                    "OKF mappings are supported only in unstructured outputs",
                    path=element_path,
                )
            if (
                not programmatic and "/" in element.logical_name
            ) or element.qualified_name in qnames:
                raise invalid(
                    "Output logical names contain no slash and Qualified Names must be unique",
                    "DUPLICATE_MAPPING",
                    element_path,
                )
            qnames.add(element.qualified_name)
            if programmatic:
                # Stable internal keys keep label edits and duplicate labels out of identity and compatibility checks.
                element = element.model_copy(
                    update={"logical_name": qualified_name_key(element.qualified_name)}
                )
            try:
                asset = resolve_asset(db, actor, root, element)
            except HTTPException as exc:
                if isinstance(exc.detail, dict):
                    for issue in exc.detail.get("issues", []):
                        issue["path"] = element_path + "/qualified_name"
                    raise
                raise declaration_error(
                    "Mapped Asset is unavailable or unauthorized",
                    "ASSET_AUTHORIZATION",
                    element_path + "/qualified_name",
                    status=exc.status_code,
                ) from None
            if element.kind in {"column", "field"}:
                parent = local.get(element.parent or "")
                if parent is None and element.kind == "column" and element.parent:
                    # A projected column names its real parent without exposing sibling columns.
                    if column_parent(db, asset).name != element.parent:
                        raise invalid(
                            "Projected column parent must match its catalog table/view name",
                            "ASSET_CONTAINMENT",
                            element_path + "/parent",
                        )
                elif parent is None or parent.kind not in {
                    "table",
                    "view",
                    "collection",
                }:
                    raise invalid(
                        "Each column requires an explicitly mapped table/view parent",
                        "ASSET_CONTAINMENT",
                        element_path + "/parent",
                    )
            elif element.parent is not None:
                raise invalid(
                    "Table/view outputs have no logical parent",
                    "ASSET_CONTAINMENT",
                    element_path + "/parent",
                )
            result[f"{name}/{element.logical_name}"] = (element, asset)
        if len(result) > 500:
            raise invalid("A declaration supports at most 500 schema elements")
    for key, (element, asset) in result.items():
        if element.parent:
            parent_mapping = result.get(key.split("/", 1)[0] + "/" + element.parent)
            if parent_mapping is None:
                continue
            parent_asset = parent_mapping[1]
            if (
                db.scalar(
                    select(AssetRelationship.id)
                    .join(AssetRelationshipType)
                    .where(
                        AssetRelationshipType.code == "contains",
                        AssetRelationship.source_asset_id == parent_asset.id,
                        AssetRelationship.target_asset_id == asset.id,
                    )
                )
                is None
            ):
                raise invalid(
                    "Logical parent must match existing catalog containment",
                    "ASSET_CONTAINMENT",
                    mapping_path(document, key, field) + "/parent",
                )
    if field == "outputPorts":
        # Outputs are Product memberships; upstream inputs may legitimately come from other domains.
        require_asset_domain(
            db,
            root.domain_id,
            [asset for _mapping, asset in result.values()],
            path="/outputPorts",
        )
    return result


def asset_description_intents(
    document: dict[str, JsonValue],
    mappings: dict[str, tuple[OutputElement, Asset]],
    db: Session,
    actor: Principal,
    direction: str,
) -> list[AssetDescriptionIntent]:
    # Existing catalog descriptions never imply an update; only an explicitly present profile field does.
    intents = []
    for name, (mapping, asset) in mappings.items():
        if "description" not in mapping.model_fields_set:
            continue
        path = mapping_path(document, name, direction) + "/description"
        if isinstance(actor, ApplicationPrincipal) or not can_manage_data_asset(
            db, actor, asset
        ):
            raise declaration_error(
                "Asset description updates require independent Asset metadata permission (Data Engineer, Data Custodian or administrator); publication-only applications and agents cannot edit catalog metadata",
                "ASSET_DESCRIPTION_AUTHORIZATION",
                path,
                status=403,
            )
        value = mapping.description
        # Blank strings and YAML null share the catalog's existing SQL NULL empty representation.
        after = None if value is None or not value.strip() else value
        intents.append(AssetDescriptionIntent(asset, asset.description, after, path))
    return intents


def description_changes(intents: list[AssetDescriptionIntent]) -> list[ReleaseChange]:
    # Only real stored-value changes belong to the release's metadata history and Asset audit receipts.
    return [
        ReleaseChange(
            code="ASSET_DESCRIPTION_CHANGED",
            path=intent.path,
            category="metadata",
            scope="catalog_evidence",
            before=intent.before,
            after=intent.after,
        )
        for intent in intents
        if intent.before != intent.after
    ]


def compatible(
    old: dict[str, JsonValue],
    new: dict[str, JsonValue],
    *,
    level: Literal["patch", "minor"],
) -> bool:
    return compare_release(
        old,
        new,
        requested="1.0.1" if level == "patch" else "1.1.0",
        compared=ComparedRelease(id=0, data_product_id=0, version="1.0.0"),
    ).permitted


def metadata_only_declaration(
    old: dict[str, JsonValue],
    new: dict[str, JsonValue],
    *,
    programmatic: bool,
    asset_metadata_changed: bool = False,
) -> bool:
    # Only unchanged port contracts and physical bindings qualify for schema-independent metadata saves.
    changes = document_changes(old, new)
    if (not changes and not asset_metadata_changed) or any(
        item.category != "metadata" for item in changes
    ):
        return False
    contracts: list[dict[str, JsonValue]] = []
    for document in (old, new):
        contract: dict[str, JsonValue] = {}
        for direction in ("outputPorts", "inputPorts"):
            ports = document.get(direction, [])
            if not isinstance(ports, list):
                return False
            mappings: dict[str, JsonValue] = {}
            for index, port in enumerate(ports):
                if not isinstance(port, dict):
                    return False
                profile = port_profile(
                    port, f"/{direction}/{index}", programmatic=programmatic
                )
                elements: dict[str, JsonValue] = {}
                for element in profile.elements:
                    key = (
                        element.qualified_name if programmatic else element.logical_name
                    )
                    elements[key] = element.model_dump(
                        by_alias=True,
                        exclude={"description", "logical_name"}
                        if programmatic
                        else {"description"},
                    )
                mappings[text(port, "name")] = elements
            contract[direction] = mappings
        contracts.append(contract)
    return same_schema_value(contracts[0], contracts[1])


def release_reference(release: DataProductRelease) -> ComparedRelease:
    return ComparedRelease(
        id=release.id, data_product_id=release.data_product_id, version=release.version
    )


def reject_comparison(report: CompatibilityReport, *, status: int = 422) -> None:
    if report.blockers:
        report.permitted = False
        issue = report.blockers[0]
        error = declaration_error(
            issue.message, issue.code, issue.path, status=status, issues=report.blockers
        )
        if isinstance(error.detail, dict):
            error.detail["comparison"] = report.model_dump(mode="json")
        raise error


def check_shared_interfaces(
    report: CompatibilityReport,
    db: Session,
    actor: Principal,
    document: dict[str, JsonValue],
    root: RootProfile,
    target: DataProduct | None,
    outputs: dict[str, tuple[OutputElement, Asset]],
    products: list[DataProduct],
    releases: dict[int, DataProductRelease],
) -> None:
    # An omitted v2 output is not a removed physical column: inspect v1's required Assets independently.
    proposed_ids = {asset.id for _mapping, asset in outputs.values()}
    for product in products:
        if target is not None and product.id == target.id:
            continue
        release = releases.get(product.id)
        if release is None:
            if (
                product.current_published_version is not None
                and product.domain_id != root.domain_id
            ):
                report.warnings.append(
                    DeclarationIssue(
                        code="FAMILY_SCOPE_UNVERIFIED",
                        path="/id",
                        message="Published interfaces outside this authorized domain could not be assessed",
                    )
                )
            continue
        if (
            product.environment != root.environment
            or product.domain_id != root.domain_id
        ):
            report.warnings.append(
                DeclarationIssue(
                    code="SIBLING_SCOPE_UNVERIFIED",
                    path="/family",
                    message="Other environment interfaces are outside the MVP publication scope",
                )
            )
            continue
        memberships = set(
            db.scalars(
                select(DataProductAsset.asset_id)
                .where(
                    DataProductAsset.data_product_id == product.id,
                )
                .order_by(DataProductAsset.asset_id)
                .with_for_update()
            )
        )
        shared = (
            memberships & proposed_ids & snapshot_asset_ids(release.schema_snapshot)
        )
        if not shared:
            continue
        shared_names = sorted(
            name for name, (_mapping, asset) in outputs.items() if asset.id in shared
        )
        shared_path = mapping_path(document, shared_names[0]) + "/qualified_name"
        elements = release.schema_snapshot.get("elements")
        if not isinstance(elements, dict):
            report.warnings.append(
                DeclarationIssue(
                    code="SIBLING_COMPATIBILITY_UNPROVEN",
                    path="/family",
                    message="A shared major has no usable immutable interface evidence",
                )
            )
            continue
        selected: dict[str, JsonValue] = {}
        for name, value in elements.items():
            if not isinstance(value, dict):
                continue
            parent = elements.get(element_parent_key(name, value))
            parent_id = parent.get("asset_id") if isinstance(parent, dict) else None
            parent_shared = isinstance(parent_id, int) and parent_id in shared
            identifier = value.get("asset_id")
            if (isinstance(identifier, int) and identifier in shared) or parent_shared:
                selected[name] = value
        live: dict[str, tuple[OutputElement, Asset]] = {}
        scope_warnings: list[DeclarationIssue] = []
        excluded_names: set[str] = set()
        for name, value in selected.items():
            if not isinstance(value, dict):
                continue
            asset_id = value.get("asset_id")
            if not isinstance(asset_id, int):
                continue
            asset = db.get(
                Asset, asset_id, with_for_update={"of": Asset}, populate_existing=True
            )
            if (
                asset is None
                or asset.status != "active"
                or not asset.asset_type.is_active
                or not asset.external_qualified_name
            ):
                continue
            if isinstance(actor, AgentPrincipal | ApplicationPrincipal) and (
                asset.source_system is None
                or asset.effective_domain_id != root.domain_id
            ):
                scope_warnings.append(
                    DeclarationIssue(
                        code="SIBLING_SCOPE_UNVERIFIED",
                        path=pointer(["elements", name]),
                        message="Current shared schema evidence is outside the authenticated agent scope",
                    )
                )
                excluded_names.add(name)
                continue
            if value.get("kind") not in (
                "database",
                "schema",
                "table",
                "view",
                "column",
                "collection",
                "field",
            ):
                scope_warnings.append(
                    DeclarationIssue(
                        code="SIBLING_COMPATIBILITY_UNPROVEN",
                        path=pointer(["elements", name]),
                        message="Historical schema kind is unavailable",
                    )
                )
                excluded_names.add(name)
                continue
            live[name] = (
                OutputElement.model_validate(
                    {
                        "logical_name": name.rsplit("/", 1)[-1],
                        "kind": value.get("kind"),
                        "qualified_name": asset.external_qualified_name,
                        "parent": value.get("parent"),
                    }
                ),
                asset,
            )
        edges = release.schema_snapshot.get("relationships")
        selected = {
            name: value
            for name, value in selected.items()
            if name not in excluded_names
        }
        selected_ids = snapshot_asset_ids({"elements": selected})
        old_edges: JsonValue = (
            [
                edge
                for edge in edges
                if isinstance(edge, dict)
                and isinstance(edge.get("source_asset_id"), int)
                and isinstance(edge.get("target_asset_id"), int)
                and edge.get("source_asset_id") in selected_ids
                and edge.get("target_asset_id") in selected_ids
            ]
            if isinstance(edges, list)
            else None
        )
        historical: dict[str, JsonValue] = {
            "elements": selected,
            "relationships": old_edges,
            "inputs": {},
        }
        complete = release.schema_snapshot.get("snapshot_version") == 2
        if complete:
            populations = release.schema_snapshot.get("column_populations")
            inferred = release.schema_snapshot.get("inferred_elements")
            historical["column_populations"] = (
                {name: value for name, value in populations.items() if name in selected}
                if isinstance(populations, dict)
                else {}
            )
            inferred_names: list[JsonValue] = (
                [
                    name
                    for name in inferred
                    if isinstance(name, str) and name in selected
                ]
                if isinstance(inferred, list)
                else []
            )
            historical["inferred_elements"] = inferred_names
            # Re-expand original table promises so newly discovered children participate in sibling checks.
            live = {
                name: value
                for name, value in live.items()
                if name not in inferred_names
            }
        current = schema_snapshot(
            db, live, {}, require_complete=False, expand_columns=complete
        )
        current_elements = current["elements"]
        if isinstance(current_elements, dict):
            for name, (_mapping, asset) in live.items():
                element = current_elements.get(name)
                if isinstance(element, dict):
                    element["kind"] = asset.asset_type.code
        observation = compare_release(
            historical,
            current,
            requested=f"{product.major_version}.0.0",
            compared=None,
        )
        # Observation is a schema diff, not a new release request or an inferred version migration.
        physical_changes = observation.changes
        for item in physical_changes:
            item.scope = "catalog_evidence"
        blockers: list[DeclarationIssue] = []
        if any(item.category == "breaking" for item in physical_changes):
            blockers.append(
                DeclarationIssue(
                    code="SHARED_INTERFACE_CONFLICT",
                    path=shared_path,
                    message="Known live catalog structure conflicts with an existing published major interface",
                )
            )
        warnings = [*observation.warnings, *scope_warnings]
        if memberships != snapshot_asset_ids(release.schema_snapshot):
            warnings.append(
                DeclarationIssue(
                    code="SIBLING_MEMBERSHIP_DRIFT",
                    path=pointer(["siblings", product.id]),
                    message="Live membership differs from that major's immutable interface; historical references do not reserve Assets",
                )
            )
        affected = AffectedMajor(
            data_product_id=product.id,
            major_version=product.major_version,
            environment=product.environment,
            compared_release=release_reference(release),
            shared_asset_ids=sorted(shared),
            changes=physical_changes,
            blockers=blockers,
            warnings=warnings,
        )
        report.affected_sibling_majors.append(affected)
        report.warnings.append(
            DeclarationIssue(
                code="SHARED_PHYSICAL_SCHEMA",
                path=shared_path,
                message="Shared Assets have one current physical schema, not a separate schema per major version",
            )
        )
        report.blockers.extend(blockers)
        report.warnings.extend(warnings)
    report.affected_sibling_majors.sort(
        key=lambda item: (item.major_version, item.data_product_id)
    )
    report.warnings.sort(key=lambda item: (item.path, item.code))
    report.warnings = list(
        {(item.code, item.path): item for item in report.warnings}.values()
    )
    report.permitted = not report.blockers


def _plan_publication(
    data: PublicationRequest,
    db: Session,
    actor: Principal,
    *,
    publish: bool,
    allow_new_owner: bool = False,
    apply_description_intents: bool = True,
    programmatic: bool = True,
    draft: bool = False,
) -> Plan:
    document = parse_declaration(data.declaration)
    try:
        trusted_target = (
            db.get(DataProduct, data.data_product_id or data.predecessor_id)
            if not programmatic and (data.data_product_id or data.predecessor_id)
            else None
        )
        root, owner_reference, owner_path = publication_root(
            document,
            actor,
            programmatic=programmatic,
            trusted_domain_id=trusted_target.domain_id if trusted_target else None,
        )
    except ValidationError as exc:
        raise profile_errors(
            exc, extension_path(document.get("customProperties"), "/customProperties")
        ) from None
    try:
        public_id = str(UUID(text(document, "id")))
    except ValueError:
        raise invalid("Family identity must be a UUID", path="/id") from None
    try:
        version = text(document, "version")
        major, minor, patch = semantic_version(version)
    except ValueError:
        raise invalid(
            "Use a supported normal semantic version", "VERSION_PROGRESSION", "/version"
        ) from None
    require_publisher(db, actor, root.domain_id, publish=publish, draft=draft)
    domain = db.get(Domain, root.domain_id)
    if domain is None or text(document, "domain") != domain.name:
        raise invalid(
            "Standard domain must match the exact existing domain_id",
            "DOMAIN_REFERENCE",
            "/domain",
        )
    if document.get("status") != "active":
        raise invalid(
            "Publication declares technical ODPS status active; this is not Marketplace approval",
            path="/status",
        )
    name = text(document, "name")
    description = document.get("description")
    if len(name) > 255:
        raise invalid("Product name exceeds 255 characters", path="/name")
    if document.get("type") not in {
        "source-system aligned",
        "subject-oriented",
        "use case-specific",
    }:
        raise invalid("Declare a supported Product architecture type", path="/type")
    if not isinstance(description, dict):
        raise invalid("Declare description.purpose", path="/description")
    text(description, "purpose", path="/description/purpose")
    owner = resolve_owner(
        document,
        root,
        db,
        actor,
        nominating=False,
        reference=owner_reference,
        reference_path=owner_path,
    )
    target = (
        db.get(
            DataProduct,
            data.data_product_id,
            populate_existing=True,
        )
        if data.data_product_id
        else None
    )
    predecessor = (
        db.get(
            DataProduct,
            data.predecessor_id,
            populate_existing=True,
        )
        if data.predecessor_id
        else None
    )
    implicit_family = (
        db.scalar(
            select(DataProductFamily)
            .where(DataProductFamily.public_id == public_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if target is None and data.family_id is None
        else None
    )
    family = (
        db.get(
            DataProductFamily,
            target.family_id
            if target
            else data.family_id or (implicit_family.id if implicit_family else None),
            with_for_update=True,
            populate_existing=True,
        )
        if target or data.family_id or implicit_family
        else None
    )
    # A Family is locked before its major entries, then all Asset rows in ascending ID order.
    family_products = (
        list(
            db.scalars(
                select(DataProduct)
                .where(DataProduct.family_id == family.id)
                .order_by(DataProduct.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        )
        if family is not None
        else []
    )
    if target is not None:
        target = next(
            (product for product in family_products if product.id == target.id), None
        )
    if (
        predecessor is not None
        and family is not None
        and predecessor.family_id == family.id
    ):
        predecessor = next(
            (product for product in family_products if product.id == predecessor.id),
            None,
        )
    if (
        (data.data_product_id and target is None)
        or (data.predecessor_id and predecessor is None)
        or ((target or data.family_id) and family is None)
    ):
        raise HTTPException(404, "Publication target not found")
    if isinstance(actor, AgentPrincipal | ApplicationPrincipal):
        # Do not distinguish a foreign Product, predecessor or Family from a nonexistent identity.
        if any(
            product is not None and product.domain_id != actor.domain_id
            for product in (target, predecessor)
        ) or (
            family is not None
            and not any(
                product.domain_id == actor.domain_id for product in family_products
            )
        ):
            raise HTTPException(404, "Publication target not found")
    for product in (target, predecessor):
        if product is not None:
            require_publisher(
                db, actor, product.domain_id, publish=publish, draft=draft
            )
            if (
                product.domain_id != root.domain_id
                or product.environment != root.environment
            ):
                raise invalid(
                    "Publication cannot change the target domain or environment",
                    "TARGET_IDENTITY",
                    "/customProperties",
                )
    if family is not None and family.public_id != public_id:
        raise invalid(
            "ODPS id must equal the explicit target family's stable public identity",
            "TARGET_IDENTITY",
            "/id",
        )
    expected_predecessor = target.predecessor_id if target else data.predecessor_id
    if root.predecessor_id is not None and root.predecessor_id != expected_predecessor:
        raise invalid(
            "Document predecessor conflicts with the trusted operation",
            "TARGET_IDENTITY",
            extension_path(document.get("customProperties"), "/customProperties")
            + "/predecessor_id",
        )
    if implicit_family is not None and version != "1.0.0":
        raise invalid(
            "Only an initial 1.0.0 receipt can be retried without an explicit target",
            "TARGET_IDENTITY",
            "/version",
        )
    receipt_product = target or next(
        (
            product
            for product in family_products
            if product.environment == root.environment
            and product.major_version == major
        ),
        None,
    )
    if receipt_product is not None:
        require_publisher(
            db, actor, receipt_product.domain_id, publish=publish, draft=draft
        )
        if (
            receipt_product.domain_id != root.domain_id
            or receipt_product.environment != root.environment
        ):
            raise invalid(
                "Receipt target does not match the authorized declaration",
                "TARGET_IDENTITY",
                "/id",
            )
        if (
            data.family_id is not None
            and receipt_product.predecessor_id != data.predecessor_id
        ):
            raise invalid(
                "Receipt predecessor conflicts with the explicit operation",
                "TARGET_IDENTITY",
                "/id",
            )
        existing = db.scalar(
            select(DataProductRelease)
            .where(
                DataProductRelease.data_product_id == receipt_product.id,
                DataProductRelease.version == version,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if existing is not None:
            if existing.declaration_sha256 != content_hash(document):
                report = compare_release(
                    existing.schema_snapshot,
                    existing.schema_snapshot,
                    requested=version,
                    compared=release_reference(existing),
                    old_document=existing.declaration,
                    new_document=document,
                )
                report.blockers = [
                    DeclarationIssue(
                        code="VERSION_CONTENT_CONFLICT",
                        path="/version",
                        message="This immutable version already exists with different content",
                    )
                ]
                reject_comparison(report, status=409)
            report = (
                CompatibilityReport.model_validate(
                    existing.validation_report["comparison"]
                )
                if "comparison" in existing.validation_report
                else compare_release(
                    None,
                    existing.schema_snapshot,
                    requested=version,
                    compared=None,
                )
            )
            return Plan(
                document,
                root,
                owner,
                public_id,
                version,
                receipt_product,
                predecessor,
                family,
                {},
                existing.schema_snapshot,
                existing,
                [],
                report,
                existing,
            )
    # Exact authorized receipts return above; only genuinely new releases advance the family.
    require_family_version(version, family_products)
    if (
        publish
        and target is None
        and predecessor is not None
        and isinstance(actor, ApplicationPrincipal)
    ):
        raise invalid(
            "Each new major requires its own human ownership acknowledgement in My tasks. Stage it through PUT /application/data-products/{predecessor_id} first.",
            "OWNER_ACKNOWLEDGEMENT",
            "/version",
            status=409,
        )
    source = target or predecessor
    if source is not None and source.data_product_owner_id != owner.id:
        # Historical exact receipts returned above; a new declaration needs the live nominee's acceptance.
        if target is None or target.pending_data_product_owner_id != owner.id:
            raise invalid(
                "An administrator must nominate the new owner through ownership-proposals before publication",
                "OWNER_ACKNOWLEDGEMENT",
                "/team/members",
                status=409,
            )
        if publish and not ownership_transfer.accepted_owner(target, owner.id):
            raise invalid(
                "The nominated owner must acknowledge the transfer through My tasks",
                "OWNER_ACKNOWLEDGEMENT",
                "/team/members",
                status=409,
            )
    if implicit_family is not None:
        raise declaration_error(
            "Family identity exists; target it explicitly for a new release",
            "TARGET_IDENTITY",
            "/id",
            status=409,
        )
    if target is not None:
        require_status_transition(target, "published", db)
    for product in (target, predecessor):
        if publish and product is not None and not product.ownership_acknowledged:
            raise invalid(
                "The human owner must acknowledge ownership through My tasks",
                "OWNER_ACKNOWLEDGEMENT",
                "/team/members/0/username",
            )
    if target is None and predecessor is None:
        require_owner_nomination(owner, actor)
    if target is None:
        if minor or patch:
            raise invalid(
                "A new major starts at major.0.0", "VERSION_PROGRESSION", "/version"
            )
        if predecessor:
            if (
                family is None
                or predecessor.family_id != family.id
                or major != predecessor.major_version + 1
                or predecessor.current_published_version is None
            ):
                raise invalid(
                    "New major requires a published immediate predecessor in the same explicit family",
                    "TARGET_IDENTITY",
                    "/id",
                )
            require_successor_predecessor(
                predecessor.id, db, actor, publish=publish, draft=draft
            )
        elif major != 1:
            raise invalid(
                "An independent family starts at 1.0.0",
                "VERSION_PROGRESSION",
                "/version",
            )
        elif publish and not allow_new_owner and owner.id != getattr(actor, "id", None):
            raise invalid(
                "Create a publication draft and obtain the human owner's acknowledgement before publishing",
                "OWNER_ACKNOWLEDGEMENT",
            )
        if family is None and db.scalar(
            select(DataProductFamily.id).where(DataProductFamily.public_id == public_id)
        ):
            raise HTTPException(409, "Family identity exists; target it explicitly")
    elif major != target.major_version:
        raise invalid(
            "A major release requires the explicit family/predecessor operation",
            "TARGET_IDENTITY",
            "/version",
        )
    if target is not None and document["type"] != target.type:
        raise invalid("Product architecture type changes require a new major")
    family_releases: dict[int, DataProductRelease] = {}
    for product in family_products:
        if (
            product.current_published_version is not None
            and product.domain_id == root.domain_id
        ):
            release = db.scalar(
                select(DataProductRelease)
                .where(
                    DataProductRelease.data_product_id == product.id,
                    DataProductRelease.version == product.current_published_version,
                )
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            if release is not None:
                family_releases[product.id] = release
    historical_ids = (
        set().union(
            *(
                snapshot_asset_ids(release.schema_snapshot)
                for release in family_releases.values()
            )
        )
        if family_releases
        else set()
    )
    format_owner = target or predecessor
    if format_owner is not None and format_owner.data_format != root.data_format:
        raise invalid(
            "A product family cannot change data format", path="/customProperties"
        )
    unstructured = root.data_format == "unstructured"
    if unstructured:
        okf_assets.lock_claims(db)
    lock_declaration_assets(
        document,
        db,
        family.id if family else None,
        historical_ids,
        programmatic=programmatic,
    )
    outputs = port_mappings(
        document,
        "outputPorts",
        db,
        actor,
        root,
        programmatic=programmatic,
    )
    if unstructured:
        okf_assets.require_bundles(
            db,
            {asset.id for _, asset in outputs.values()},
            format_owner.family_id if format_owner else None,
        )

    inputs = port_mappings(
        document, "inputPorts", db, actor, root, programmatic=programmatic
    )
    if {asset.id for _m, asset in outputs.values()} & {
        asset.id for _m, asset in inputs.values()
    }:
        raise invalid(
            "An Asset cannot be both exposed output and upstream input",
            "DUPLICATE_MAPPING",
            "/inputPorts",
        )
    intents = (
        asset_description_intents(document, outputs, db, actor, "outputPorts")
        + asset_description_intents(document, inputs, db, actor, "inputPorts")
        if apply_description_intents
        else []
    )
    family_id = family.id if family else None
    require_output_family(db, family_id, outputs, document)
    previous: DataProductRelease | None = None
    if predecessor is not None:
        previous = family_releases.get(predecessor.id)
        if previous is None:
            raise HTTPException(409, "Predecessor release is unavailable")
    if target:
        if target.current_published_version != data.expected_current_version:
            raise HTTPException(
                409, "Current published version changed; reload before publishing"
            )
        if target.current_published_version is None:
            if target.predecessor_id is not None:
                # A staged next-major entry must revalidate against its real immutable predecessor.
                staged_predecessor = next(
                    (
                        item
                        for item in family_products
                        if item.id == target.predecessor_id
                    ),
                    None,
                )
                if (
                    staged_predecessor is None
                    or staged_predecessor.domain_id != target.domain_id
                    or staged_predecessor.environment != target.environment
                    or major != staged_predecessor.major_version + 1
                    or minor
                    or patch
                ):
                    raise invalid(
                        "Staged major has no valid immediate predecessor",
                        "TARGET_IDENTITY",
                        "/id",
                    )
                require_publisher(
                    db, actor, staged_predecessor.domain_id, publish=publish
                )
                previous = family_releases.get(staged_predecessor.id)
                if previous is None:
                    raise HTTPException(409, "Predecessor release is unavailable")
            elif (major, minor, patch) != (1, 0, 0):
                raise invalid(
                    "Legacy adoption establishes version 1.0.0",
                    "VERSION_PROGRESSION",
                    "/version",
                )
            existing = set(
                db.scalars(
                    select(DataProductAsset.asset_id)
                    .where(DataProductAsset.data_product_id == target.id)
                    .order_by(DataProductAsset.asset_id)
                    .with_for_update()
                )
            )
            if existing != {asset.id for _mapping, asset in outputs.values()}:
                raise invalid(
                    "Adoption requires exactly the existing explicit output membership"
                )
        else:
            previous = family_releases.get(target.id)
            if previous is None:
                raise HTTPException(409, "Current release is unavailable")
    # A new major owns its own subset; revisions of this entry retain every existing membership.
    if target is not None:
        require_membership_retention(
            db, target, sorted(asset.id for _mapping, asset in outputs.values())
        )
    metadata_only = (
        previous is not None
        and target is not None
        and target.current_published_version is not None
        and metadata_only_declaration(
            previous.declaration,
            document,
            programmatic=programmatic,
            asset_metadata_changed=any(
                intent.before != intent.after for intent in intents
            ),
        )
    )
    evidence_issues: list[DeclarationIssue] = []
    if metadata_only and previous is not None and target is not None:
        # A metadata revision must not silently adopt live schema drift or repair historical evidence.
        snapshot = deepcopy(previous.schema_snapshot)
        bindings = {asset.id: (mapping, asset) for mapping, asset in outputs.values()}
        retained_outputs: dict[str, tuple[OutputElement, Asset]] = {}
        for field in ("elements", "inputs"):
            elements = snapshot.get(field)
            if isinstance(elements, dict):
                for name, element in elements.items():
                    if isinstance(element, dict):
                        asset_id = element.get("asset_id")
                        if field == "elements" and isinstance(asset_id, int):
                            binding = bindings.get(asset_id)
                            if binding is not None:
                                retained_outputs[name] = binding
                        for intent in intents:
                            if element.get("asset_id") == intent.asset.id:
                                element["description"] = intent.after
        if len(retained_outputs) != len(outputs):
            raise invalid(
                "Immutable output references are unavailable",
                "SNAPSHOT_UNAVAILABLE",
                "/elements",
            )
        outputs = retained_outputs
        comparison = compare_metadata_release(
            previous.declaration,
            document,
            requested=version,
            compared=release_reference(previous),
            old_owner_id=target.data_product_owner_id,
            new_owner_id=owner.id,
        )
    else:
        snapshot = schema_snapshot(
            db,
            outputs,
            inputs,
            require_complete=False,
            description_overrides={intent.asset.id: intent.after for intent in intents},
        )
        evidence_issues = validate_schema_evidence(document, outputs, snapshot)
        if inputs:
            evidence_issues.extend(
                validate_schema_evidence(
                    document,
                    inputs,
                    schema_snapshot(
                        db, inputs, {}, require_complete=False, expand_columns=False
                    ),
                    field="inputPorts",
                    require_complete=False,
                )
            )
        comparison = compare_release(
            (
                qualified_name_snapshot(previous.schema_snapshot)
                if programmatic
                else previous.schema_snapshot
            )
            if previous
            else None,
            snapshot,
            requested=version,
            compared=release_reference(previous) if previous else None,
            old_document=previous.declaration if previous else None,
            new_document=document,
            old_owner_id=target.data_product_owner_id
            if target and target.current_published_version
            else None,
            new_owner_id=owner.id,
        )
        check_shared_interfaces(
            comparison,
            db,
            actor,
            document,
            root,
            target,
            outputs,
            family_products,
            family_releases,
        )
    reject_comparison(comparison)
    return Plan(
        document,
        root,
        owner,
        public_id,
        version,
        target,
        predecessor,
        family,
        outputs,
        snapshot,
        previous,
        evidence_issues,
        comparison,
        description_intents=intents,
    )


def require_output_family(
    db: Session,
    family_id: int | None,
    outputs: dict[str, tuple[OutputElement, Asset]],
    document: dict[str, JsonValue],
) -> None:
    # Both the live claim and persisted memberships must permit reuse within this exact family.
    for name, (_mapping, asset) in outputs.items():
        memberships = set(
            db.scalars(
                select(DataProductAsset.family_id)
                .where(DataProductAsset.asset_id == asset.id)
                .with_for_update()
            )
        )
        if (
            asset.product_family_id is not None and asset.product_family_id != family_id
        ) or (memberships and memberships != {family_id}):
            raise declaration_error(
                "This table is already linked to another Data Product family. Tables can only be reused by releases within the same Product family.",
                "ASSET_FAMILY_CONFLICT",
                mapping_path(document, name) + "/qualified_name",
                status=409,
            )


def require_family_version(version: str, products: list[DataProduct]) -> None:
    # Once a newer major is published, older majors cannot introduce a lower new release.
    published = [
        product.current_published_version
        for product in products
        if product.current_published_version is not None
    ]
    if published:
        latest = max(published, key=semantic_version)
        if semantic_version(version) <= semantic_version(latest):
            raise invalid(
                f"Version {version} must be higher than the latest published family version {latest}. Choose a newer version; published versions cannot be overwritten.",
                "VERSION_PROGRESSION",
                "/version",
                status=409,
            )


def plan_publication(
    data: PublicationRequest,
    db: Session,
    actor: Principal,
    *,
    publish: bool,
    allow_new_owner: bool = False,
    apply_description_intents: bool = True,
    programmatic: bool = True,
    draft: bool = False,
) -> Plan:
    # Every adapter receives the same sanitized declaration error envelope.
    try:
        return _plan_publication(
            data,
            db,
            actor,
            publish=publish,
            allow_new_owner=allow_new_owner,
            apply_description_intents=apply_description_intents,
            programmatic=programmatic,
            draft=draft,
        )
    except HTTPException as exc:
        if isinstance(exc.detail, dict):
            raise
        code, path = {
            401: ("PUBLICATION_AUTHENTICATION", "/"),
            403: ("PUBLICATION_AUTHORIZATION", "/domain"),
            404: ("TARGET_NOT_FOUND", "/id"),
            409: ("PUBLICATION_CONFLICT", "/version"),
        }.get(exc.status_code, ("PUBLICATION_PROFILE", "/"))
        raise declaration_error(
            str(exc.detail), code, path, status=exc.status_code
        ) from None


def validate_publication(
    data: PublicationRequest,
    db: Session,
    actor: Principal,
    *,
    apply_description_intents: bool = True,
    programmatic: bool = True,
) -> PublicationValidation:
    try:
        plan = plan_publication(
            data,
            db,
            actor,
            publish=False,
            apply_description_intents=apply_description_intents,
            programmatic=programmatic,
        )
        result = publication_validation(plan, db, actor)
        verify_revision(data, plan, result)
        return result
    except DatabaseError as exc:
        db.rollback()
        if sqlstate(exc) not in INVARIANT_CONFLICT_STATES:
            raise
        raise HTTPException(
            409,
            "Publication validation conflicts with current catalog state; reload before retrying",
        ) from None


def verify_revision(
    data: PublicationRequest, plan: Plan, result: PublicationValidation
) -> None:
    if (
        plan.existing_release is None
        and data.expected_revision is not None
        and data.expected_revision != result.expected_revision
    ):
        raise declaration_error(
            "The publication plan changed; validate again before publishing",
            "PUBLICATION_REVISION_CONFLICT",
            "/expected_revision",
            status=409,
        )


def publication_validation(
    plan: Plan, db: Session, actor: Principal
) -> PublicationValidation:
    # A plan describes current live mutations, not reservations or an approval inferred from ODPS status.
    products = (
        list(
            db.scalars(
                select(DataProduct)
                .where(DataProduct.family_id == plan.family.id)
                .order_by(DataProduct.id)
                .with_for_update()
            )
        )
        if plan.family
        else []
    )
    rows = list(
        db.execute(
            select(DataProductAsset.data_product_id, DataProductAsset.asset_id)
            .where(
                DataProductAsset.data_product_id.in_(
                    [product.id for product in products]
                )
            )
            .order_by(DataProductAsset.data_product_id, DataProductAsset.asset_id)
            .with_for_update()
        )
    )
    revision_products: list[JsonValue] = [
        {
            "id": product.id,
            "version": product.current_published_version,
            "name": product.name,
            "definition": product.definition,
            "type": product.type,
            "update_frequency": product.update_frequency,
            "owner_id": product.data_product_owner_id,
            "domain_id": product.domain_id,
            "environment": product.environment,
            "acknowledged": product.ownership_acknowledged,
            "pending_owner_id": product.pending_data_product_owner_id,
            "pending_owner_acknowledged": product.pending_owner_acknowledged,
            "status": product.status,
            "last_updated": product.last_updated.isoformat(),
            "memberships": [
                row.asset_id for row in rows if row.data_product_id == product.id
            ],
        }
        for product in products
    ]
    revision = content_hash(
        {
            "family": plan.family_public_id,
            "products": revision_products,
            "declaration": content_hash(plan.document),
            "schema": content_hash(plan.snapshot),
            "asset_description_before": {
                str(intent.asset.id): intent.before
                for intent in plan.description_intents
            },
        }
    )
    description = plan.document["description"]
    if not isinstance(description, dict):
        raise invalid("Description must be an object", path="/description")
    metadata: dict[str, JsonValue] = {
        "name": text(plan.document, "name"),
        "purpose": text(description, "purpose"),
        "type": plan.document["type"],
        "update_frequency": plan.root.update_frequency,
        "domain_id": plan.root.domain_id,
        "owner_id": plan.owner.id,
        "environment": plan.root.environment,
    }
    current_metadata: dict[str, JsonValue] = (
        {
            "name": plan.target.name,
            "purpose": plan.target.definition,
            "type": plan.target.type,
            "update_frequency": plan.target.update_frequency,
            "domain_id": plan.target.domain_id,
            "owner_id": plan.target.data_product_owner_id,
            "environment": plan.target.environment,
        }
        if plan.target
        else {}
    )
    changes = [
        ReleaseChange(
            code="PRODUCT_METADATA_CHANGED",
            path=pointer([key]),
            category="metadata",
            scope="product_metadata",
            before=current_metadata.get(key),
            after=value,
        )
        for key, value in sorted(metadata.items())
        if not same_schema_value(current_metadata.get(key), value)
    ]
    changes.extend(description_changes(plan.description_intents))
    outputs: list[PublicationAssetReference] = []
    elements = plan.snapshot.get("elements")
    if not isinstance(elements, dict):
        raise declaration_error(
            "Immutable interface references are unavailable",
            "SNAPSHOT_UNAVAILABLE",
            "/elements",
            status=409,
        )
    inferred = plan.snapshot.get("inferred_elements")
    for name, element in sorted(elements.items()):
        # Snapshot descendants are evidence, not additions to the API's explicit output/membership plan.
        if isinstance(inferred, list) and name in inferred:
            continue
        if not isinstance(element, dict):
            raise declaration_error(
                "Immutable interface reference is unavailable",
                "SNAPSHOT_UNAVAILABLE",
                pointer(["elements", name]),
                status=409,
            )
        outputs.append(
            PublicationAssetReference.model_validate(
                {
                    "asset_id": element.get("asset_id"),
                    "qualified_name": element.get("qualified_name"),
                    "kind": element.get("kind"),
                    "catalog_name": element.get("catalog_name"),
                    "logical_names": [name],
                }
            )
        )
    membership = PublicationMembershipChanges()
    warnings = [*plan.evidence_issues, *plan.comparison.warnings]
    if plan.existing_release is None:
        existing = {
            row.asset_id
            for row in rows
            if plan.target and row.data_product_id == plan.target.id
        }
        for reference in outputs:
            asset = plan.outputs[reference.logical_names[0]][1]
            if asset.id in existing:
                membership.retain.append(reference)
            elif asset.product_family_id is None:
                membership.claim.append(reference)
            else:
                membership.share.append(reference)
        for asset_id in sorted(existing - snapshot_asset_ids(plan.snapshot)):
            asset = db.get(
                Asset, asset_id, with_for_update={"of": Asset}, populate_existing=True
            )
            if asset is None:
                raise declaration_error(
                    "Live membership changed",
                    "PUBLICATION_REVISION_CONFLICT",
                    "/expected_revision",
                    status=409,
                )
            authorized = not isinstance(
                actor, AgentPrincipal | ApplicationPrincipal
            ) or (
                asset.source_system is not None
                and asset.effective_domain_id == plan.root.domain_id
            )
            membership.unlink.append(
                PublicationAssetReference(
                    asset_id=asset.id,
                    qualified_name=asset.external_qualified_name
                    if authorized
                    else None,
                    kind=asset.asset_type.code if authorized else None,
                    catalog_name=asset.name if authorized else None,
                    details_authorized=authorized,
                )
            )
            if not authorized:
                warnings.append(
                    DeclarationIssue(
                        code="MEMBERSHIP_REFERENCE_OUTSIDE_SCOPE",
                        path="/membership_changes/unlink",
                        message="Only the authorized Product membership identifier is disclosed; Asset details require separate authorization",
                    )
                )
    source = plan.target or plan.predecessor
    draft_required = source is None and (
        not isinstance(actor, User) or actor.id != plan.owner.id
    )
    acknowledgement = draft_required or (
        source is not None and not source.ownership_acknowledged
    )
    if plan.target is not None and plan.target.data_product_owner_id != plan.owner.id:
        acknowledgement = not ownership_transfer.accepted_owner(
            plan.target, plan.owner.id
        )
    if acknowledgement:
        warnings.append(
            DeclarationIssue(
                code="OWNER_ACKNOWLEDGEMENT",
                path="/team/members/0/username",
                message="Create or complete the human ownership task, then validate and publish the declaration again",
            )
        )
    if plan.existing_release is not None:
        acknowledgement = draft_required = False
        changes = []
    # Keep diagnostics available while explicitly explaining why an otherwise valid declaration cannot publish.
    contribution = product_contribution_decision(
        db,
        actor,
        [
            plan.root.domain_id,
            *[
                row.domain_id
                for row in (plan.target, plan.predecessor)
                if row is not None
            ],
        ],
    )
    if contribution.denial is not None:
        warnings.append(
            DeclarationIssue(
                code=contribution.denial.code,
                path="/domain",
                message=contribution.denial.message,
            )
        )
    return PublicationValidation(
        family_public_id=UUID(plan.family_public_id),
        version=plan.version,
        data_product_id=plan.target.id if plan.target else None,
        family_id=plan.family.id if plan.family else None,
        exposed_asset_ids=sorted(snapshot_asset_ids(plan.snapshot)),
        schema_sha256=SCHEMA_SHA256,
        limitations=[*LIMITATIONS, OKF_LIMITATION]
        if plan.root.data_format == "unstructured"
        else LIMITATIONS,
        evidence_issues=plan.evidence_issues,
        comparison=plan.comparison,
        existing_release_id=plan.existing_release.id if plan.existing_release else None,
        major_version=semantic_version(plan.version)[0],
        environment=plan.root.environment,
        predecessor_id=plan.predecessor.id
        if plan.predecessor
        else plan.target.predecessor_id
        if plan.target
        else None,
        predecessor_release=release_reference(plan.previous_release)
        if plan.previous_release
        else None,
        expected_current_version=plan.target.current_published_version
        if plan.target
        else None,
        expected_revision=revision,
        resolved_owner=PublicationOwnerReference(
            id=plan.owner.id,
            username=plan.owner.username,
            email=plan.owner.email,
            reference_kind=plan.root.owner_reference_kind,
        ),
        resolved_outputs=outputs,
        proposed_metadata=metadata,
        proposed_schema_snapshot=plan.snapshot,
        declaration_sha256=content_hash(plan.document),
        schema_snapshot_sha256=content_hash(plan.snapshot),
        metadata_changes=changes,
        membership_changes=membership,
        approval_requirements=PublicationApprovalRequirements(
            ownership_draft_required=draft_required,
            owner_acknowledgement_required=acknowledgement,
        ),
        ready_to_publish=not acknowledgement and contribution.allowed,
        warnings=warnings,
        applies_changes=plan.existing_release is None,
    )


def receipt_result(plan: Plan, provenance: ReleaseProvenance | None) -> ReleaseResponse:
    existing = plan.existing_release
    if existing is None:
        raise RuntimeError("An idempotent result requires an immutable release")
    if provenance is not None and (
        provenance.repository,
        provenance.commit,
        provenance.pipeline,
        provenance.run,
    ) != (
        existing.source_repository,
        existing.source_commit,
        existing.source_pipeline,
        existing.source_run,
    ):
        report = compare_release(
            existing.schema_snapshot,
            existing.schema_snapshot,
            requested=existing.version,
            compared=release_reference(existing),
        )
        report.blockers = [
            DeclarationIssue(
                code="VERSION_CONTENT_CONFLICT",
                path="/customProperties",
                message="This immutable version already exists with different provenance",
            )
        ]
        report.changes = [
            ReleaseChange(
                code="PUBLICATION_PROVENANCE_CHANGED",
                path="/customProperties",
                category="metadata",
                scope="publication_provenance",
                before={
                    "repository": existing.source_repository,
                    "commit": existing.source_commit,
                    "pipeline": existing.source_pipeline,
                    "run": existing.source_run,
                },
                after=provenance.model_dump(mode="json"),
            )
        ]
        reject_comparison(report, status=409)
    return ReleaseResponse.model_validate(existing)


def publish(
    data: PublishRequest,
    db: Session,
    actor: Principal,
    *,
    channel: Channel,
    provenance: ReleaseProvenance | None = None,
    commit: bool = True,
    review_on_submit: bool = True,
) -> ReleaseResponse:
    # Revalidate under locks: a validation receipt never reserves identity, membership or authority.
    set_audit_actor(db, actor)
    if channel == "steward_ui" and (
        not isinstance(actor, User) or isinstance(data.declaration, str)
    ):
        raise invalid(
            "UI releases require a human actor and a generated declaration object"
        )
    committed = False
    try:
        plan = plan_publication(
            data,
            db,
            actor,
            publish=True,
            apply_description_intents=channel != "steward_ui",
            programmatic=channel != "steward_ui",
        )
        # A previous validation never grants permission to publish after the group has been disabled.
        require_product_contribution(
            db,
            actor,
            ContributionAction.PUBLISH,
            [
                plan.root.domain_id,
                *[
                    row.domain_id
                    for row in (plan.target, plan.predecessor)
                    if row is not None
                ],
            ],
        )
        validation = publication_validation(plan, db, actor)
        verify_revision(data, plan, validation)
        # Deployment declarations are publisher-supplied provenance, not authentication or attestation.
        if provenance is None:
            provenance = plan.root.deployment_provenance
        if plan.existing_release is not None:
            result = receipt_result(plan, provenance)
            if commit:
                db.commit()
            else:
                db.flush()
            committed = True
            return result
        product = plan.target
        if product is None:
            family = plan.family or DataProductFamily(public_id=plan.family_public_id)
            db.add(family)
            db.flush()
            product = DataProduct(
                family_id=family.id,
                data_format=plan.root.data_format,
                major_version=semantic_version(plan.version)[0],
                environment=plan.root.environment,
                predecessor_id=plan.predecessor.id if plan.predecessor else None,
                publication_method="steward_ui"
                if channel == "steward_ui"
                else "programmatic",
                name=text(plan.document, "name"),
                definition="pending",
                type=plan.document["type"],
                update_frequency=plan.root.update_frequency,
                domain_id=plan.root.domain_id,
                data_product_owner_id=plan.owner.id,
                ownership_acknowledged=True,
                certification_status=False,
            )
            db.add(product)
            db.flush()
        origin = (
            "generated_ui"
            if channel == "steward_ui"
            else "submitted_yaml"
            if isinstance(data.declaration, str)
            else "submitted_json"
        )
        previous = plan.previous_release
        level = (
            "initial"
            if previous is None
            else "major"
            if product.major_version != semantic_version(previous.version)[0]
            else "minor"
            if semantic_version(plan.version)[1]
            != semantic_version(previous.version)[1]
            else "patch"
        )
        # Apply only after complete validation and exact-retry detection; all changes share this commit.
        for intent in plan.description_intents:
            if isinstance(actor, ApplicationPrincipal):
                raise RuntimeError(
                    "Publication-only applications cannot stage Asset writes"
                )
            stage_asset_description(intent.asset, intent.after, db, actor)
        release = DataProductRelease(
            data_product_id=product.id,
            family_id=product.family_id,
            environment=product.environment,
            predecessor_release_id=previous.id if previous else None,
            version=plan.version,
            declaration_source=origin,
            original_submitted_yaml=data.declaration
            if origin == "submitted_yaml"
            else None,
            declaration=plan.document,
            declaration_yaml=data.declaration
            if isinstance(data.declaration, str)
            else yaml.safe_dump(plan.document, allow_unicode=True, sort_keys=True),
            declaration_sha256=content_hash(plan.document),
            schema_snapshot=plan.snapshot,
            schema_snapshot_sha256=content_hash(plan.snapshot),
            schema_sha256=SCHEMA_SHA256,
            standard_version="v1.1.0",
            profile_version=PROFILE,
            policy_version=POLICY_VERSION,
            resolved_references={
                "owner": {
                    "id": plan.owner.id,
                    "username": plan.owner.username,
                    "email": plan.owner.email,
                    "reference_kind": plan.root.owner_reference_kind,
                },
                "outputs": {
                    name: {
                        "asset_id": asset.id,
                        "qualified_name": mapping.qualified_name,
                    }
                    for name, (mapping, asset) in plan.outputs.items()
                },
                "inputs": plan.snapshot["inputs"],
            },
            validation_report={
                "valid": True,
                "asset_description_changes": [
                    {
                        "asset_id": intent.asset.id,
                        "path": intent.path,
                        "before": intent.before,
                        "after": intent.after,
                    }
                    for intent in plan.description_intents
                    if intent.before != intent.after
                ],
                "publication_plan": {
                    "expected_revision": validation.expected_revision,
                    "membership_changes": validation.membership_changes.model_dump(
                        mode="json"
                    ),
                    "approval_requirements": validation.approval_requirements.model_dump(
                        mode="json"
                    ),
                },
                "comparison": plan.comparison.model_dump(mode="json"),
                "evidence_issues": [
                    issue.model_dump(mode="json") for issue in plan.evidence_issues
                ],
                "standard_version": "v1.1.0",
                "profile_version": PROFILE,
                "policy_version": POLICY_VERSION,
                "compatibility": {
                    "level": level,
                    "compatible": plan.comparison.interface_compatibility
                    == "catalog_proven",
                    "permitted": plan.comparison.permitted,
                    "predecessor_release_id": previous.id if previous else None,
                    "legacy_adoption": bool(
                        plan.target and plan.target.legacy_baseline
                    ),
                },
                "checks": [
                    "pinned_odps_schema",
                    "marketplace_profile",
                    "publisher_authority",
                    "eligible_owner",
                    "exact_authorized_assets",
                    "version_progression",
                    "family_membership",
                ],
                "limitations": validation.limitations,
                "provenance": "supplied_unverified"
                if provenance is not None
                else "not_supplied",
            },
            actor_snapshot={
                "kind": "user"
                if isinstance(actor, User)
                else "external_application"
                if isinstance(actor, ApplicationPrincipal)
                else "external_agent",
                "id": actor.id
                if isinstance(actor, User)
                else actor.application_id
                if isinstance(actor, ApplicationPrincipal)
                else actor.agent_id,
                "name": (
                    actor.display_name
                    or " ".join(
                        part for part in (actor.firstname, actor.lastname) if part
                    )
                    or actor.username
                )
                if isinstance(actor, User)
                else actor.name,
            },
            source_repository=provenance.repository if provenance else None,
            source_commit=provenance.commit if provenance else None,
            source_pipeline=provenance.pipeline if provenance else None,
            source_run=provenance.run if provenance else None,
            channel=channel,
            actor_user_id=actor.id if isinstance(actor, User) else None,
            actor_application_id=actor.application_id
            if isinstance(actor, ApplicationPrincipal)
            else None,
            actor_agent_id=actor.agent_id
            if isinstance(actor, AgentPrincipal)
            else None,
        )
        db.add(release)
        db.flush()
        if product.data_product_owner_id != plan.owner.id:
            ownership_transfer.complete_transfer(product, plan.owner.id, db)
        product.name = text(plan.document, "name")
        description = plan.document["description"]
        if not isinstance(description, dict):
            raise invalid("Description must be an object")
        product.definition = text(description, "purpose")
        product.update_frequency = plan.root.update_frequency
        product.type = PRODUCT_TYPE.validate_python(plan.document["type"])
        product.publication_proposal = None
        product.current_published_version = plan.version
        # A new immutable baseline requires its own scan evidence; an older version cannot certify it.
        product.compatibility_status = "not_assessed"
        product.compatibility_version = plan.version
        product.compatibility_checked_at = None
        product.legacy_baseline = False
        db.expire(product, ["current_published_release"])
        product.status = "published"
        # Membership triggers read the new release, even when an importing caller disables autoflush.
        db.flush()
        stage_memberships(
            db,
            product,
            sorted(asset.id for _mapping, asset in plan.outputs.values()),
            replace=True,
        )
        catalogue.entities_changed(db, [(SemanticEntityType.DATA_PRODUCT, product.id)])
        if review_on_submit:
            enqueue_review(product, db, actor)
        result = ReleaseResponse.model_validate(release)
        if commit:
            from app.assets.history_service import finalize_history_unit

            finalize_history_unit(db)
            db.commit()
        else:
            db.flush()
        committed = True
        return result
    except DatabaseError as exc:
        db.rollback()
        if (
            not isinstance(exc, IntegrityError)
            and sqlstate(exc) not in INVARIANT_CONFLICT_STATES
        ):
            raise
        if commit and sqlstate(exc) == "23505":
            # A concurrent unique-key winner is reusable only after fresh authorization and exact content matching.
            try:
                retry = plan_publication(
                    data,
                    db,
                    actor,
                    publish=True,
                    programmatic=channel != "steward_ui",
                )
                if retry.existing_release is not None:
                    result = receipt_result(retry, provenance)
                    db.commit()
                    committed = True
                    return result
            except HTTPException:
                db.rollback()
                raise
            finally:
                if not committed:
                    db.rollback()
            db.rollback()
        raise HTTPException(
            409,
            "Publication conflicts with current catalog state; reload before retrying",
        ) from None
    except HTTPException:
        db.rollback()
        raise
    finally:
        if not committed:
            db.rollback()


def application_ownership_proposal(
    document: dict[str, JsonValue], actor: Principal
) -> dict[str, JsonValue]:
    # Keep the reviewed declaration and requesting application together for publication on human acceptance.
    if not isinstance(actor, ApplicationPrincipal):
        raise HTTPException(
            403, "Automatic ownership publication requires an application"
        )
    return {
        "declaration": document,
        "original_submitted_yaml": None,
        "application_publication": {
            "application_id": actor.application_id,
            "credential_id": actor.credential_id,
        },
    }


def create_draft(
    data: PublishRequest,
    db: Session,
    actor: Principal,
    *,
    publish_on_acknowledgement: bool = False,
    commit: bool = True,
) -> DataProductResponse:
    # Programmatic nomination creates the ordinary human ownership task, never an approved release.
    if isinstance(actor, ApplicationPrincipal):
        require_application_permission(
            actor, "data_product_create_publication_draft", actor.domain_id
        )
        require_application_permission(
            actor, "data_product_publish.nominate_owner", actor.domain_id
        )
    if isinstance(actor, AgentPrincipal):
        require_tool(actor, "data_product_create_publication_draft", None)
        require_tool(actor, "data_product_publish", "nominate_owner")
    if data.data_product_id or data.family_id:
        raise invalid("Draft creation supports only a new independent family")
    set_audit_actor(db, actor)
    committed = False
    try:
        plan = plan_publication(
            data,
            db,
            actor,
            publish=True,
            allow_new_owner=True,
            draft=isinstance(actor, ApplicationPrincipal),
        )
        # Drafts reserve family identity and create ownership work, so they require creation permission now.
        require_product_contribution(
            db, actor, ContributionAction.CREATE, [plan.root.domain_id]
        )
        if plan.existing_release is not None:
            raise declaration_error(
                "Draft creation requires a new independent family",
                "TARGET_IDENTITY",
                "/id",
                status=409,
            )
        family = DataProductFamily(public_id=plan.family_public_id)
        db.add(family)
        db.flush()
        description = plan.document["description"]
        if not isinstance(description, dict):
            raise invalid("Description must be an object")
        product = DataProduct(
            family_id=family.id,
            data_format=plan.root.data_format,
            environment=plan.root.environment,
            publication_method="programmatic",
            publication_proposal=application_ownership_proposal(plan.document, actor)
            if publish_on_acknowledgement
            else {
                "declaration": plan.document,
                "original_submitted_yaml": data.declaration
                if isinstance(data.declaration, str)
                else None,
            }
            if plan.description_intents
            else None,
            name=text(plan.document, "name"),
            definition=text(description, "purpose"),
            type=PRODUCT_TYPE.validate_python(plan.document["type"]),
            update_frequency=plan.root.update_frequency,
            domain_id=plan.root.domain_id,
            data_product_owner_id=plan.owner.id,
            certification_status=False,
            status="build",
            ownership_acknowledged=isinstance(actor, User)
            and actor.id == plan.owner.id,
        )
        db.add(product)
        db.flush()
        if not product.ownership_acknowledged:
            db.add(
                DataProductOwnershipTask(
                    data_product_id=product.id,
                    data_product_owner_id=plan.owner.id,
                    assigned_at=datetime.now(UTC).replace(tzinfo=None),
                )
            )
        stage_memberships(
            db,
            product,
            sorted(asset.id for _mapping, asset in plan.outputs.values()),
            replace=False,
        )
        catalogue.entities_changed(db, [(SemanticEntityType.DATA_PRODUCT, product.id)])
        enqueue_review(product, db, actor)
        if commit:
            db.commit()
        else:
            db.flush()
        committed = True
        return DataProductResponse.model_validate(product)
    except DatabaseError as exc:
        db.rollback()
        if (
            not isinstance(exc, IntegrityError)
            and sqlstate(exc) not in INVARIANT_CONFLICT_STATES
        ):
            raise
        raise HTTPException(
            409, "Draft creation conflicts with current catalog state"
        ) from None
    except HTTPException:
        db.rollback()
        raise
    finally:
        if not committed:
            db.rollback()


def ui_declaration(
    product_id: int, data: UiPublicationRequest, db: Session, actor: User
) -> PublishRequest:
    # Check steward authority before building the declaration or reading inherited release evidence.
    if not isinstance(actor, User):
        raise HTTPException(403, "UI publication requires a human browser actor")
    product = readable_product(product_id, db, actor)
    require_publisher(db, actor, product.domain_id, publish=False)
    if product.publication_proposal is not None:
        raise declaration_error(
            "This proposal retains a programmatic declaration. After ownership acknowledgement, revalidate and publish it through the programmatic publication API",
            "PUBLICATION_PROPOSAL_REQUIRES_API",
            "/declaration",
            status=409,
        )
    if data.new_major:
        product = require_successor_predecessor(product.id, db, actor)

    return build_ui_publication(
        product,
        data,
        db,
        read_predecessor=lambda predecessor_id: readable_product(
            predecessor_id, db, actor
        ),
    )


def validate_ui_publication(
    product_id: int, data: UiPublicationRequest, db: Session, actor: User
) -> PublicationValidation:
    return validate_publication(
        ui_declaration(product_id, data, db, actor),
        db,
        actor,
        apply_description_intents=False,
        programmatic=False,
    )


def publish_ui(
    product_id: int, data: UiPublicationRequest, db: Session, actor: User
) -> ReleaseResponse:
    if data.new_major:
        raise invalid(
            "Stage the new major proposal and obtain its fresh ownership acknowledgement before publishing",
            "OWNER_ACKNOWLEDGEMENT",
            "/new_major",
        )
    if data.confirmed is not True or data.expected_revision is None:
        raise invalid(
            "Validate and explicitly confirm the current UI publication plan",
            path="/expected_revision",
        )
    with publication_operation(db):
        return publish(
            ui_declaration(product_id, data, db, actor), db, actor, channel="steward_ui"
        )


def publish_product_state(
    product: DataProduct,
    db: Session,
    actor: User,
    *,
    state: DataProductWrite | None = None,
    version: str | None = None,
    channel: Channel = "steward_ui",
) -> ReleaseResponse:
    # Saving Published synchronously produces a release; no observer sees the intermediate proposal.
    with publication_operation(db):
        require_status_transition(product, "published", db)
        if version is None:
            if product.current_published_version is None:
                version = f"{product.major_version}.0.0"
            else:
                major, minor, patch = semantic_version(
                    product.current_published_version
                )
                version = (
                    f"{major}.{minor + 1}.0"
                    if state
                    and state.data_product_owner_id != product.data_product_owner_id
                    else f"{major}.{minor}.{patch + 1}"
                )
        request = ui_declaration(
            product.id,
            UiPublicationRequest(
                version=version,
                expected_current_version=product.current_published_version,
                name=state.name if state else None,
                purpose=state.definition if state else None,
                data_product_owner_id=state.data_product_owner_id if state else None,
            ),
            db,
            actor,
        )
        if not isinstance(request.declaration, dict):
            raise invalid("Generated Product declaration must be an object")
        if state is not None:
            # Domain, Owner and architecture stay immutable for this published major.
            if state.domain_id != product.domain_id or state.type != product.type:
                raise invalid(
                    "Published domain and architecture cannot change on this major",
                    "TARGET_IDENTITY",
                )
            extension(request.declaration.get("customProperties"))[
                "update_frequency"
            ] = state.update_frequency
        return publish(
            request, db, actor, channel=channel, commit=False, review_on_submit=False
        )


def stage_major_proposal(
    plan: Plan,
    db: Session,
    actor: Principal,
    *,
    publication_method: Literal["steward_ui", "programmatic"],
    proposal: dict[str, JsonValue] | None = None,
) -> DataProduct:
    # Every staged major gets its own human ownership task, even when it keeps its predecessor's owner.
    if (
        plan.family is None
        or plan.predecessor is None
        or plan.existing_release is not None
    ):
        raise invalid(
            "An unpublished next-major plan and predecessor are required",
            "TARGET_IDENTITY",
            "/id",
        )
    # Both UI and engineer next-major proposals recheck authority and availability before allocating an entry.
    require_publisher(db, actor, plan.root.domain_id, publish=True)
    require_product_contribution(
        db,
        actor,
        ContributionAction.NEW_VERSION,
        [plan.root.domain_id, plan.predecessor.domain_id],
    )
    description = plan.document["description"]
    if not isinstance(description, dict):
        raise invalid("Description must be an object")
    product = DataProduct(
        family_id=plan.family.id,
        data_format=plan.predecessor.data_format,
        predecessor_id=plan.predecessor.id,
        major_version=semantic_version(plan.version)[0],
        environment=plan.root.environment,
        publication_method=publication_method,
        publication_proposal=proposal,
        name=text(plan.document, "name"),
        definition=text(description, "purpose"),
        type=PRODUCT_TYPE.validate_python(plan.document["type"]),
        update_frequency=plan.root.update_frequency,
        domain_id=plan.root.domain_id,
        data_product_owner_id=plan.owner.id,
        certification_status=False,
        status="build",
        ownership_acknowledged=False,
    )
    db.add(product)
    db.flush()
    db.add(
        DataProductOwnershipTask(
            data_product_id=product.id,
            data_product_owner_id=plan.owner.id,
            assigned_at=datetime.now(UTC).replace(tzinfo=None),
        )
    )
    stage_memberships(
        db,
        product,
        sorted(asset.id for _, asset in plan.outputs.values()),
        replace=False,
    )
    catalogue.entities_changed(db, [(SemanticEntityType.DATA_PRODUCT, product.id)])
    return product


def create_ui_major_proposal(
    product_id: int,
    data: UiPublicationRequest,
    db: Session,
    actor: User,
    *,
    channel: Channel = "steward_ui",
    commit: bool = True,
    review_on_submit: bool = True,
) -> DataProductResponse:
    # A proposal reuses only authorized family context and selected outputs, never consumers or approval.
    if (
        not data.new_major
        or data.confirmed is not True
        or data.expected_revision is None
    ):
        raise invalid(
            "Validate and explicitly confirm a next-major proposal",
            path="/expected_revision",
        )
    set_audit_actor(db, actor)
    committed = False
    try:
        request = ui_declaration(product_id, data, db, actor)
        predecessor = readable_product(product_id, db, actor)
        require_publisher(db, actor, predecessor.domain_id, publish=True)
        plan = plan_publication(request, db, actor, publish=False, programmatic=False)
        validation = publication_validation(plan, db, actor)
        verify_revision(request, plan, validation)
        if plan.existing_release is not None:
            raise invalid(
                "The next major already has a published release",
                "TARGET_IDENTITY",
                "/version",
            )
        product = stage_major_proposal(
            plan,
            db,
            actor,
            publication_method="steward_ui"
            if channel == "steward_ui"
            else "programmatic",
        )
        if review_on_submit:
            enqueue_review(product, db, actor)
        if commit:
            db.commit()
        else:
            db.flush()
        committed = True
        return DataProductResponse.model_validate(product)
    except DatabaseError as exc:
        db.rollback()
        if (
            not isinstance(exc, IntegrityError)
            and sqlstate(exc) not in INVARIANT_CONFLICT_STATES
        ):
            raise
        raise HTTPException(
            409, "Next-major proposal conflicts with current catalog state"
        ) from None
    finally:
        if not committed:
            db.rollback()


def readable_product(
    product_id: int,
    db: Session,
    actor: Principal,
    *,
    tool_name: str = "data_product_get",
) -> DataProduct:
    if isinstance(actor, User) and actor.is_disabled:
        raise HTTPException(401, "Not authenticated")
    product = db.get(DataProduct, product_id)
    if product is None or (
        isinstance(actor, AgentPrincipal | ApplicationPrincipal)
        and product.domain_id != actor.domain_id
    ):
        raise HTTPException(404, "Data product not found")
    if isinstance(actor, ApplicationPrincipal):
        require_application_permission(actor, tool_name, product.domain_id)
    elif isinstance(actor, AgentPrincipal):
        require_tool(actor, tool_name, None)
    return product


def read_release(
    product_id: int, version: str, db: Session, actor: Principal
) -> DataProductRelease:
    readable_product(product_id, db, actor, tool_name="data_product_get_release")
    release = db.scalar(
        select(DataProductRelease).where(
            DataProductRelease.data_product_id == product_id,
            DataProductRelease.version == version,
        )
    )
    if release is None:
        raise HTTPException(404, "Product release not found")
    return release


def validate_history_pagination(offset: int, limit: int) -> None:
    # All release readers use the same bounded page contract.
    if offset < 0 or not 1 <= limit <= 50:
        raise declaration_error(
            "Release history requires offset >= 0 and limit between 1 and 50",
            "PUBLICATION_PAGINATION",
            "/",
            status=422,
        )


def semantic_release_order() -> tuple[ColumnElement[int], ...]:
    # Version components remain numeric for both evidence history and compact selection lists.
    version = DataProductRelease.version.collate("C")
    return (
        cast(func.split_part(version, ".", 1), Integer).desc(),
        cast(func.split_part(version, ".", 2), Integer).desc(),
        cast(func.split_part(version, ".", 3), Integer).desc(),
        DataProductRelease.id.desc(),
    )


def list_releases(
    product_id: int, db: Session, actor: Principal, *, offset: int, limit: int
) -> ReleasePage:
    readable_product(product_id, db, actor, tool_name="data_product_list_releases")
    validate_history_pagination(offset, limit)
    condition = DataProductRelease.data_product_id == product_id
    total = (
        db.scalar(select(func.count()).select_from(DataProductRelease).where(condition))
        or 0
    )
    rows = db.scalars(
        select(DataProductRelease)
        .where(condition)
        .order_by(*semantic_release_order())
        .offset(offset)
        .limit(limit)
    )
    # Enriched display fields never mutate the immutable actor snapshot or publication report.
    from app.data_products.detail_service import release_summary

    items = []
    for row in rows:
        item = ReleaseResponse.model_validate(row)
        summary = release_summary(row, db)
        item.publisher_name = summary.publisher.name if summary.publisher else None
        item.change_summary = summary.change_summary
        item.compatibility_status = summary.compatibility
        items.append(item)
    return ReleasePage(
        items=items,
        total=total,
        offset=offset,
        limit=limit,
    )


def list_release_history(
    product_id: int, db: Session, actor: Principal, *, offset: int, limit: int
) -> ReleaseHistoryPage:
    page = list_releases(product_id, db, actor, offset=offset, limit=limit)
    return ReleaseHistoryPage(
        items=[ReleaseSummary.model_validate(item) for item in page.items],
        total=page.total,
        offset=page.offset,
        limit=page.limit,
    )


def drift(
    product_id: int, version: str, db: Session, actor: Principal
) -> DriftResponse:
    if isinstance(actor, ApplicationPrincipal):
        raise HTTPException(
            403, "Applications may retrieve stored releases, not live drift evidence"
        )
    release = read_release(product_id, version, db, actor)
    document = release.declaration
    root = RootProfile.model_validate(extension(document.get("customProperties")))
    elements = release.schema_snapshot.get("elements")
    if not isinstance(elements, dict):
        raise HTTPException(409, "Release snapshot is unavailable")
    missing: list[int] = []
    outputs: dict[str, tuple[OutputElement, Asset]] = {}
    changed: list[str] = []
    for name, value in elements.items():
        if not isinstance(value, dict) or not isinstance(value.get("asset_id"), int):
            raise HTTPException(409, "Release snapshot is unavailable")
        asset_id = value.get("asset_id")
        if not isinstance(asset_id, int):
            raise HTTPException(409, "Release Asset identity is unavailable")
        asset = db.get(Asset, asset_id)
        if asset is None:
            missing.append(asset_id)
            changed.append(name)
            continue
        mapping = OutputElement.model_validate(
            {
                "logical_name": name.rsplit("/", 1)[-1],
                "kind": value["kind"],
                "qualified_name": value["qualified_name"],
                "parent": value["parent"],
            }
        )
        outputs[name] = (mapping, asset)
        if (
            asset.external_qualified_name != mapping.qualified_name
            or asset.status != "active"
            or asset.asset_type.code != mapping.kind
            or (
                mapping.kind in okf_assets.BUNDLE_TYPES
                and not db.scalar(
                    select(okf_assets.eligible()).where(Asset.id == asset_id)
                )
            )
        ):
            changed.append(name)
    inputs: dict[str, tuple[OutputElement, Asset]] = {}
    historical_inputs = release.schema_snapshot.get("inputs")
    if isinstance(historical_inputs, dict):
        for name, value in historical_inputs.items():
            if not isinstance(value, dict) or not isinstance(
                value.get("asset_id"), int
            ):
                raise HTTPException(409, "Release input evidence is unavailable")
            asset_id = value.get("asset_id")
            if not isinstance(asset_id, int):
                raise HTTPException(409, "Release input identity is unavailable")
            asset = db.get(Asset, asset_id)
            if asset is None:
                missing.append(asset_id)
                changed.append("$inputs")
            else:
                mapping = OutputElement.model_validate(
                    {key: item for key, item in value.items() if key != "asset_id"}
                )
                inputs[name] = (mapping, asset)
                if (
                    asset.external_qualified_name != mapping.qualified_name
                    or asset.status != "active"
                ):
                    changed.append("$inputs")
    if isinstance(actor, AgentPrincipal | ApplicationPrincipal) and any(
        asset.source_system is None or asset.effective_domain_id != root.domain_id
        for _mapping, asset in [*outputs.values(), *inputs.values()]
    ):
        raise HTTPException(403, "Current catalog evidence is outside the agent domain")
    current = schema_snapshot(
        db, outputs, inputs, require_complete=False, expand_columns=False
    )
    current_elements = current["elements"]
    if isinstance(current_elements, dict):
        for name in outputs:
            # Legacy releases never captured descriptions; absence cannot prove metadata drift.
            before, after = elements[name], current_elements[name]
            # Normalize temporary comparison views, never the older release's stored JSON or hash.
            if isinstance(before, dict) and isinstance(after, dict):
                for key in ("attributes", "metadata"):
                    prior, live = before.get(key), after.get(key)
                    if isinstance(prior, dict) and isinstance(live, dict):
                        before = {**before, key: normalize_schema_facts(prior)}
                        after = {**after, key: normalize_schema_facts(live)}
            if release.schema_snapshot.get("snapshot_version") != 2 and isinstance(
                after, dict
            ):
                attributes = after.get("attributes")
                if isinstance(attributes, dict):
                    after = {
                        **after,
                        "attributes": {
                            key: value
                            for key, value in attributes.items()
                            if key in SCHEMA_ATTRIBUTES
                        },
                    }
            if (
                isinstance(before, dict)
                and isinstance(after, dict)
                and "description" not in before
            ):
                after = {
                    key: value for key, value in after.items() if key != "description"
                }
            if not same_schema_value(before, after):
                changed.append(name)
    if current["relationships"] != release.schema_snapshot.get("relationships"):
        changed.append("$relationships")
    membership = set(
        db.scalars(
            select(DataProductAsset.asset_id).where(
                DataProductAsset.data_product_id == product_id
            )
        )
    )
    expected = snapshot_asset_ids(release.schema_snapshot)
    return DriftResponse(
        data_product_id=product_id,
        version=version,
        changed_logical_elements=sorted(set(changed)),
        missing_asset_ids=sorted(missing),
        membership_matches=membership == expected,
        limitations=LIMITATIONS,
    )
