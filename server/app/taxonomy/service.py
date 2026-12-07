import hmac
import json
import logging
from dataclasses import asdict
from hashlib import sha256
from pathlib import PurePosixPath

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import app.business_terms.service as business_term_service
import app.relationships.service as relationship_service
import app.relationships.type_service as relationship_type_service
from app.audit.service import set_audit_actor
from app.authorization.contribution_catalogue import ContributionAction as CA
from app.authorization.contributions import require_resource_contribution
from app.business_terms.schemas import BusinessTermCreate
from app.core.config import encryption_key
from app.glossaries.model import Glossary
from app.glossaries.service import require_glossary_access
from app.relationships.schemas import RelationshipCreate, RelationshipTypeCreate
from app.taxonomy.model import TaxonomySourceMapping
from app.taxonomy.schemas import (
    TaxonomyImportIssue,
    TaxonomyImportOptions,
    TaxonomyImportResult,
    TaxonomyImportValidationResponse,
)
from app.taxonomy.validator import TaxonomyImportPlan, TaxonomyImportValidator
from app.users.model import User

logger = logging.getLogger(__name__)


def sanitize_filename(filename: str | None) -> str:
    sanitized = PurePosixPath((filename or "").replace("\\", "/")).name
    sanitized = "".join(
        character for character in sanitized if character.isprintable()
    ).strip()
    return sanitized[:255] or "taxonomy.ttl"


