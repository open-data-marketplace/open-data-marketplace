import type { CatalogScanCounts } from './catalog_scan_counts'

export interface CatalogScanMetadata {
  outcome: "queued" | "running" | "complete" | "partial" | "failed" | "cancelled"
  target_observed: boolean
  complete: boolean
  counts: CatalogScanCounts
}
