import type { LogicalLinkOption } from './logical_link_option'

export interface LogicalLinkEditor {
  collection?: LogicalLinkOption | null
  database?: LogicalLinkOption | null
  schema_scope?: LogicalLinkOption | null
  row_version: number
  business: LogicalLinkOption | null
  physical: LogicalLinkOption | null
  business_count: number
  physical_count: number
}
