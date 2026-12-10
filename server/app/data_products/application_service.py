"""Application publication keeps domain scope, server identity and ownership explicit."""

import hashlib
from uuid import uuid4

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import func, or_, select
from sqlalchemy.engine import RowMapping
from sqlalchemy.orm import Session

from app.assets.model import Asset, AssetType
from app.audit.service import set_audit_actor
from app.authorization.contribution_catalogue import ContributionAction
from app.authorization.principal import ApplicationPrincipal, PublicationPrincipal
from app.data_products import publication_service as publication
from app.data_products.application_schemas import (
    ApplicationCreateRequest,
    ApplicationProductAsset,
    ApplicationProductDetail,
    ApplicationProductPage,
    ApplicationProductRelease,
    ApplicationProductResult,
    ApplicationProductSummary,
    ApplicationPublicationAuthority,
    ApplicationUpdateRequest,
    ApplicationValidationRequest,
)
from app.data_products.compatibility_schemas import (
    ProductCompatibilityResponse,
    SourceCompatibilityAssessment,
)
from app.data_products.compatibility_service import latest_assessments
from app.data_products.contributions import require_product_contribution
from app.data_products.declaration_errors import declaration_error
from app.data_products.model import (
    ApplicationProductCreation,
    DataProduct,
    DataProductAsset,
    DataProductRelease,
)
from app.data_products.odps_validation import parse_declaration
from app.data_products.publication_schemas import (
    PublicationRequest,
    PublicationValidation,
    PublishRequest,
    semantic_version,
)
from app.data_products.review import enqueue_review
from app.data_products.review_read import read_current_review_score
from app.domains.model import Domain
from app.external_agents.model import ExternalApplication
from app.external_applications.service import (
    current_application,
)
from app.users.model import User


def require_application(
    actor: PublicationPrincipal, permission: str
) -> ApplicationPrincipal:
    # Service callers obey the same application-only capability boundary as the HTTP adapter.
    if not isinstance(actor, ApplicationPrincipal):
        raise HTTPException(
            403, "Use an enabled external application token for this API"
        )
    publication.require_application_permission(actor, permission, actor.domain_id)
    return actor


def product_projection():
    # Discovery deliberately selects no Assets, declaration text, schema snapshots or user credentials.
    return (
        select(
            DataProduct.id,
            DataProduct.family_id,
            DataProduct.family_public_id,
            DataProduct.environment,
            DataProduct.major_version,
            DataProduct.predecessor_id,
            DataProduct.name,
            DataProduct.definition.label("description"),
            DataProduct.type,
            DataProduct.update_frequency,
            DataProduct.status,
            DataProduct.current_published_version,
            DataProduct.domain_id,
            Domain.name.label("domain_name"),
            DataProduct.ownership_acknowledged,
            DataProduct.certification_status,
            DataProduct.last_updated,
            User.id.label("owner_id"),
            User.username.label("owner_username"),
            User.email.label("owner_email"),
            User.firstname.label("owner_firstname"),
            User.lastname.label("owner_lastname"),
            User.display_name.label("owner_display_name"),
            User.is_disabled.label("owner_is_disabled"),
        )
        .join(Domain, Domain.id == DataProduct.domain_id)
        .join(User, User.id == DataProduct.data_product_owner_id)
    )


def product_summary(values: RowMapping) -> ApplicationProductSummary:
    # Public owner details are a small nested projection, never a serialized User record.
    return ApplicationProductSummary.model_validate(
        {
            **values,
            "owner": {
                field: values["owner_" + field]
                for field in (
                    "id",
                    "username",
                    "email",
                    "firstname",
                    "lastname",
                    "display_name",
                    "is_disabled",
                )
            },
        }
    )


