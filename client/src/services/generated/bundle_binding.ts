import type { BundleLocation } from './bundle_location'

export interface BundleBinding {
  data_product_id: number
  bundle_asset_id: number
  release_id: number
  odcs_object_id?: string | null
  release_version: string
  data_format?: "unstructured"
  kind: "volume" | "directory"
  logical_name: string
  qualified_name: string
  format?: "okf"
  location?: BundleLocation | null
  entry_point?: "index.md" | null
  validation_evidence?: "okf-validation.json" | null
  inclusion_scope?: "recursive" | null
  description?: string | null
  classification_code?: "UNCLASSIFIED" | "PUBLIC" | "INTERNAL" | "CONFIDENTIAL" | "HIGHLY_CONFIDENTIAL"
}
