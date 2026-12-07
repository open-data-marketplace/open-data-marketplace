from collections import defaultdict, deque
from dataclasses import dataclass, replace

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.business_terms.models.term import BusinessTerm
from app.business_terms.service import can_manage
from app.glossaries.model import Glossary
from app.glossaries.service import can_read
from app.relationships.models.relationship import BusinessTermRelationship
from app.relationships.models.relationship_type import RelationshipType
from app.taxonomy.model import TaxonomySourceMapping
from app.taxonomy.rdf_parser import (
    BUILTIN_TYPE_SETTINGS,
    ParsedRelationshipType,
    ParsedTaxonomy,
    ParsedTerm,
    RdfLimitError,
    RdfSyntaxError,
    RdfTaxonomyParser,
    local_name,
    unique_property_key,
)
from app.taxonomy.schemas import (
    TaxonomyExternalReference,
    TaxonomyImportIssue,
    TaxonomyImportOptions,
    TaxonomyImportPreview,
    TaxonomyImportValidationResponse,
    TaxonomyPropertyPreview,
    TaxonomyRelationshipPreview,
    TaxonomyRelationshipTypePreview,
    TaxonomyTermPreview,
)
from app.users.model import User

MAX_TAXONOMY_FILE_SIZE = 10 * 1024 * 1024
MAX_DEFINITION_BYTES = 65_535
TermReference = int | str


@dataclass(frozen=True)
class ResolvedRelationship:
    subject: TermReference
    relationship_type_key: str
    object: TermReference
    symmetric: bool
    source_subject_uri: str
    predicate_uri: str
    source_object_uri: str
    subject_source_uri: str
    object_source_uri: str


@dataclass
class TaxonomyImportPlan:
    parsed: ParsedTaxonomy
    term_matches: dict[str, BusinessTerm]
    relationship_type_matches: dict[str, RelationshipType]
    relationships_to_create: list[ResolvedRelationship]
    relationships_to_skip: int
    response: TaxonomyImportValidationResponse
    owner_id: int | None
    source_mappings: dict[str, TaxonomySourceMapping]


def _cycle_path(
    adjacency: dict[TermReference, list[TermReference]],
    start: TermReference,
    goal: TermReference,
) -> list[TermReference] | None:
    queue: deque[TermReference] = deque([start])
    parent: dict[TermReference, TermReference | None] = {start: None}
    while queue:
        node = queue.popleft()
        if node == goal:
            path: list[TermReference] = []
            current: TermReference | None = node
            while current is not None:
                path.append(current)
                current = parent[current]
            return list(reversed(path))
        for neighbour in adjacency[node]:
            if neighbour not in parent:
                parent[neighbour] = node
                queue.append(neighbour)
    return None


def _label_for_reference(
    reference: TermReference,
    source_terms: dict[str, ParsedTerm],
    existing_by_id: dict[int, BusinessTerm],
) -> str:
    if isinstance(reference, int):
        return existing_by_id[reference].name
    term = source_terms.get(reference)
    return term.name if term else local_name(reference) or reference


