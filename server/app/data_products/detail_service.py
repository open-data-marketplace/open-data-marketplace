"""Project authorized immutable publication evidence without consulting live schema facts."""

import re

import yaml
from fastapi import HTTPException
from pydantic import JsonValue, TypeAdapter
from sqlalchemy import cast, func, select, type_coerce
from sqlalchemy.dialects.postgresql import JSONB, JSONPATH
from sqlalchemy.orm import Session
from yaml.nodes import MappingNode, Node, ScalarNode, SequenceNode

from app.audit.model import AuditRecord
from app.authorization import policy
from app.authorization.contribution_capabilities import (
    availability,
)
from app.authorization.contribution_catalogue import ContributionSubject
from app.authorization.principal import AgentPrincipal, Principal, PublicationPrincipal
from app.data_products import publication_service as publishing
from app.data_products.detail_schemas import (
    AssetMajorMembership,
    DeclarationSection,
    NextMajorCandidate,
    ProductAssetMemberships,
    ProductMajorSummary,
    ProductPublicationDetail,
    PublicationActor,
    PublicationCheck,
    PublicationPermissions,
    PublicationReleaseSummary,
    PublicationReleaseSummaryPage,
    ReleaseYamlResponse,
)
from app.data_products.model import DataProduct, DataProductAsset, DataProductRelease
from app.data_products.odps_validation import MAX_DOCUMENT_BYTES, DeclarationLoader
from app.data_products.publication_schemas import Channel, ReleaseProvenance
from app.external_agents.model import ExternalAgent, ExternalApplication
from app.users.model import User


def actor_identity(
    db: Session,
    user_id: int | None,
    agent_id: int | None,
    snapshot: dict[str, JsonValue] | None = None,
    application_id: int | None = None,
) -> PublicationActor | None:
    # Account names describe the real actor; missing accounts retain only recorded identity.
    if user_id is None and agent_id is None and application_id is None and snapshot:
        saved_id = snapshot.get("id")
        if (
            isinstance(saved_id, int)
            and not isinstance(saved_id, bool)
            and saved_id > 0
        ):
            if snapshot.get("kind") == "user":
                user_id = saved_id
            elif snapshot.get("kind") == "external_agent":
                agent_id = saved_id
            elif snapshot.get("kind") == "external_application":
                application_id = saved_id
    if user_id is not None:
        user = db.get(User, user_id)
        name = (
            (
                user.display_name
                or " ".join(part for part in (user.firstname, user.lastname) if part)
                or user.username
            )
            if user
            else None
        )
        kind = "user"
        identity = user_id
    elif application_id is not None:
        application = db.get(ExternalApplication, application_id)
        name = application.name if application else None
        kind = "external_application"
        identity = application_id
    elif agent_id is not None:
        agent = db.get(ExternalAgent, agent_id)
        name = agent.name if agent else None
        kind = "external_agent"
        identity = agent_id
    else:
        return None
    saved = snapshot.get("name") if snapshot else None
    return PublicationActor(
        kind=kind, id=identity, name=name or (saved if isinstance(saved, str) else None)
    )


def recorded_checks(release: DataProductRelease) -> list[PublicationCheck]:
    # Only explicit publication receipts establish success, never present-day references.
    report = release.validation_report
    names = report.get("checks")
    names = names if isinstance(names, list) else []
    checks = []
    for key, label, required in (
        (
            "specification",
            "Specification validation",
            {"pinned_odps_schema", "marketplace_profile"},
        ),
        ("asset_references", "Asset-reference resolution", {"exact_authorized_assets"}),
        ("owner", "Owner verification", {"eligible_owner"}),
    ):
        evidence = required.issubset({name for name in names if isinstance(name, str)})
        status = (
            "passed"
            if evidence and report.get("valid") is True
            else "failed"
            if evidence and report.get("valid") is False
            else "unknown"
        )
        checks.append(PublicationCheck(key=key, label=label, status=status))
    compatibility = report.get("compatibility")
    comparison = report.get("comparison")
    status = "unknown"
    detail = None
    if isinstance(comparison, dict):
        detail_value = comparison.get("interface_compatibility")
        detail = detail_value if isinstance(detail_value, str) else None
        if comparison.get("permitted") is False:
            status = "failed"
        elif comparison.get("permitted") is True:
            if (
                isinstance(compatibility, dict)
                and compatibility.get("level") == "initial"
            ):
                status = "initial"
            elif (
                isinstance(compatibility, dict)
                and compatibility.get("level") == "major"
            ):
                status = "new_major"
            elif detail == "catalog_proven":
                status = "passed"
    checks.append(
        PublicationCheck(
            key="compatibility",
            label="Compatibility outcome",
            status=status,
            detail=detail,
        )
    )
    return checks


