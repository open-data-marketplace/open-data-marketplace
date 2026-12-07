// OpenAPI schema: AccessPolicyDocument-Output
import type { TableAccessDecision } from './table_access_decision'
import type { ColumnPolicy } from './column_policy'
import type { RowFilterPolicyOutput } from './row_filter_policy_output'
import type { ProductConditions } from './product_conditions'

export interface AccessPolicyDocumentOutput {
  target?: "mysql" | "databricks" | "source_system"
  tables?: TableAccessDecision[]
  columns?: ColumnPolicy[]
  row_filters?: RowFilterPolicyOutput[]
  product_conditions?: ProductConditions[]
  shared_conditions?: string[]
}
