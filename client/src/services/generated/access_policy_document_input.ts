// OpenAPI schema: AccessPolicyDocument-Input
import type { TableAccessDecision } from './table_access_decision'
import type { ColumnPolicy } from './column_policy'
import type { RowFilterPolicyInput } from './row_filter_policy_input'
import type { ProductConditions } from './product_conditions'

export interface AccessPolicyDocumentInput {
  target?: "mysql" | "databricks" | "source_system"
  tables?: TableAccessDecision[]
  columns?: ColumnPolicy[]
  row_filters?: RowFilterPolicyInput[]
  product_conditions?: ProductConditions[]
  shared_conditions?: string[]
}