def release_summary(
    release: DataProductRelease, db: Session
) -> PublicationReleaseSummary:
    # Summaries use the selected release's recorded actor, provenance and change report.
    provenance = ReleaseProvenance(
        repository=release.source_repository,
        commit=release.source_commit,
        pipeline=release.source_pipeline,
        run=release.source_run,
    )
    comparison = release.validation_report.get("comparison")
    changes = comparison.get("changes", []) if isinstance(comparison, dict) else []
    return PublicationReleaseSummary(
        id=release.id,
        data_product_id=release.data_product_id,
        version=release.version,
        published_at=release.created_at,
        channel=TypeAdapter(Channel).validate_python(release.channel),
        publisher=actor_identity(
            db,
            release.actor_user_id,
            release.actor_agent_id,
            release.actor_snapshot,
            release.actor_application_id,
        ),
        provenance=provenance if any(provenance.model_dump().values()) else None,
        compatibility=recorded_checks(release)[-1].status,
        change_summary=[
            code
            for change in changes
            if isinstance(change, dict) and isinstance(code := change.get("code"), str)
        ]
        if isinstance(changes, list)
        else [],
    )


def list_release_summaries(
    product_id: int, db: Session, actor: Principal, *, offset: int, limit: int
) -> PublicationReleaseSummaryPage:
    # Summary reads share release-history authority without fetching declarations, snapshots or full reports.
    publishing.readable_product(
        product_id, db, actor, tool_name="data_product_list_releases"
    )
    publishing.validate_history_pagination(offset, limit)
    condition = DataProductRelease.data_product_id == product_id
    total = (
        db.scalar(select(func.count()).select_from(DataProductRelease).where(condition))
        or 0
    )
    report = DataProductRelease.validation_report
    rows = db.execute(
        select(
            DataProductRelease.id,
            DataProductRelease.data_product_id,
            DataProductRelease.version,
            DataProductRelease.created_at,
            DataProductRelease.channel,
            DataProductRelease.actor_user_id,
            DataProductRelease.actor_agent_id,
            DataProductRelease.actor_application_id,
            DataProductRelease.actor_snapshot,
            DataProductRelease.source_repository,
            DataProductRelease.source_commit,
            DataProductRelease.source_pipeline,
            DataProductRelease.source_run,
            report["comparison"]["permitted"].as_boolean().label("permitted"),
            report["comparison"]["interface_compatibility"]
            .as_string()
            .label("interface_compatibility"),
            report["compatibility"]["level"].as_string().label("level"),
            type_coerce(
                func.jsonb_path_query_array(
                    report, cast("$.comparison.changes[*].code", JSONPATH)
                ),
                JSONB,
            ).label("change_codes"),
        )
        .where(condition)
        .order_by(*publishing.semantic_release_order())
        .offset(offset)
        .limit(limit)
    )
    items = []
    for row in rows:
        values = dict(row._mapping)
        codes = values.pop("change_codes")
        # Reuse the recorded-evidence mapper with only its required immutable fields, never live schema data.
        selected_report = {
            "comparison": {
                "permitted": values.pop("permitted"),
                "interface_compatibility": values.pop("interface_compatibility"),
                "changes": [{"code": code} for code in codes if isinstance(code, str)]
                if isinstance(codes, list)
                else [],
            },
            "compatibility": {"level": values.pop("level")},
        }
        release = DataProductRelease(**values, validation_report=selected_report)
        items.append(release_summary(release, db))
    return PublicationReleaseSummaryPage(
        items=items, total=total, offset=offset, limit=limit
    )


