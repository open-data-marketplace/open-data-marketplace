"""Request and response models for business term revisions."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from app.business_terms.models.term import BusinessTerm


def definition_fits_api_budget(value: str) -> str:
    # Preserve the definition API byte budget for existing editors; PostgreSQL TEXT is not size-limited to it.
    if len(value.encode("utf-8")) > 65_535:
        raise ValueError("Definition must fit within 65,535 UTF-8 bytes")
    return value


DefinitionText = Annotated[str, AfterValidator(definition_fits_api_budget)]


class DefinitionSuggestionRequest(BaseModel):
    """The term, its Data domain and any existing definition guide the suggestion."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    glossary_id: int = Field(gt=0)
    name: str = Field(min_length=1, max_length=255)
    domain_name: str = Field(min_length=1, max_length=255)
    domain_description: str = Field(max_length=65_535)
    existing_definition: DefinitionText = ""


class DefinitionSuggestionResponse(BaseModel):
    """A suggestion changes only the editor's definition until the author saves."""

    definition: str = Field(min_length=1, max_length=10_000)


BusinessTermKind = Literal["business_term", "business_object", "business_attribute"]


class BusinessConceptImport(BaseModel):
    """Import one readable concept, never a hierarchy or an independent definition."""

    model_config = ConfigDict(extra="forbid")

    referenced_business_concept_id: int = Field(gt=0)


class CollectionReferenceImport(BaseModel):
    """Import every eligible Object and Attribute from one readable Collection."""

    model_config = ConfigDict(extra="forbid")

    source_collection_id: int = Field(gt=0)


class CollectionReferenceImportResult(BaseModel):
    created_count: int
    skipped_count: int


class BusinessReferenceDefinitionUpdate(BaseModel):
    """Only the Collection-local explanation can be changed through reference editing."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    definition: DefinitionText = Field(min_length=1)


class SourceCollection(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str


class VirtualReferenceUsage(BaseModel):
    collection_count: int = 0
    collections: list[SourceCollection] = Field(default_factory=list)


class BusinessReferenceTarget(BaseModel):
    """A writable destination includes its display context without per-row lookups."""

    id: int
    name: str
    domain_id: int
    domain_name: str
    owner_id: int
    owner_name: str
    visibility: Literal["public", "private"]


class BusinessReferenceTargets(BaseModel):
    items: list[BusinessReferenceTarget]
    total: int


class BusinessReferenceAvailability(BaseModel):
    can_create_virtual_reference: bool


class ImportedConceptMetadata(BaseModel):
    """Both local and authoritative identities remain available without another query."""

    is_imported: bool = False
    referenced_business_concept_id: int | None = None
    source_collection: SourceCollection | None = None


class BusinessTermFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: BusinessTermKind = "business_term"
    glossary_id: int = Field(gt=0)
    parent_id: int | None = Field(default=None, gt=0)
    archived: bool = False
    name: str = Field(min_length=1, max_length=255)
    definition: DefinitionText
    status: Literal["draft", "published"] = "draft"
    business_term_owner_id: int = Field(gt=0)


class BusinessTermReference(BaseModel):
    """A non-recursive parent reference for hierarchy-aware term views."""

    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: int
    glossary_id: int
    name: str


class BusinessTermSearchResult(ImportedConceptMetadata):
    """A bounded catalogue result for searchable Business Term selectors."""

    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: int
    glossary_id: int
    name: str
    definition_preview: str


class BusinessTermResponse(BusinessTermFields, ImportedConceptMetadata):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: int
    parent_id: int | None = Field()
    parent: BusinessTermReference | None = Field()
    archived: bool = Field()
    status: Literal["draft", "published"] = Field()
    current: bool
    version: int
    published_revision_id: int | None
    working_revision_id: int | None
    row_version: int
    created_at: datetime
    updated_at: datetime
    local_published_revision_id: int | None = None
    origin: "BusinessConceptOrigin | None" = None
    virtual_reference_usage: VirtualReferenceUsage | None = None
    original_definition: str | None = None
    reference_definition: str | None = None
    authoritative_concept: "AuthoritativeConcept | None" = None
    local_context: "ReferenceCollectionContext | None" = None
    overview: "BusinessTermOverview | None" = None

    @model_validator(mode="before")
    @classmethod
    def resolve_published_identity(cls, value: object) -> object:
        # Semantic publication belongs to the source; local packages review only Collection relationships.
        if isinstance(value, BusinessTerm) and value.is_imported:
            fields = {
                name: getattr(value, name)
                for name in cls.model_fields
                if hasattr(value, name)
            }
            fields["published_revision_id"] = value.effective_published_revision_id
            fields["local_published_revision_id"] = value.published_revision_id
            # Compare a saved local explanation with the original's currently served meaning.
            fields["original_definition"] = value.effective_concept.definition
            return fields
        return value


class BusinessOriginOwner(BaseModel):
    id: int
    display_name: str


class BusinessTermUsage(BaseModel):
    business_object_count: int
    business_attribute_count: int
    data_product_count: int
    use_case_count: int


class BusinessTermOverview(BaseModel):
    """A bounded native Term overview uses explicit published links, not inferred meaning."""

    collection: SourceCollection
    data_domain: SourceCollection
    owner: BusinessOriginOwner
    related_terms: list[BusinessTermReference]
    related_term_count: int
    usage: BusinessTermUsage


class ReferenceCollectionContext(BaseModel):
    """Local stewardship is Collection ownership, not independent concept ownership."""

    collection: SourceCollection
    data_domain: SourceCollection
    collection_owner: BusinessOriginOwner


class AuthoritativeConcept(BaseModel):
    """The readable original's served meaning and governance, never its pending draft."""

    id: int
    name: str
    definition: str
    collection: SourceCollection
    data_domain: SourceCollection
    owner: BusinessOriginOwner
    status: Literal["draft", "published"]
    published_version: int | None


