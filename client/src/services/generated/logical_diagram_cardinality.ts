export interface LogicalDiagramCardinality {
  value: "ZERO_OR_ONE" | "EXACTLY_ONE" | "ZERO_OR_MANY" | "ONE_OR_MANY" | "MANY" | "UNSPECIFIED"
  minimum: number | null
  maximum: number | null
  maximum_is_unbounded: boolean
}