def major_summary(
    product: DataProduct, viewing_id: int, latest: int | None
) -> ProductMajorSummary:
    # Lifecycle is explicit; older existence alone never means maintained.
    return ProductMajorSummary(
        id=product.id,
        name=product.name,
        major_version=product.major_version,
        environment=product.environment,
        predecessor_id=product.predecessor_id,
        current_published_version=product.current_published_version,
        status=product.status,
        is_viewing=product.id == viewing_id,
        is_latest_major=product.major_version == latest,
    )


def publication_detail(
    product_id: int, db: Session, actor: Principal
) -> ProductPublicationDetail:
    # Family reads share Product visibility and do not disclose out-of-domain agent siblings.
    product = publishing.readable_product(product_id, db, actor)
    condition = [
        DataProduct.family_id == product.family_id,
        DataProduct.environment == product.environment,
    ]
    if isinstance(actor, AgentPrincipal):
        condition.append(DataProduct.domain_id == actor.domain_id)
    siblings = list(
        db.scalars(
            select(DataProduct).where(*condition).order_by(DataProduct.major_version)
        )
    )
    published = [sibling for sibling in siblings if sibling.current_published_version]
    latest = max((sibling.major_version for sibling in published), default=None)
    can_manage = isinstance(actor, User) and policy.can_manage_data_product(
        db, product, actor
    )
    contribution = availability(
        db, actor, ContributionSubject.DATA_PRODUCT, product.domain_id
    )
    can_manage = can_manage and contribution.allowed
    can_publish = False
    if isinstance(actor, User):
        try:
            publishing.require_publisher(db, actor, product.domain_id, publish=True)
            can_publish = contribution.allowed
        except HTTPException as error:
            if error.status_code != 403:
                raise
    next_version = publishing.next_major_version(product)
    exists = (
        db.scalar(
            select(DataProduct.id).where(
                DataProduct.family_id == product.family_id,
                DataProduct.environment == product.environment,
                DataProduct.major_version == product.major_version + 1,
            )
        )
        is not None
    )
    reason = (
        contribution.denial.message
        if contribution.denial is not None
        else "Publication permission required"
        if not can_publish
        else "Publish this major before proposing its successor"
        if not product.current_published_version
        else "The next major already exists"
        if exists
        else None
    )
    # A creation receipt is the sole evidence for creation actor, not Owner or first Publisher.
    creation = db.scalar(
        select(AuditRecord)
        .where(
            AuditRecord.object_type == "data_product",
            AuditRecord.object_id == str(product.id),
            AuditRecord.operation == "create",
        )
        .order_by(AuditRecord.timestamp, AuditRecord.id)
        .limit(1)
    )
    release = product.current_published_release
    return ProductPublicationDetail(
        data_product_id=product.id,
        family_id=product.family_id,
        family_public_id=product.family_public_id,
        major_version=product.major_version,
        environment=product.environment,
        predecessor_id=product.predecessor_id,
        publication_method=product.publication_method,
        creation_method_known=product.creation_method_known,
        creation_actor=actor_identity(
            db,
            creation.user_id,
            creation.agent_id,
            application_id=creation.application_id,
        )
        if creation
        else None,
        current_release=release_summary(release, db) if release else None,
        siblings=[major_summary(sibling, product.id, latest) for sibling in siblings],
        next_major=NextMajorCandidate(
            version=next_version,
            family_id=product.family_id,
            predecessor_id=product.id,
            available=reason is None,
            reason=reason,
        ),
        permissions=PublicationPermissions(
            can_manage=can_manage,
            can_publish=can_publish,
            can_create_major=reason is None,
            managed_version=product.current_published_version is not None,
        ),
    )