class BusinessConceptOrigin(BaseModel):
    collection: SourceCollection
    data_domain: SourceCollection
    owner: BusinessOriginOwner
    archived: bool


class BusinessTermPage(BaseModel):
    items: list[BusinessTermResponse]
    total: int
    origin_counts: dict[str, int]
    used_in_counts: dict[str, int]
    kind_counts: dict[str, int]
    status_counts: dict[str, int]
    owners: list[BusinessOriginOwner]
    letters: list[str]


MAX_PROPERTIES = 100
MAX_PROPERTY_VALUE_LENGTH = 10_000


class TermProperty(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True)

    name: str = Field(min_length=1, max_length=255)
    value: str = Field(max_length=MAX_PROPERTY_VALUE_LENGTH)

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Property name must not be blank")
        return value


class BusinessTermCreate(BusinessTermFields):
    archived: Literal[False] = False
    # Authors may retain a draft; authorized publishers may publish on creation.
    status: Literal["draft", "published"] = "draft"
    properties: list[TermProperty] = Field(
        default_factory=list, max_length=MAX_PROPERTIES
    )


class WorkingRevisionWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Older editors preserve the current draft kind when this field is omitted.
    kind: BusinessTermKind | None = None

    name: str = Field(min_length=1, max_length=255)
    definition: DefinitionText
    properties: list[TermProperty] = Field(
        default_factory=list, max_length=MAX_PROPERTIES
    )
    change_reason: str | None = Field(default=None, max_length=500)
    business_term_owner_id: int | None = Field(default=None, gt=0)
    parent_id: int | None = Field(default=None, gt=0)


class PublishRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    revision_id: int = Field(gt=0)


class RevisionSummaryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    kind: BusinessTermKind = "business_term"
    is_context_only: bool = False

    id: int
    business_term_id: int
    revision_number: int
    parent_revision_id: int | None
    name: str
    state: Literal["draft", "published", "superseded", "discarded"]
    change_reason: str | None
    created_by_id: int | None
    creator_application_id: int | None = None
    creator_agent_id: int | None = None
    publisher_application_id: int | None = None
    publisher_agent_id: int | None = None
    created_at: datetime
    published_by_id: int | None
    published_at: datetime | None


class RevisionDetailResponse(RevisionSummaryResponse):
    definition: str
    properties: list[TermProperty]


class RevisionEditor(BaseModel):
    """The person who authored a revision snapshot, as shown in revision history."""

    id: int
    display_name: str


class ComparedRevision(BaseModel):
    """Identity and authorship of one side of a revision comparison."""

    id: int
    is_context_only: bool = False
    revision_number: int
    state: Literal["draft", "published", "superseded", "discarded"]
    name: str
    change_reason: str | None
    created_at: datetime
    created_by: RevisionEditor | None
    creator_application_id: int | None = None
    creator_agent_id: int | None = None
    published_at: datetime | None


class TextFieldChange(BaseModel):
    """A changed text field, kept as whole before/after snapshots for client diffing."""

    before: str
    after: str


class PropertyChange(BaseModel):
    """Values of one named property before and after; empty lists mean absent."""

    name: str
    before: list[str]
    after: list[str]


class DataProductReference(BaseModel):
    """A linked Data Product resolved by its stable id."""

    id: int
    name: str


class DataProductRelationshipChanges(BaseModel):
    """Data Product links added or removed between two revisions.

    ``available`` is false when link history was not captured for one of the
    revisions; then ``added``/``removed`` are empty and ``unavailable_reason``
    explains the limitation instead of guessing.
    """

    available: bool
    unavailable_reason: str | None = None
    added: list[DataProductReference] = Field(default_factory=list)
    removed: list[DataProductReference] = Field(default_factory=list)


class TermRelationshipReference(BaseModel):
    """A directed assertion identified by its stable row and labelled for review."""

    id: int
    relationship_type_id: int
    type_label: str
    object_term_id: int
    object_name: str
    is_critical: bool


class TermRelationshipChanges(BaseModel):
    """Outgoing Term relationships added or removed between review revisions."""

    available: bool
    unavailable_reason: str | None = None
    added: list[TermRelationshipReference] = Field(default_factory=list)
    removed: list[TermRelationshipReference] = Field(default_factory=list)


class RevisionComparisonResponse(BaseModel):
    """Changes from one revision to the next revision the caller may read."""

    business_term_id: int
    older: ComparedRevision
    newer: ComparedRevision | None
    name: TextFieldChange | None
    definition: TextFieldChange | None
    kind: TextFieldChange | None = None
    properties: list[PropertyChange]
    data_product_relationships: DataProductRelationshipChanges | None
    term_relationships: TermRelationshipChanges | None = None
    changed_field_count: int
