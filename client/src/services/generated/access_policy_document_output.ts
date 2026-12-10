// OpenAPI schema: AccessPolicyDocument-Output
import type { TableAccessDecision } from './table_access_decision'
import type { BundleDecision } from './bundle_decision'
import type { ColumnPolicy } from './column_policy'
import type { RowFilterPolicyOutput } from './row_filter_policy_output'
import type { ProductConditions } from './product_conditions'

export interface AccessPolicyDocumentOutput {
  target?: "mysql" | "databricks" | "source_system"
  tables?: TableAccessDecision[]
  bundles?: BundleDecision[]
  columns?: ColumnPolicy[]
  row_filters?: RowFilterPolicyOutput[]
  product_conditions?: ProductConditions[]
  shared_conditions?: string[]
}
