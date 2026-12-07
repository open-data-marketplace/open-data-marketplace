export interface ColumnBinding {
  column_asset_id: number
  odcs_property_id: string
  canonical_location: string | null
  classification_code: "UNCLASSIFIED" | "PUBLIC" | "INTERNAL" | "CONFIDENTIAL" | "HIGHLY_CONFIDENTIAL"
}