class TaxonomyImportValidator:
    def __init__(self, parser: RdfTaxonomyParser | None = None) -> None:
        self.parser = parser or RdfTaxonomyParser()

    def validate(
        self,
        db: Session,
        glossary: Glossary,
        actor: User,
        filename: str,
        content: bytes,
        options: TaxonomyImportOptions | None = None,
        *,
        lock: bool = False,
    ) -> TaxonomyImportPlan:
        options = options or TaxonomyImportOptions()
        errors: list[TaxonomyImportIssue] = []
        warnings: list[TaxonomyImportIssue] = []
        if not filename.lower().endswith(".ttl"):
            errors.append(
                TaxonomyImportIssue(
                    message="Choose a Turtle file with the .ttl extension.",
                    subject=filename,
                    object=filename,
                    resolution="Upload Turtle content in a file whose name ends in .ttl.",
                )
            )
            return self._empty_plan(glossary.id, filename, errors, warnings)
        if len(content) > MAX_TAXONOMY_FILE_SIZE:
            errors.append(
                TaxonomyImportIssue(
                    message="The taxonomy file exceeds the 10 MB upload limit.",
                    subject=filename,
                    object=filename,
                    resolution="Split the vocabulary into files no larger than 10 MiB.",
                )
            )
            return self._empty_plan(glossary.id, filename, errors, warnings)

        try:
            parsed = self.parser.parse_turtle(
                content, skip_archaic_terms=options.skip_archaic_terms
            )
        except ModuleNotFoundError as error:
            if error.name != "rdflib":
                raise
            errors.append(
                TaxonomyImportIssue(
                    message=(
                        "Turtle parsing is unavailable on this server. "
                        "Contact an administrator."
                    ),
                    subject=filename,
                    object=filename,
                    resolution="Have an administrator restore the configured rdflib dependency.",
                )
            )
            return self._empty_plan(glossary.id, filename, errors, warnings)
        except RdfLimitError as error:
            errors.append(
                TaxonomyImportIssue(
                    message=str(error),
                    category="unsupported",
                    subject=filename,
                    resolution="Split the vocabulary into smaller Turtle files.",
                )
            )
            return self._empty_plan(glossary.id, filename, errors, warnings)
        except RdfSyntaxError:
            errors.append(
                TaxonomyImportIssue(
                    message="The uploaded file is not valid Turtle.",
                    category="syntax",
                    subject=filename,
                    predicate="Turtle syntax",
                    object=filename,
                    resolution="Correct the Turtle syntax and upload the file again.",
                )
            )
            return self._empty_plan(glossary.id, filename, errors, warnings)

        warnings.extend(parsed.warnings)
        errors.extend(parsed.errors)
        if not parsed.terms and not parsed.properties:
            errors.append(
                TaxonomyImportIssue(
                    message="The file does not contain any supported classes or properties.",
                    category="unsupported",
                    subject=filename,
                    object=filename,
                    resolution="Upload a vocabulary with named classes or RDF/OWL properties.",
                )
            )

        owner_id = glossary.glossary_owner_id
        if db.get(User, owner_id) is None:
            errors.append(
                TaxonomyImportIssue(
                    message="This glossary has no valid owner to assign to imported terms.",
                    subject=f"glossary:{glossary.id}",
                    predicate="glossary_owner_id",
                    object=str(owner_id),
                    resolution="Assign an existing glossary owner before importing.",
                )
            )

        term_query = select(BusinessTerm).where(BusinessTerm.glossary_id == glossary.id)
        if lock:
            term_query = term_query.with_for_update(of=BusinessTerm).execution_options(
                populate_existing=True
            )
        terms = list(db.scalars(term_query))
        terms_by_id = {term.id: term for term in terms}
        mapping_query = select(TaxonomySourceMapping).where(
            TaxonomySourceMapping.glossary_id == glossary.id
        )
        if lock:
            mapping_query = mapping_query.with_for_update().execution_options(
                populate_existing=True
            )
        source_mappings = {item.source_uri: item for item in db.scalars(mapping_query)}
        choices = {item.source_uri: item for item in options.references}
        classes_discovered = len(parsed.terms)

        def mapped_term(term_id: int) -> BusinessTerm | None:
            query = select(BusinessTerm).where(BusinessTerm.id == term_id)
            if lock:
                query = query.with_for_update(of=BusinessTerm).execution_options(
                    populate_existing=True
                )
            term = db.scalar(query)
            owning_glossary = db.get(Glossary, term.glossary_id) if term else None
            if (
                term is None
                or term.archived
                or owning_glossary is None
                or not can_read(db, owning_glossary, actor)
            ):
                return None
            return term

        term_matches: dict[str, BusinessTerm] = {}
        for term in parsed.terms:
            mapping = source_mappings.get(term.source_uri)
            existing = (
                mapped_term(mapping.term_id) if mapping and mapping.term_id else None
            )
            if existing:
                term_matches[term.source_uri] = existing
                terms_by_id[existing.id] = existing
            elif mapping and mapping.term_id:
                errors.append(
                    TaxonomyImportIssue(
                        message="The saved source term is missing, archived, or unreadable.",
                        resource=term.source_uri,
                        resolution="Restore access to the saved term; the importer does not replace source mappings.",
                    )
                )

        type_query = select(RelationshipType).where(
            RelationshipType.glossary_id == glossary.id
        )
        if lock:
            type_query = type_query.with_for_update().execution_options(
                populate_existing=True
            )
        relationship_types = list(db.scalars(type_query))
        types_by_key = {item.key: item for item in relationship_types}
        occupied = (
            set(types_by_key)
            | {
                item.property_key
                for item in source_mappings.values()
                if item.property_key
            }
            | {str(settings["key"]) for settings in BUILTIN_TYPE_SETTINGS.values()}
        )
        key_changes: dict[str, str] = {}
        for item in sorted(parsed.properties, key=lambda item: item.source_uri):
            mapping = source_mappings.get(item.source_uri)
            key = (
                mapping.property_key
                if mapping and mapping.property_key
                else unique_property_key(item.source_uri, item.key, occupied)
            )
            occupied.add(key)
            key_changes[item.source_uri] = key
            if mapping and mapping.property_kind and mapping.property_kind != item.kind:
                errors.append(
                    TaxonomyImportIssue(
                        message="The property classification conflicts with its saved source mapping.",
                        resource=item.source_uri,
                        predicate="http://www.w3.org/1999/02/22-rdf-syntax-ns#type",
                        object=item.kind,
                        resolution="Restore the original property classification; saved mappings are not overwritten.",
                    )
                )
        for item in parsed.relationship_types:
            if item.source_uri in key_changes:
                continue
            mapping = source_mappings.get(item.source_uri)
            if mapping and mapping.property_key:
                key_changes[item.source_uri] = mapping.property_key
            elif any(
                saved.property_key == item.key and saved.source_uri != item.source_uri
                for saved in source_mappings.values()
            ):
                key_changes[item.source_uri] = unique_property_key(
                    item.source_uri, item.key, occupied
                )
                occupied.add(key_changes[item.source_uri])
        parsed.properties = [
            replace(item, key=key_changes[item.source_uri])
            for item in parsed.properties
        ]
        type_source_by_key = {
            item.key: item.source_uri for item in parsed.relationship_types
        }
        parsed.relationship_types = [
            replace(item, key=key_changes.get(item.source_uri, item.key))
            for item in parsed.relationship_types
        ]
        parsed.relationships = [
            replace(
                item,
                relationship_type_key=key_changes.get(
                    type_source_by_key.get(
                        item.relationship_type_key, item.predicate_uri
                    ),
                    item.relationship_type_key,
                ),
            )
            for item in parsed.relationships
        ]
        type_matches: dict[str, RelationshipType] = {}
        keys_seen: dict[str, ParsedRelationshipType] = {}
        for relationship_type in parsed.relationship_types:
            if not relationship_type.key or len(relationship_type.key) > 64:
                errors.append(
                    TaxonomyImportIssue(
                        message="Relationship type key must contain 1 to 64 characters.",
                        resource=relationship_type.source_uri,
                        resolution="Provide an IRI with a usable local name and validate again.",
                    )
                )
                continue
            if len(relationship_type.label) > 255:
                errors.append(
                    TaxonomyImportIssue(
                        message="Relationship type label exceeds 255 characters.",
                        resource=relationship_type.source_uri,
                        resolution="Shorten the property label to at most 255 characters.",
                    )
                )
            if len(relationship_type.description) > 10_000:
                errors.append(
                    TaxonomyImportIssue(
                        message="Relationship type description exceeds 10,000 characters.",
                        resource=relationship_type.source_uri,
                        resolution="Shorten the property comment to at most 10,000 characters.",
                    )
                )
            other = keys_seen.get(relationship_type.key)
            if other is not None and other.source_uri != relationship_type.source_uri:
                errors.append(
                    TaxonomyImportIssue(
                        message=(
                            f"Multiple RDF properties normalize to relationship type "
                            f"key “{relationship_type.key}”."
                        ),
                        resource=relationship_type.source_uri,
                        resolution="Import into a glossary without conflicting saved property keys.",
                    )
                )
                continue
            keys_seen[relationship_type.key] = relationship_type
            mapping = source_mappings.get(relationship_type.source_uri)
            existing = (
                db.get(RelationshipType, mapping.relationship_type_id)
                if mapping and mapping.relationship_type_id
                else types_by_key.get(relationship_type.key)
                if relationship_type.source_uri in BUILTIN_TYPE_SETTINGS
                else None
            )
            if existing is None:
                continue
            structural = (
                existing.hierarchical,
                existing.acyclic,
                existing.allow_self,
            )
            imported = (
                relationship_type.hierarchical,
                relationship_type.acyclic,
                relationship_type.allow_self,
            )
            if structural != imported:
                errors.append(
                    TaxonomyImportIssue(
                        message=(
                            f"Relationship type key “{existing.key}” already exists "
                            "with conflicting structural settings."
                        ),
                        resource=relationship_type.source_uri,
                        resolution="Use a glossary whose built-in relationship settings match the source; existing reviewed settings will not be changed.",
                    )
                )
            else:
                type_matches[relationship_type.key] = existing
            if existing.state != "active":
                warnings.append(
                    TaxonomyImportIssue(
                        message=f"Saved relationship type “{existing.key}” is retired; its mapping is preserved.",
                        resource=relationship_type.source_uri,
                        category="information",
                        predicate="relationship-type-state",
                        object="retired",
                        resolution="Existing assertions will be retained; new assertions using this type must be omitted or imported into another glossary.",
                    )
                )

        source_terms = {item.source_uri: item for item in parsed.terms}
        external_uris = sorted(
            {
                uri
                for edge in parsed.relationships
                for uri in (edge.subject_source_uri, edge.object_source_uri)
                if uri not in source_terms
            }
        )
        for uri in external_uris:
            mapping = source_mappings.get(uri)
            choice = choices.get(uri)
            if mapping and mapping.term_id:
                existing = mapped_term(mapping.term_id)
                if existing:
                    term_matches[uri] = existing
                    terms_by_id[existing.id] = existing
                else:
                    errors.append(
                        TaxonomyImportIssue(
                            message="Saved external reference is missing or archived.",
                            resource=uri,
                            resolution="Restore the saved term or access to it; do not replace its source mapping.",
                        )
                    )
                if choice and (
                    choice.action == "skip"
                    or (choice.action == "map" and choice.term_id != mapping.term_id)
                ):
                    errors.append(
                        TaxonomyImportIssue(
                            message="A saved source mapping cannot be replaced.",
                            resource=uri,
                            resolution="Keep the saved mapping, or import into a different glossary.",
                        )
                    )
            elif choice and choice.action == "map":
                existing = (
                    mapped_term(choice.term_id) if choice.term_id is not None else None
                )
                if existing is None:
                    errors.append(
                        TaxonomyImportIssue(
                            message="Map to a readable, non-archived term.",
                            resource=uri,
                            resolution="Choose an existing readable term ID; cross-glossary targets are allowed.",
                        )
                    )
                else:
                    term_matches[uri] = existing
                    terms_by_id[existing.id] = existing
            elif choice and choice.action == "create-reference":
                label = local_name(uri) or uri
                reference = ParsedTerm(uri, label, f"External class reference: {uri}.")
                parsed.terms.append(reference)
                source_terms[uri] = reference
                if (
                    len(label) > 255
                    or len(reference.definition.encode("utf-8")) > MAX_DEFINITION_BYTES
                ):
                    errors.append(
                        TaxonomyImportIssue(
                            message="The external reference exceeds business term storage limits.",
                            resource=uri,
                            resolution="Map to an existing term or skip this edge instead.",
                        )
                    )
            if uri in term_matches:
                existing = term_matches[uri]
                reference = ParsedTerm(uri, existing.name, existing.definition)
                parsed.terms.append(reference)
                source_terms[uri] = reference
        for uri in choices.keys() - set(external_uris):
            errors.append(
                TaxonomyImportIssue(
                    message="The resolution does not refer to an external class in this plan.",
                    resource=uri,
                    resolution="Remove the obsolete reference choice and validate again.",
                )
            )

        def resolve_reference(uri: str) -> TermReference | None:
            matched = term_matches.get(uri)
            if matched is not None:
                return matched.id
            return uri if uri in source_terms else None

        resolved: list[ResolvedRelationship] = []
        relationships_to_skip = 0
        seen_relationships: set[tuple[TermReference, str, TermReference]] = set()
        imported_edges: dict[str, list[ResolvedRelationship]] = defaultdict(list)
        type_definitions = {item.key: item for item in parsed.relationship_types}
        imported_type_ids = {item.id for item in type_matches.values()}
        edge_query = select(BusinessTermRelationship).where(
            BusinessTermRelationship.owning_glossary_id == glossary.id,
            BusinessTermRelationship.relationship_type_id.in_(
                imported_type_ids or {-1}
            ),
        )
        if lock:
            edge_query = edge_query.with_for_update().execution_options(
                populate_existing=True
            )
        existing_edges = list(db.scalars(edge_query))
        active_relationships = {
            (item.subject_term_id, item.relationship_type_id, item.object_term_id)
            for item in existing_edges
            if item.state != "retired"
        }
        retired_relationships = {
            (item.subject_term_id, item.relationship_type_id, item.object_term_id)
            for item in existing_edges
            if item.state == "retired"
        }
        for relationship in parsed.relationships:
            definition = type_definitions.get(relationship.relationship_type_key)
            if definition is None:
                errors.append(
                    TaxonomyImportIssue(
                        message="A relationship refers to an unknown relationship type.",
                        subject=relationship.statement_subject,
                        predicate=relationship.predicate_uri,
                        object=relationship.statement_object,
                        resolution="Declare a supported RDF or OWL property in the file.",
                    )
                )
                continue
            subject = resolve_reference(relationship.subject_source_uri)
            target = resolve_reference(relationship.object_source_uri)
            skipped = any(
                choices[uri].action == "skip"
                and (uri not in source_mappings or source_mappings[uri].term_id is None)
                for uri in (
                    relationship.subject_source_uri,
                    relationship.object_source_uri,
                )
                if uri in choices
            )
            if skipped:
                warnings.append(
                    TaxonomyImportIssue(
                        message="External class edge skipped by explicit choice.",
                        category="information",
                        subject=relationship.statement_subject,
                        predicate=relationship.predicate_uri,
                        object=relationship.statement_object,
                        resolution="Select map or create-reference to include this edge.",
                    )
                )
                relationships_to_skip += 1
                continue
            if subject is None or target is None:
                issue = TaxonomyImportIssue(
                    message=("A relationship references an unresolved external class."),
                    resource=(
                        relationship.subject_source_uri
                        if subject is None
                        else relationship.object_source_uri
                    ),
                    subject=relationship.statement_subject,
                    predicate=relationship.predicate_uri,
                    object=relationship.statement_object,
                    resolution="Explicitly map to a glossary term, create an external class reference, or skip this edge.",
                )
                errors.append(issue)
                continue
            if subject == target and not definition.allow_self:
                errors.append(
                    TaxonomyImportIssue(
                        message="Self-relationships are not allowed.",
                        resource=relationship.subject_source_uri,
                        subject=relationship.statement_subject,
                        predicate=relationship.predicate_uri,
                        object=relationship.statement_object,
                        resolution="Remove the self assertion; this relationship type disallows it.",
                    )
                )
                continue

            pair = (subject, definition.key, target)
            if relationship.symmetric and str(target) < str(subject):
                pair = (target, definition.key, subject)
            if pair in seen_relationships:
                relationships_to_skip += 1
                continue
            seen_relationships.add(pair)

            existing_type = type_matches.get(definition.key)
            if isinstance(subject, int) and isinstance(target, int) and existing_type:
                direct = (
                    subject,
                    existing_type.id,
                    target,
                )
                reverse = (target, existing_type.id, subject)
                already_active = direct in active_relationships or (
                    relationship.symmetric and reverse in active_relationships
                )
                already_retired = direct in retired_relationships or (
                    relationship.symmetric and reverse in retired_relationships
                )
                is_existing = already_active or already_retired
                if is_existing:
                    relationships_to_skip += 1
                    if already_retired and not already_active:
                        warnings.append(
                            TaxonomyImportIssue(
                                message="Previously retired assertion skipped; reimport does not reopen reviewed retirements.",
                                category="information",
                                subject=relationship.statement_subject,
                                predicate=relationship.predicate_uri,
                                object=relationship.statement_object,
                                resolution="Use the reviewed term relationship workflow to deliberately propose a new assertion.",
                            )
                        )
                    continue
            if existing_type and existing_type.state != "active":
                errors.append(
                    TaxonomyImportIssue(
                        message="A new assertion cannot use a retired relationship type.",
                        subject=relationship.statement_subject,
                        predicate=relationship.predicate_uri,
                        object=relationship.statement_object,
                        resolution="Omit the new assertion or import into a glossary with an active predicate mapping.",
                    )
                )
                continue
            if isinstance(subject, int) and not can_manage(
                db, terms_by_id[subject], actor
            ):
                errors.append(
                    TaxonomyImportIssue(
                        message="You cannot add draft relationships to this mapped subject term.",
                        subject=relationship.statement_subject,
                        predicate=relationship.predicate_uri,
                        object=relationship.statement_object,
                        resolution="Have the subject term owner or an administrator import the assertion.",
                    )
                )
                continue
            if (
                isinstance(subject, int)
                and terms_by_id[subject].glossary_id != glossary.id
            ):
                errors.append(
                    TaxonomyImportIssue(
                        message="The assertion subject must belong to the selected glossary.",
                        subject=relationship.statement_subject,
                        predicate=relationship.predicate_uri,
                        object=relationship.statement_object,
                        resolution="Create a reference in this glossary, or skip the edge; only targets may cross glossaries.",
                    )
                )
                continue
            planned = ResolvedRelationship(
                subject,
                definition.key,
                target,
                relationship.symmetric,
                relationship.statement_subject,
                relationship.predicate_uri,
                relationship.statement_object,
                relationship.subject_source_uri,
                relationship.object_source_uri,
            )
            resolved.append(planned)
            if definition.hierarchical:
                imported_edges[definition.key].append(planned)

        for key, edges in imported_edges.items():
            adjacency: dict[TermReference, list[TermReference]] = defaultdict(list)
            type_row = type_matches.get(key)
            if type_row is not None:
                for existing in existing_edges:
                    if (
                        existing.relationship_type_id == type_row.id
                        and existing.state != "retired"
                    ):
                        adjacency[existing.subject_term_id].append(
                            existing.object_term_id
                        )
            for edge in edges:
                cycle = _cycle_path(adjacency, edge.object, edge.subject)
                if cycle is not None:
                    labels = [
                        _label_for_reference(item, source_terms, terms_by_id)
                        for item in [edge.subject, *cycle]
                    ]
                    errors.append(
                        TaxonomyImportIssue(
                            message="Hierarchical relationships would create a cycle: "
                            + " → ".join(labels),
                            resource=edge.source_subject_uri,
                            subject=edge.source_subject_uri,
                            predicate=edge.predicate_uri,
                            object=edge.source_object_uri,
                            resolution="Remove or redirect the cyclic subclass assertion and validate again.",
                        )
                    )
                    continue
                adjacency[edge.subject].append(edge.object)

        preview = TaxonomyImportPreview(
            terms=[
                TaxonomyTermPreview(
                    source_uri=item.source_uri,
                    name=term_matches[item.source_uri].name
                    if item.source_uri in term_matches
                    else item.name,
                    definition=term_matches[item.source_uri].definition
                    if item.source_uri in term_matches
                    else item.definition,
                    existing=item.source_uri in term_matches,
                )
                for item in parsed.terms
            ],
            relationship_types=[
                TaxonomyRelationshipTypePreview(
                    source_uri=item.source_uri,
                    key=item.key,
                    label=type_matches[item.key].label
                    if item.key in type_matches
                    else item.label,
                    existing=item.key in type_matches,
                )
                for item in parsed.relationship_types
            ],
            relationships=[
                TaxonomyRelationshipPreview(
                    subject=_label_for_reference(
                        item.subject, source_terms, terms_by_id
                    ),
                    relationship_type=item.relationship_type_key,
                    object=_label_for_reference(item.object, source_terms, terms_by_id),
                    subject_source_uri=item.subject_source_uri,
                    predicate_uri=item.predicate_uri,
                    object_source_uri=item.object_source_uri,
                    subject_term_id=item.subject
                    if isinstance(item.subject, int)
                    else None,
                    object_term_id=item.object
                    if isinstance(item.object, int)
                    else None,
                )
                for item in resolved
            ],
            properties=[
                TaxonomyPropertyPreview(**item.__dict__) for item in parsed.properties
            ],
            external_references=[
                TaxonomyExternalReference(
                    source_uri=uri,
                    saved=bool(
                        source_mappings.get(uri) and source_mappings[uri].term_id
                    ),
                    term_id=term_matches[uri].id if uri in term_matches else None,
                    action=choices[uri].action
                    if uri in choices
                    else "map"
                    if uri in term_matches
                    else None,
                )
                for uri in external_uris
            ],
        )
        errors = self._unique_issues(errors)
        warnings = self._unique_issues(warnings)
        for issue in [*errors, *warnings]:
            if issue.predicate == "import" and issue.resource:
                source_edge = next(
                    (
                        edge
                        for edge in parsed.relationships
                        if issue.resource
                        in (edge.subject_source_uri, edge.object_source_uri)
                    ),
                    None,
                )
                if source_edge:
                    issue.subject = source_edge.statement_subject
                    issue.predicate = source_edge.predicate_uri
                    issue.object = source_edge.statement_object
                else:
                    issue.predicate = "http://www.w3.org/1999/02/22-rdf-syntax-ns#type"
                    issue.object = issue.resource
        response = TaxonomyImportValidationResponse(
            success=not errors,
            glossary_id=glossary.id,
            filename=filename,
            summary=(
                "Taxonomy is valid and ready to import."
                if not errors
                else "Taxonomy validation failed. No records were imported."
            ),
            error_code="mapping_conflict" if errors else None,
            classes_discovered=classes_discovered,
            new_terms=len(parsed.terms) - len(term_matches),
            existing_terms=len(term_matches),
            relationship_types_discovered=len(parsed.relationship_types),
            new_relationship_types=(len(parsed.relationship_types) - len(type_matches)),
            existing_relationship_types=len(type_matches),
            relationships_to_create=len(resolved),
            existing_relationships_to_skip=relationships_to_skip,
            warnings=warnings,
            errors=errors,
            preview=preview,
        )
        return TaxonomyImportPlan(
            parsed=parsed,
            term_matches=term_matches,
            relationship_type_matches=type_matches,
            relationships_to_create=resolved,
            relationships_to_skip=relationships_to_skip,
            response=response,
            owner_id=owner_id,
            source_mappings=source_mappings,
        )

    @staticmethod
    def _unique_issues(
        issues: list[TaxonomyImportIssue],
    ) -> list[TaxonomyImportIssue]:
        unique: dict[tuple[str, str, str, str], TaxonomyImportIssue] = {}
        for issue in issues:
            unique[(issue.message, issue.subject, issue.predicate, issue.object)] = (
                issue
            )
        return list(unique.values())

    @staticmethod
    def _empty_plan(
        glossary_id: int,
        filename: str,
        errors: list[TaxonomyImportIssue],
        warnings: list[TaxonomyImportIssue],
    ) -> TaxonomyImportPlan:
        response = TaxonomyImportValidationResponse(
            success=False,
            glossary_id=glossary_id,
            filename=filename,
            summary="Taxonomy validation failed. No records were imported.",
            error_code="invalid_rdf"
            if any(issue.category == "syntax" for issue in errors)
            else "validation_failed",
            errors=errors,
            warnings=warnings,
        )
        return TaxonomyImportPlan(
            parsed=ParsedTaxonomy(),
            term_matches={},
            relationship_type_matches={},
            relationships_to_create=[],
            relationships_to_skip=0,
            response=response,
            owner_id=None,
            source_mappings={},
        )