def list_products(
    db: Session,
    actor: PublicationPrincipal,
    *,
    offset: int = 0,
    limit: int = 50,
    search: str = "",
) -> ApplicationProductPage:
    # Counts and pagination describe published major entries, not distinct display names or families.
    application = require_application(actor, "data_product_get")
    if offset < 0 or not 1 <= limit <= 100:
        raise declaration_error(
            "Use a nonnegative offset and a limit between 1 and 100.",
            "PRODUCT_PAGINATION",
        )
    scope = [
        DataProduct.domain_id == application.domain_id,
        DataProduct.status == "published",
        DataProduct.current_published_version.is_not(None),
    ]
    if search.strip():
        # Literal name and description matching stays within published, same-domain Product entries.
        scope.append(
            or_(
                DataProduct.name.contains(search.strip(), autoescape=True),
                DataProduct.definition.contains(search.strip(), autoescape=True),
            )
        )
    total = db.scalar(select(func.count()).select_from(DataProduct).where(*scope))
    rows = db.execute(
        product_projection()
        .where(*scope)
        .order_by(DataProduct.id)
        .offset(offset)
        .limit(limit)
    ).mappings()
    return ApplicationProductPage(
        domain_id=application.domain_id,
        items=[product_summary(row) for row in rows],
        total=total or 0,
        offset=offset,
        limit=limit,
    )


