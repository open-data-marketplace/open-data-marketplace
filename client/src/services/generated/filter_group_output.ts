// OpenAPI schema: FilterGroup-Output
import type { FilterComparison } from './filter_comparison'

export interface FilterGroupOutput {
  op: "and" | "or"
  arguments: (FilterComparison | FilterGroupOutput)[]
}
