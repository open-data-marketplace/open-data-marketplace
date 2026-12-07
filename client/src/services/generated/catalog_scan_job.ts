import type { CatalogScanMetadata } from './catalog_scan_metadata'
import type { CatalogScanLineage } from './catalog_scan_lineage'
import type { CatalogScanReadiness } from './catalog_scan_readiness'

export interface CatalogScanJob {
  submission_id?: number | null
  submission_outcome?: "created" | "coalesced" | "replayed" | null
  submission_message?: string | null
  id: string
  status: "queued" | "running" | "succeeded" | "partially_succeeded" | "failed" | "cancelled"
  status_url: string
  source_system_id: number
  catalog_id: number
  queued_at: string
  started_at: string | null
  completed_at: string | null
  metadata: CatalogScanMetadata
  lineage: CatalogScanLineage
  readiness: CatalogScanReadiness
  error_code?: string | null
}
