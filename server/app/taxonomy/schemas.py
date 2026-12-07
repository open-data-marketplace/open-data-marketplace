from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class TaxonomyImportIssue(BaseModel):
    message: str
    resource: str | None = None
    category: Literal["syntax", "mapping", "unsupported", "information"] = "mapping"
    subject: str = "uploaded-file"
    predicate: str = "import"
    object: str = "uploaded-file"
    source_uri: str = "uploaded-file"
    resolution: str = "Resolve the conflict and validate the file again."

    @model_validator(mode="after")
    def include_resource(self) -> "TaxonomyImportIssue":
        if self.resource and self.subject == "uploaded-file":
            self.subject = self.resource
        if self.source_uri == "uploaded-file":
            self.source_uri = self.resource or self.subject
        return self


class TaxonomyReferenceChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_uri: str = Field(min_length=1)
    action: Literal["map", "create-reference", "skip"]
    term_id: int | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def require_mapping_target(self) -> "TaxonomyReferenceChoice":
        if (self.action == "map") != (self.term_id is not None):
            raise ValueError("Only map choices require a term_id.")
        return self


class TaxonomyImportOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")
    skip_archaic_terms: bool = False
    references: list[TaxonomyReferenceChoice] = Field(default_factory=list)

    @model_validator(mode="after")
    def unique_references(self) -> "TaxonomyImportOptions":
        if len({item.source_uri for item in self.references}) != len(self.references):
            raise ValueError("Each source IRI must have exactly one resolution.")
        return self


class TaxonomyPropertyPreview(BaseModel):
    source_uri: str
    key: str
    label: str
    kind: Literal["object", "datatype", "rdf"]
    domains: list[str]
    ranges: list[str]
    archaic: bool


class TaxonomyExternalReference(BaseModel):
    source_uri: str
    action: Literal["map", "create-reference", "skip"] | None = None
    saved: bool = False
    term_id: int | None = None


class TaxonomyTermPreview(BaseModel):
    source_uri: str
    name: str
    definition: str
    existing: bool


class TaxonomyRelationshipTypePreview(BaseModel):
    source_uri: str
    key: str
    label: str
    existing: bool


class TaxonomyRelationshipPreview(BaseModel):
    subject: str
    relationship_type: str
    object: str
    subject_source_uri: str
    predicate_uri: str
    object_source_uri: str
    subject_term_id: int | None = None
    object_term_id: int | None = None


class TaxonomyImportPreview(BaseModel):
    terms: list[TaxonomyTermPreview]
    relationship_types: list[TaxonomyRelationshipTypePreview]
    relationships: list[TaxonomyRelationshipPreview]
    properties: list[TaxonomyPropertyPreview] = Field(default_factory=list)
    external_references: list[TaxonomyExternalReference] = Field(default_factory=list)


class TaxonomyImportValidationResponse(BaseModel):
    success: bool
    glossary_id: int
    filename: str
    summary: str
    error_code: str | None = None
    preview_token: str | None = None
    options: TaxonomyImportOptions = Field(default_factory=TaxonomyImportOptions)
    classes_discovered: int = 0
    new_terms: int = 0
    existing_terms: int = 0
    relationship_types_discovered: int = 0
    new_relationship_types: int = 0
    existing_relationship_types: int = 0
    relationships_to_create: int = 0
    existing_relationships_to_skip: int = 0
    warnings: list[TaxonomyImportIssue] = Field(default_factory=list)
    errors: list[TaxonomyImportIssue] = Field(default_factory=list)
    preview: TaxonomyImportPreview = Field(
        default_factory=lambda: TaxonomyImportPreview(
            terms=[], relationship_types=[], relationships=[]
        )
    )


class TaxonomyImportResult(BaseModel):
    success: bool
    glossary_id: int
    summary: str = ""
    error_code: str | None = None
    relationship_types_created: int = 0
    relationship_types_reused: int = 0
    terms_created: int = 0
    terms_reused: int = 0
    relationships_created: int = 0
    relationships_skipped: int = 0
    warnings: list[TaxonomyImportIssue] = Field(default_factory=list)
    errors: list[TaxonomyImportIssue] = Field(default_factory=list)
