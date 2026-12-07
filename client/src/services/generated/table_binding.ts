import type { ColumnBinding } from './column_binding'

export interface TableBinding {
  data_product_id: number
  table_asset_id: number
  odcs_object_id: string
  canonical_location: string | null
  classification_code: "UNCLASSIFIED" | "PUBLIC" | "INTERNAL" | "CONFIDENTIAL" | "HIGHLY_CONFIDENTIAL"
  columns?: ColumnBinding[]
}