class TaxonomyImportService:
    def __init__(self, validator: TaxonomyImportValidator | None = None) -> None:
        self.validator = validator or TaxonomyImportValidator()

    @staticmethod
    def _preview_token(
        plan: TaxonomyImportPlan,
        actor: User,
        content: bytes,
        options: TaxonomyImportOptions,
    ) -> str:
        payload = {
            "actor": actor.id,
            "glossary": plan.response.glossary_id,
            "owner": plan.owner_id,
            "content": sha256(content).hexdigest(),
            "options": options.model_dump(mode="json"),
            "parsed": asdict(plan.parsed),
            "relationships": [asdict(edge) for edge in plan.relationships_to_create],
            "terms": {
                uri: [row.id, row.row_version] for uri, row in plan.term_matches.items()
            },
            "types": {
                key: [row.id, row.row_version]
                for key, row in plan.relationship_type_matches.items()
            },
            "preview": plan.response.preview.model_dump(mode="json"),
            "warnings": [
                issue.model_dump(mode="json") for issue in plan.response.warnings
            ],
            "relationships_to_skip": plan.relationships_to_skip,
            "source_mappings": {
                uri: [
                    row.id,
                    row.term_id,
                    row.relationship_type_id,
                    row.property_key,
                    row.property_kind,
                    row.domains,
                    row.ranges,
                ]
                for uri, row in plan.source_mappings.items()
            },
        }
        # Parsed diagnostics are Pydantic models rather than dataclasses.
        payload["parsed"]["warnings"] = [
            issue.model_dump(mode="json") for issue in plan.parsed.warnings
        ]
        payload["parsed"]["errors"] = [
            issue.model_dump(mode="json") for issue in plan.parsed.errors
        ]
        return hmac.new(
            encryption_key().get_secret_value().encode(),
            json.dumps(payload, sort_keys=True, separators=(",", ":")).encode(),
            sha256,
        ).hexdigest()

    def validate(
        self,
        db: Session,
        glossary: Glossary,
        actor: User,
        filename: str,
        content: bytes,
        options: TaxonomyImportOptions | None = None,
    ) -> TaxonomyImportValidationResponse:
        options = options or TaxonomyImportOptions()
        plan = self.validator.validate(db, glossary, actor, filename, content, options)
        plan.response.options = options
        if plan.response.success:
            plan.response.preview_token = self._preview_token(
                plan, actor, content, options
            )
        return plan.response

    def import_taxonomy(
        self,
        db: Session,
        glossary: Glossary,
        actor: User,
        filename: str,
        content: bytes,
        options: TaxonomyImportOptions | None = None,
        preview_token: str | None = None,
    ) -> TaxonomyImportResult:
        # Attribute this change before any helper writes or commits.
        set_audit_actor(db, actor)
        options = options or TaxonomyImportOptions()
        locked_glossary = db.scalar(
            select(Glossary)
            .where(Glossary.id == glossary.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if locked_glossary is None:
            raise HTTPException(
                status_code=404, detail="Import glossary no longer exists."
            )
        glossary = locked_glossary
        require_glossary_access(db, glossary, actor)
        require_resource_contribution(db, actor, glossary, CA.IMPORT)
        plan = self.validator.validate(
            db, glossary, actor, filename, content, options, lock=True
        )
        if not plan.response.success:
            db.rollback()
            return TaxonomyImportResult(
                success=False,
                glossary_id=glossary.id,
                summary=plan.response.summary,
                error_code=plan.response.error_code,
                warnings=plan.response.warnings,
                errors=plan.response.errors,
            )
        expected_token = self._preview_token(plan, actor, content, options)
        if not preview_token or not hmac.compare_digest(preview_token, expected_token):
            db.rollback()
            return TaxonomyImportResult(
                success=False,
                glossary_id=glossary.id,
                summary="The resolved plan must be previewed again before importing.",
                error_code="preview_required",
                errors=[
                    TaxonomyImportIssue(
                        message="The preview is missing, changed, or stale.",
                        subject=filename,
                        predicate="preview",
                        object=filename,
                        resolution="Validate these exact options and file, then import with the returned preview token.",
                    )
                ],
            )

        relationship_type_ids: dict[str, int] = {}
        term_ids: dict[str, int] = {
            uri: term.id for uri, term in plan.term_matches.items()
        }
        types_created = 0
        terms_created = 0
        relationships_created = 0
        try:
            for relationship_type in plan.parsed.relationship_types:
                existing = plan.relationship_type_matches.get(relationship_type.key)
                if existing is not None:
                    relationship_type_ids[relationship_type.key] = existing.id
                    continue
                created = relationship_type_service.create_type(
                    db,
                    glossary.id,
                    RelationshipTypeCreate(
                        key=relationship_type.key,
                        label=relationship_type.label,
                        description=relationship_type.description,
                        inverse_label=relationship_type.inverse_label,
                        hierarchical=relationship_type.hierarchical,
                        acyclic=relationship_type.acyclic,
                        allow_self=relationship_type.allow_self,
                    ),
                    actor,
                    commit=False,
                )
                relationship_type_ids[relationship_type.key] = created.id
                types_created += 1

            for term in plan.parsed.terms:
                if term.source_uri in term_ids:
                    continue
                created = business_term_service.create_term(
                    db,
                    BusinessTermCreate(
                        glossary_id=glossary.id,
                        name=term.name,
                        definition=term.definition,
                        business_term_owner_id=plan.owner_id
                        if plan.owner_id is not None
                        else glossary.glossary_owner_id,
                        status="draft",
                        archived=False,
                    ),
                    actor,
                    commit=False,
                )
                term_ids[term.source_uri] = created.id
                terms_created += 1

            for edge in plan.relationships_to_create:
                subject_id = (
                    edge.subject
                    if isinstance(edge.subject, int)
                    else term_ids[edge.subject]
                )
                object_id = (
                    edge.object
                    if isinstance(edge.object, int)
                    else term_ids[edge.object]
                )
                relationship_service.create_relationship(
                    db,
                    subject_id,
                    RelationshipCreate(
                        relationship_type_id=relationship_type_ids[
                            edge.relationship_type_key
                        ],
                        object_term_id=object_id,
                    ),
                    actor,
                    commit=False,
                )
                relationships_created += 1

            mappings = dict(plan.source_mappings)

            def mapping_for(uri: str) -> TaxonomySourceMapping:
                mapping = mappings.get(uri)
                if mapping is None:
                    mapping = TaxonomySourceMapping(
                        glossary_id=glossary.id,
                        source_uri=uri,
                        source_hash=sha256(uri.encode()).hexdigest(),
                        domains=[],
                        ranges=[],
                    )
                    mappings[uri] = mapping
                    db.add(mapping)
                return mapping

            for uri, term_id in term_ids.items():
                mapping_for(uri).term_id = term_id
            for property_info in plan.parsed.properties:
                mapping = mapping_for(property_info.source_uri)
                mapping.property_key = property_info.key
                mapping.property_kind = property_info.kind
                mapping.relationship_type_id = relationship_type_ids.get(
                    property_info.key
                )
                mapping.domains = property_info.domains
                mapping.ranges = property_info.ranges
            for relation in plan.parsed.relationship_types:
                if relation.source_uri in plan.source_mappings or any(
                    item.source_uri == relation.source_uri
                    for item in plan.parsed.properties
                ):
                    continue
                mapping = mapping_for(relation.source_uri)
                mapping.relationship_type_id = relationship_type_ids[relation.key]
                mapping.property_key = relation.key
                mapping.property_kind = "object"

            db.commit()
        except IntegrityError:
            db.rollback()
            logger.warning(
                "taxonomy_import_conflict glossary_id=%s user_id=%s",
                glossary.id,
                actor.id,
            )
            return TaxonomyImportResult(
                success=False,
                glossary_id=glossary.id,
                summary=(
                    "Import failed because of a data conflict. "
                    "The transaction was rolled back."
                ),
                error_code="import_conflict",
                warnings=plan.response.warnings,
                errors=[
                    TaxonomyImportIssue(
                        message=(
                            "A record conflicted with existing glossary data. "
                            "No records were imported."
                        ),
                        subject=filename,
                        object=filename,
                        resolution="Validate the file against the latest glossary data and review its new plan before retrying.",
                    )
                ],
            )
        except Exception:
            db.rollback()
            raise

        filename = sanitize_filename(filename)
        logger.info(
            "taxonomy_import_completed glossary_id=%s user_id=%s filename=%s "
            "relationship_types_created=%s relationship_types_reused=%s "
            "terms_created=%s terms_reused=%s relationships_created=%s "
            "relationships_skipped=%s warning_count=%s",
            glossary.id,
            actor.id,
            filename,
            types_created,
            len(plan.relationship_type_matches),
            terms_created,
            len(plan.term_matches),
            relationships_created,
            plan.relationships_to_skip,
            len(plan.response.warnings),
        )
        return TaxonomyImportResult(
            success=True,
            glossary_id=glossary.id,
            summary="Taxonomy imported as draft content.",
            relationship_types_created=types_created,
            relationship_types_reused=len(plan.relationship_type_matches),
            terms_created=terms_created,
            terms_reused=len(plan.term_matches),
            relationships_created=relationships_created,
            relationships_skipped=plan.relationships_to_skip,
            warnings=plan.response.warnings,
        )
