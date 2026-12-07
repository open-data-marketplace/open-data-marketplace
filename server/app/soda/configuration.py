"""Soda connection options without dependencies on general connection requests."""

from typing import Annotated, Literal, Self

from pydantic import Field, StringConstraints, field_validator, model_validator

from app.source_systems.connection_options import _RedactedConnectionModel

# Soda labels use the same bounded names as saved Source System configuration.
Name = Annotated[str, StringConstraints(min_length=1, max_length=255)]


class SodaBusinessRuleMapping(_RedactedConnectionModel):
    # Map a Soda check attribute's standard code to stable Marketplace rule identities.
    attribute: Name
    standard_codes: dict[
        Name,
        Annotated[
            list[Annotated[str, Field(min_length=1, max_length=100)]],
            Field(min_length=1, max_length=100),
        ],
    ] = Field(min_length=1, max_length=100)


SodaCatalogId = Annotated[int, Field(strict=True, gt=0)]
SodaMappingIssue = Literal["ambiguous", "excluded", "not_mapped"]


class SodaTargetConnection(_RedactedConnectionModel):
    source_system_id: SodaCatalogId
    selected_catalog_ids: list[SodaCatalogId] = Field(max_length=10000)

    @field_validator("selected_catalog_ids")
    @classmethod
    def unique_catalogs(cls, ids: list[int]) -> list[int]:
        if len(set(ids)) != len(ids):
            raise ValueError("A catalog can only be selected once")
        return ids


class SodaConnectionOptions(_RedactedConnectionModel):
    datasource_ids: list[Name] = Field(default_factory=list, max_length=100)
    catalog_asset_ids: dict[str, Annotated[int, Field(strict=True, gt=0)]] | None = None
    datasource_names: dict[str, Name] = Field(default_factory=dict, max_length=100)
    business_rule_mapping: SodaBusinessRuleMapping | None = None
    target_connections: list[SodaTargetConnection] | None = Field(
        default=None, max_length=100
    )
    selected_catalog_locators: dict[str, str] | None = None
    catalog_mapping_issues: dict[str, SodaMappingIssue] | None = None

    @model_validator(mode="after")
    def mapping_selection(self) -> Self:
        # A mapping always identifies both its destination and explicitly selected Soda datasources.
        if self.datasource_ids and not self.target_connections:
            raise ValueError(
                "Select Unity Catalog connections for the Soda datasources"
            )
        if self.target_connections is not None:
            ids = [target.source_system_id for target in self.target_connections]
            if len(set(ids)) != len(ids):
                raise ValueError("Select each target connection only once")
        if self.catalog_mapping_issues is not None and not set(
            self.catalog_mapping_issues
        ).issubset(self.datasource_ids):
            raise ValueError(
                "Mapping outcomes must belong to selected Soda datasources"
            )
        if len(set(self.datasource_ids)) != len(self.datasource_ids):
            raise ValueError("Soda datasource IDs must be unique")
        if self.catalog_asset_ids is not None and not set(
            self.catalog_asset_ids
        ).issubset(self.datasource_ids):
            raise ValueError(
                "Catalog relationships must belong to selected Soda datasources"
            )
        if not set(self.datasource_names).issubset(self.datasource_ids):
            raise ValueError("Names must belong to selected Soda datasources")
        return self
