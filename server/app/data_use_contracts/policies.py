"""Storage contracts for reviewed access policies; no executable SQL is accepted."""

from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator

from app.data_use_contracts.filter_predicates import FilterExpression, validate_values

AssetId = Annotated[int, Field(gt=0)]
NonBlank = Annotated[str, Field(min_length=1)]
Scalar = str | int | float | bool | None


class PolicyModel(BaseModel):
    # Reject unrecognized instructions rather than silently retaining executable fragments.
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Author(PolicyModel):
    user_id: AssetId | None = None
    agent_id: AssetId | None = None

    @model_validator(mode="after")
    def one_identity(self) -> Self:
        # Stable agents are attributed independently of the administrator issuing credentials.
        if (self.user_id is None) == (self.agent_id is None):
            raise ValueError("Exactly one author identity is required")
        return self


class MaskPolicy(PolicyModel):
    # Identifiers and parameter schemas must be resolved against an approved registry at persistence time.
    policy_id: NonBlank
    version: NonBlank
    parameters: dict[str, JsonValue] = Field(default_factory=dict)
    expected_output_type: NonBlank | None = None
    scope: NonBlank
    reason: NonBlank


class ColumnPolicy(PolicyModel):
    column_asset_id: AssetId
    action: Literal["include", "exclude", "mask"]
    mask: MaskPolicy | None = None
    # New per-column explanations preserve legacy fingerprint encoding when absent.
    reason: NonBlank | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @model_validator(mode="after")
    def masking_details(self) -> Self:
        # Include and exclude decisions cannot smuggle in a second masking instruction.
        if (self.action == "mask") != (self.mask is not None):
            raise ValueError("Only mask actions require masking policy details")
        return self


class Predicate(PolicyModel):
    # A bounded conjunction/disjunction of comparisons covers row restrictions without raw SQL.
    column_asset_id: AssetId
    operator: Literal[
        "eq", "ne", "lt", "le", "gt", "ge", "in", "not_in", "is_null", "is_not_null"
    ]
    parameter: NonBlank | None = None

    @model_validator(mode="after")
    def parameter_required(self) -> Self:
        # Null checks take no value; every other comparison uses a named parameter.
        if (self.operator in {"is_null", "is_not_null"}) != (self.parameter is None):
            raise ValueError("Comparison parameter does not match operator")
        return self


class RowFilter(PolicyModel):
    action: Literal["filter"] = "filter"
    table_asset_id: AssetId
    combinator: Literal["and", "or"] = "and"
    predicates: list[Predicate] = Field(default_factory=list, max_length=100)
    # Stable filter identity and grouped predicates are additive to legacy flat filters.
    filter_id: str | None = Field(default=None, exclude_if=lambda value: value is None)
    expression: FilterExpression | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    parameters: dict[str, Scalar | list[Scalar]] = Field(default_factory=dict)
    reason: NonBlank
    author: Author

    @model_validator(mode="after")
    def validate_parameters(self) -> Self:
        # Each saved filter uses one unambiguous representation; old flat policies remain valid.
        if self.expression is not None:
            if self.predicates:
                raise ValueError("Choose grouped or legacy predicates, not both")
            validate_values(self.expression, self.parameters)
            return self
        if not self.predicates:
            raise ValueError("A row filter needs at least one predicate")
        # Only declared predicate parameters are retained; list values belong to membership tests.
        if set(self.parameters) != {
            p.parameter for p in self.predicates if p.parameter is not None
        }:
            raise ValueError("Parameters must match the predicate references")
        for predicate in self.predicates:
            if predicate.parameter is not None:
                value = self.parameters[predicate.parameter]
                if (predicate.operator in {"in", "not_in"}) != isinstance(value, list):
                    raise ValueError("Membership predicates require list parameters")
                if value is None or value == []:
                    raise ValueError(
                        "Use null predicates or nonempty comparison values"
                    )
        return self


class TablePolicy(PolicyModel):
    table_asset_id: AssetId
    # Omission retains legacy Include behavior and historical approval fingerprints.
    action: Literal["include", "exclude"] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    reason: NonBlank | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    columns: list[ColumnPolicy] = Field(default_factory=list)
    row_filters: list[RowFilter] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_table(self) -> Self:
        # A column has one unambiguous projection decision within its table.
        ids = [column.column_asset_id for column in self.columns]
        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate column policy")
        if any(row.table_asset_id != self.table_asset_id for row in self.row_filters):
            raise ValueError("Row filter belongs to another table")
        return self


class ProductScope(PolicyModel):
    data_product_id: AssetId
    tables: list[TablePolicy] = Field(default_factory=list)
    conditions: list[NonBlank] = Field(default_factory=list)
    # An addendum records the responsible author's identity and explanation alongside the scope.
    author: Author
    reason: NonBlank

    @model_validator(mode="after")
    def unique_tables(self) -> Self:
        # Repeated table scopes would make a product approval ambiguous.
        ids = [table.table_asset_id for table in self.tables]
        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate table scope")
        return self


class AddendumChange(PolicyModel):
    # The containing immutable revision supplies the resulting revision ID without a mutable duplicate.
    actor: Author
    data_product_id: AssetId
    table_asset_id: AssetId | None = None
    column_asset_id: AssetId | None = None
    operation: NonBlank
    before: JsonValue
    after: JsonValue
    reason: NonBlank
    timestamp: NonBlank


class AccessPolicies(PolicyModel):
    changes: list[AddendumChange] = Field(
        default_factory=list, exclude_if=lambda value: not value
    )
    schema_version: Literal[1] = 1
    shared_conditions: list[NonBlank] = Field(default_factory=list)
    products: list[ProductScope] = Field(default_factory=list)

    @model_validator(mode="after")
    def unique_products(self) -> Self:
        # Product fingerprints must resolve to exactly one scope.
        ids = [product.data_product_id for product in self.products]
        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate product scope")
        return self