def declaration_sections(text: str) -> list[DeclarationSection]:
    # Node marks locate sections in original text without rewriting comments, order or whitespace.
    if len(text) > MAX_DOCUMENT_BYTES or len(text.encode("utf-8")) > MAX_DOCUMENT_BYTES:
        return []
    try:
        root = yaml.compose(text, Loader=DeclarationLoader)
    except (HTTPException, yaml.YAMLError):
        # Older releases can still show their original text when section navigation is unavailable.
        return []
    anchors: dict[str, int] = {}

    def walk(node: Node, path: tuple[str, ...]) -> None:
        if isinstance(node, MappingNode):
            for key, value in node.value:
                if not isinstance(key, ScalarNode):
                    continue
                child = (*path, key.value)
                section = (
                    "product_details"
                    if not path
                    and key.value in {"apiVersion", "kind", "id", "name", "description"}
                    else "release_version"
                    if not path and key.value == "version"
                    else "ownership"
                    if not path and key.value == "team"
                    else "output_schema"
                    if child[0] == "outputPorts"
                    and key.value in {"schema", "schemaDefinition", "schemaProperties"}
                    else "asset_mappings"
                    if child[0] == "outputPorts" and key.value == "elements"
                    else "provenance"
                    if key.value == "deployment_provenance"
                    else None
                )
                if section is not None:
                    anchors.setdefault(section, key.start_mark.line + 1)
                walk(value, child)
        elif isinstance(node, SequenceNode):
            for index, value in enumerate(node.value):
                walk(value, (*path, str(index)))

    if root is not None:
        walk(root, ())
    labels = {
        "product_details": "Product details",
        "ownership": "Ownership",
        "release_version": "Release version",
        "output_schema": "Output schema",
        "asset_mappings": "Asset mappings",
        "provenance": "Provenance",
    }
    return [
        DeclarationSection(key=key, label=labels[key], line=line)
        for key, line in sorted(anchors.items(), key=lambda item: item[1])
    ]


def release_yaml(
    product_id: int, version: str, db: Session, actor: PublicationPrincipal
) -> ReleaseYamlResponse:
    # Authorization precedes both original YAML reads and immutable normalized serialization.
    release = publishing.read_release(product_id, version, db, actor)
    product = publishing.readable_product(product_id, db, actor)
    original = release.original_submitted_yaml
    generated = original is None and bool(release.declaration)
    text = release.declaration_yaml or original

    slug = (
        re.sub(
            r"[^a-z0-9]+",
            "-",
            str(release.declaration.get("name", "data-product")).lower(),
        ).strip("-")
        or "data-product"
    )
    checks = recorded_checks(release)
    if product.data_format == "unstructured":
        # The release comparison covers catalog references. Marker presence does not assess knowledge.
        checks[-1].label = "Declaration compatibility"
        checks.extend(
            (
                PublicationCheck(
                    key="okf_evidence",
                    label="OKF validation evidence",
                    status="unknown",
                    detail="Not assessed",
                ),
                PublicationCheck(
                    key="knowledge_compatibility",
                    label="Knowledge content compatibility",
                    status="unknown",
                    detail="Not assessed",
                ),
            )
        )
    return ReleaseYamlResponse(
        release=release_summary(release, db),
        yaml_text=text,
        generated=generated,
        source_label="Generated from the published release."
        if generated
        else "Original submitted YAML"
        if original is not None
        else "Declaration unavailable",
        filename=f"{slug[:120]}-v{release.version}.yaml",
        unavailable_reason=None
        if text is not None
        else "No declaration was stored for this release.",
        is_current=product.current_published_version == release.version,
        sections=declaration_sections(text) if text else [],
        checks=checks,
    )


def asset_memberships(
    product_id: int, db: Session, actor: Principal
) -> ProductAssetMemberships:
    # Restrict to this entry's memberships, then project only readable siblings in its family.
    detail = publication_detail(product_id, db, actor)
    ids = list(
        db.scalars(
            select(DataProductAsset.asset_id).where(
                DataProductAsset.data_product_id == product_id
            )
        )
    )
    summaries = {
        sibling.id: sibling for sibling in detail.siblings if sibling.id != product_id
    }
    pairs = db.execute(
        select(DataProductAsset.asset_id, DataProductAsset.data_product_id).where(
            DataProductAsset.asset_id.in_(ids),
            DataProductAsset.data_product_id.in_(summaries),
        )
    ).all()
    grouped: dict[int, list[ProductMajorSummary]] = {asset_id: [] for asset_id in ids}
    for asset_id, sibling_id in pairs:
        grouped[asset_id].append(summaries[sibling_id])
    return ProductAssetMemberships(
        items=[
            AssetMajorMembership(
                asset_id=asset_id,
                siblings=sorted(grouped[asset_id], key=lambda item: item.major_version),
            )
            for asset_id in sorted(ids)
        ]
    )
