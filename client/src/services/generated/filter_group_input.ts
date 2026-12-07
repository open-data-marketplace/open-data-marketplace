// OpenAPI schema: FilterGroup-Input
import type { FilterComparison } from './filter_comparison'

export interface FilterGroupInput {
  op: "and" | "or"
  arguments: (FilterComparison | FilterGroupInput)[]
}