def read_product(
    product_id: int, db: Session, actor: PublicationPrincipal
) -> ApplicationProductDetail:
    # A missing and a foreign-domain Product have the same response, including for guessed numeric IDs.
    application = require_application(actor, "data_product_get")
    row = (
        db.execute(
            product_projection()
            .add_columns(
                DataProduct.compatibility_status,
                DataProduct.compatibility_checked_at,
            )
            .where(
                DataProduct.id == product_id,
                DataProduct.domain_id == application.domain_id,
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise HTTPException(
            404, "Data Product not found in the application's Data Domain"
        )
    summary = product_summary(row)
    release = None
    if summary.current_published_version is not None:
        stored_release = (
            db.execute(
                select(
                    DataProductRelease.id,
                    DataProductRelease.version,
                    DataProductRelease.declaration_yaml,
                    DataProductRelease.created_at,
                ).where(
                    DataProductRelease.data_product_id == product_id,
                    DataProductRelease.version == summary.current_published_version,
                )
            )
            .mappings()
            .one_or_none()
        )
        if stored_release is None or stored_release["declaration_yaml"] is None:
            raise declaration_error(
                "The Product's published release or stored YAML is unavailable. Ask a steward to review its publication history.",
                "PUBLICATION_HISTORY_REQUIRED",
                "/current_release",
                status=409,
            )
        release = ApplicationProductRelease.model_validate(stored_release)
    assets = list(
        db.execute(
            select(
                Asset.id,
                Asset.name,
                Asset.description,
                Asset.external_qualified_name.label("qualified_name"),
                AssetType.code.label("kind"),
                Asset.status,
                Asset.scan_eligible,
                Asset.effective_domain_id.label("domain_id"),
            )
            .join(DataProductAsset, DataProductAsset.asset_id == Asset.id)
            .join(AssetType, AssetType.id == Asset.asset_type_id)
            .where(DataProductAsset.data_product_id == product_id)
            .order_by(Asset.id)
            .execution_options(include_excluded_assets=True)
        ).mappings()
    )
    if any(asset["domain_id"] != application.domain_id for asset in assets):
        raise declaration_error(
            "This Product has Asset memberships outside the application's Data Domain. Ask a steward to review its memberships.",
            "ASSET_DOMAIN",
            "/assets",
            status=403,
        )
    # Only expose current-release scan evidence after Product and membership domain checks pass.
    assessments = latest_assessments(release.id, db) if release is not None else {}
    compatibility = ProductCompatibilityResponse(
        data_product_id=product_id,
        version=summary.current_published_version,
        status=row["compatibility_status"],
        checked_at=row["compatibility_checked_at"],
        sources=[
            SourceCompatibilityAssessment.model_validate(assessments[key])
            for key in sorted(assessments)
        ],
    )
    return ApplicationProductDetail(
        **summary.model_dump(),
        compatibility_status=compatibility.status,
        review_score=read_current_review_score(db, product_id, summary.last_updated),
        compatibility=compatibility,
        assets=[ApplicationProductAsset.model_validate(asset) for asset in assets],
        current_release=release,
    )


def create_product(
    data: ApplicationCreateRequest,
    idempotency_key: str,
    db: Session,
    actor: PublicationPrincipal,
) -> ApplicationProductResult:
    # The receipt and ownership draft commit together; a lost response cannot create a second family.
    application = require_application(actor, "data_product_create_publication_draft")
    if not idempotency_key.strip() or len(idempotency_key) > 128:
        raise declaration_error(
            "Provide a nonblank Idempotency-Key of at most 128 characters.",
            "IDEMPOTENCY_KEY",
            "/headers/Idempotency-Key",
        )
    with publication.publication_operation(db):
        registration = db.get(
            ExternalApplication,
            application.application_id,
            with_for_update=True,
            populate_existing=True,
        )
        if (
            registration is None
            or registration.deleted_at is not None
            or not registration.enabled
            or registration.domain_id != application.domain_id
        ):
            raise HTTPException(
                401, "The external application is no longer active in this Data Domain"
            )
        # The token's registered domain is authoritative, including retries of a creation request.
        require_product_contribution(
            db, application, ContributionAction.CREATE, [application.domain_id]
        )
        document = parse_declaration(data.declaration, family_public_id=str(uuid4()))
        fingerprint = publication.content_hash(
            {key: value for key, value in document.items() if key != "id"}
        )
        key_hash = hashlib.sha256(idempotency_key.encode("utf-8")).hexdigest()
        receipt = db.scalar(
            select(ApplicationProductCreation)
            .where(
                ApplicationProductCreation.application_id == application.application_id,
                ApplicationProductCreation.key_sha256 == key_hash,
            )
            .with_for_update()
        )
        if receipt is not None:
            if receipt.declaration_sha256 != fingerprint:
                raise declaration_error(
                    "This Idempotency-Key was already used with a different declaration. Retry the original request or use a new key.",
                    "IDEMPOTENCY_CONFLICT",
                    "/headers/Idempotency-Key",
                    status=409,
                )
            if receipt.data_product_id is None:
                raise declaration_error(
                    "The Product created by this request was deleted. Use a new Idempotency-Key for a new Product.",
                    "CREATED_PRODUCT_DELETED",
                    "/headers/Idempotency-Key",
                    status=410,
                )
            detail = read_product(receipt.data_product_id, db, application)
            pending = detail.current_published_version is None
            result = ApplicationProductResult(
                message="This Product is awaiting human ownership acknowledgement; publication requires a separate publish grant."
                if pending
                else "This creation request already completed. Returning the existing Product.",
                outcome="ownership_pending" if pending else "existing",
                data_product=detail,
            )
        else:
            draft = publication.create_draft(
                PublishRequest(declaration=document, confirmed=True),
                db,
                application,
                publish_on_acknowledgement="data_product_publish"
                in application.permissions,
                commit=False,
            )
            db.add(
                ApplicationProductCreation(
                    application_id=application.application_id,
                    key_sha256=key_hash,
                    declaration_sha256=fingerprint,
                    data_product_id=draft.id,
                )
            )
            db.flush()
            result = ApplicationProductResult(
                message="This major is awaiting UI ownership acknowledgement. Publication requires a publish grant and human acknowledgement. Poll the returned Product ID for progress.",
                outcome="ownership_pending",
                data_product=read_product(draft.id, db, application),
            )
        db.commit()
        return result


def publication_request(
    product_id: int,
    data: ApplicationValidationRequest,
    db: Session,
    actor: PublicationPrincipal,
) -> PublicationRequest:
    # Numeric paths resolve family identity; version selects this major or its immediate successor.
    application = require_application(actor, "data_product_get")
    product = publication.readable_product(product_id, db, application)
    document = parse_declaration(
        data.declaration, family_public_id=product.family_public_id
    )
    try:
        major = semantic_version(publication.text(document, "version"))[0]
    except ValueError:
        raise declaration_error(
            "Provide a normal semantic version such as 1.0.1, 1.1.0 or 2.0.0.",
            "VERSION_PROGRESSION",
            "/version",
        ) from None
    if major == product.major_version:
        return PublicationRequest(
            declaration=document,
            data_product_id=product.id,
            expected_current_version=data.expected_current_version,
            expected_revision=data.expected_revision,
        )
    if major != product.major_version + 1:
        raise declaration_error(
            "Target this Product's major version or its immediate next major. Use the Product ID returned by the latest major publication.",
            "VERSION_PROGRESSION",
            "/version",
            status=409,
        )
    # Recheck the predecessor under the standard family-first lock; exact release retries still reach the core receipt checks.
    product = publication.lock_product(product_id, db)
    existing_release = (
        db.scalar(
            select(DataProductRelease.id)
            .join(DataProduct, DataProduct.id == DataProductRelease.data_product_id)
            .where(
                DataProduct.family_id == product.family_id,
                DataProduct.domain_id == application.domain_id,
                DataProduct.environment == product.environment,
                DataProduct.predecessor_id == product.id,
                DataProductRelease.version == publication.text(document, "version"),
            )
            .with_for_update()
        )
        if product.current_published_version != data.expected_current_version
        else None
    )
    if (
        product.current_published_version != data.expected_current_version
        and existing_release is None
    ):
        raise declaration_error(
            "The predecessor's published version changed. Read the Product and supply its current_published_version as expected_current_version.",
            "PUBLICATION_CONFLICT",
            "/expected_current_version",
            status=409,
        )
    return PublicationRequest(
        declaration=document,
        family_id=product.family_id,
        predecessor_id=product.id,
        expected_revision=data.expected_revision,
    )


def validate_update(
    product_id: int,
    data: ApplicationValidationRequest,
    db: Session,
    actor: PublicationPrincipal,
) -> PublicationValidation:
    # Validation exposes the same compatibility and ownership gates without publishing or claiming Assets.
    application = require_application(actor, "data_product_validate_publication")
    request = publication_request(product_id, data, db, application)
    result = publication.validate_publication(request, db, application)
    if request.predecessor_id is not None and result.existing_release_id is None:
        return result.model_copy(
            update={
                "ready_to_publish": False,
                "approval_requirements": result.approval_requirements.model_copy(
                    update={
                        "ownership_draft_required": True,
                        "owner_acknowledgement_required": True,
                    }
                ),
            }
        )
    return result


def pending_major(
    request: PublicationRequest, db: Session, actor: ApplicationPrincipal
) -> DataProduct | None:
    # Identical requests can discover their pending major without creating another task or changing the owner's proposal.
    assert isinstance(request.declaration, dict)
    if request.data_product_id is not None:
        product = publication.lock_product(request.data_product_id, db)
    else:
        try:
            root, _reference, _path = publication.publication_root(
                request.declaration, actor, programmatic=True
            )
        except ValidationError as exc:
            raise publication.profile_errors(
                exc,
                publication.extension_path(
                    request.declaration.get("customProperties"), "/customProperties"
                ),
            ) from None
        product = db.scalar(
            select(DataProduct)
            .where(
                DataProduct.family_id == request.family_id,
                DataProduct.predecessor_id == request.predecessor_id,
                DataProduct.domain_id == actor.domain_id,
                DataProduct.major_version
                == semantic_version(publication.text(request.declaration, "version"))[
                    0
                ],
                DataProduct.environment == root.environment,
                DataProduct.current_published_version.is_(None),
            )
            .with_for_update()
        )
    if product is None or product.current_published_version is not None:
        return None
    proposal = product.publication_proposal
    if proposal is None or "application_publication" not in proposal:
        return None
    proposed_declaration = proposal.get("declaration")
    if not isinstance(proposed_declaration, dict) or publication.content_hash(
        proposed_declaration
    ) != publication.content_hash(request.declaration):
        raise declaration_error(
            "This major already has a declaration awaiting ownership acknowledgement. Retry its original declaration or ask a steward to review the pending proposal.",
            "OWNERSHIP_PROPOSAL_CONFLICT",
            "/declaration",
            status=409,
        )
    return product


def ownership_pending_result(
    product_id: int, db: Session, actor: ApplicationPrincipal, *, new_major: bool
) -> ApplicationProductResult:
    # Pending major responses are explicitly not publication success receipts.
    return ApplicationProductResult(
        message="This major is awaiting UI ownership acknowledgement. Acceptance through My tasks will publish its staged declaration, YAML and release. Poll the returned Product ID for progress.",
        outcome="ownership_pending",
        data_product=read_product(product_id, db, actor),
        created_new_major=new_major,
    )


def update_product(
    product_id: int,
    data: ApplicationUpdateRequest,
    db: Session,
    actor: PublicationPrincipal,
) -> ApplicationProductResult:
    # Publish through the existing locked workflow and assemble the scoped response before committing.
    application = require_application(actor, "data_product_publish")
    with publication.publication_operation(db):
        set_audit_actor(db, application)
        request = publication_request(product_id, data, db, application)
        # Prevent both pending-major retries and new publications while the registered domain is restricted.
        require_product_contribution(
            db, application, ContributionAction.EDIT, [application.domain_id]
        )
        staged = pending_major(request, db, application)
        if staged is None and request.predecessor_id is not None:
            plan = publication.plan_publication(request, db, application, publish=False)
            if plan.existing_release is None:
                preview = publication.publication_validation(plan, db, application)
                publication.verify_revision(request, plan, preview)
                staged = publication.stage_major_proposal(
                    plan,
                    db,
                    application,
                    publication_method="programmatic",
                    proposal=publication.application_ownership_proposal(
                        plan.document, application
                    ),
                )
                enqueue_review(staged, db, application)
        if staged is not None:
            result = ownership_pending_result(
                staged.id, db, application, new_major=staged.id != product_id
            )
            db.commit()
            return result
        release = publication.publish(
            PublishRequest(**request.model_dump(), confirmed=True),
            db,
            application,
            channel="api",
            commit=False,
        )
        result = ApplicationProductResult(
            message=f"Data Product release {release.version} published successfully.",
            outcome="published",
            data_product=read_product(release.data_product_id, db, application),
            release_id=release.id,
            published_version=release.version,
            created_new_major=release.data_product_id != product_id,
        )
        from app.assets.history_service import finalize_history_unit

        finalize_history_unit(db)
        db.commit()
        return result


def publish_acknowledged_major(product: DataProduct, db: Session, owner: User) -> None:
    # UI acceptance completes the deferred application request atomically, without giving the application human consent powers.
    proposal = product.publication_proposal
    if proposal is None or "application_publication" not in proposal:
        return
    if (
        product.data_product_owner_id != owner.id
        or not product.ownership_acknowledged
        or product.current_published_version is not None
    ):
        raise declaration_error(
            "Only the assigned owner's first acknowledgement can publish this staged major.",
            "OWNER_ACKNOWLEDGEMENT",
            status=409,
        )
    # Recheck before flushing the person's acceptance; the shared publisher separately checks the application.
    require_product_contribution(
        db, owner, ContributionAction.PUBLISH, [product.domain_id]
    )
    try:
        authority = ApplicationPublicationAuthority.model_validate(
            proposal["application_publication"]
        )
    except ValidationError:
        raise declaration_error(
            "The staged application's publication authority is invalid. Ask a steward to review the proposal.",
            "PUBLICATION_AUTHORIZATION",
            status=409,
        ) from None
    declaration = proposal.get("declaration")
    if not isinstance(declaration, dict):
        raise declaration_error(
            "The staged declaration is unavailable. Ask a steward to review the proposal.",
            "DECLARATION_PARSE",
            status=409,
        )

    def current_publisher() -> ApplicationPrincipal:
        # Keep the originating credential and live publication grants locked through the release transaction.
        try:
            with db.no_autoflush:
                return current_application(
                    db,
                    authority.application_id,
                    authority.credential_id,
                    product.domain_id,
                    {"data_product_publish", "data_product_publish.nominate_owner"},
                    lock=True,
                )
        except HTTPException as error:
            raise declaration_error(
                "The requesting application's credential or publication authority is no longer valid. Ask a steward to review the proposal.",
                "PUBLICATION_AUTHORIZATION",
                status=403 if error.status_code == 403 else 409,
            ) from None

    actor = current_publisher()
    # Record the person's acceptance before release writes switch attribution to the requesting application.
    db.flush()
    publication.publish(
        PublishRequest(
            declaration=declaration, data_product_id=product.id, confirmed=True
        ),
        db,
        actor,
        channel="api",
        commit=False,
    )
    # Expiry can pass while publication checks and writes run under the credential lock.
    current_publisher()
