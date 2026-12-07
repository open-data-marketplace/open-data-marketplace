import type { FinalizationProgress } from './finalization_progress'
import type { ScanActivity } from './scan_activity'
import type { CatalogDiscoveryProgress } from './catalog_discovery_progress'
import type { ScanWorkProgress } from './scan_work_progress'
import type { ScanPerformanceRead } from './scan_performance_read'
import type { ScanScopeProgress } from './scan_scope_progress'

export interface ScanProgressRead {
  sequence?: number
  phase?: "queued" | "preparing" | "reading" | "saving" | "lineage" | "reconciling" | "completed" | "failed" | "cancelled"
  finalization?: FinalizationProgress | null
  activities?: ScanActivity[]
  discovery?: CatalogDiscoveryProgress | null
  work?: ScanWorkProgress | null
  performance?: ScanPerformanceRead | null
  current_scope?: ScanScopeProgress | null
  scope_details_available?: boolean
  scope_revision?: number
  started_at?: string | null
  completed_at?: string | null
  run_id: number
  source_system_id: number
  status: "queued" | "running" | "succeeded" | "partially_succeeded" | "failed" | "cancelled"
  job_kind?: string
  quality_metrics_json?: Record<string, number> | null
  assets_discovered: number
  assets_created: number
  assets_updated: number
  assets_unchanged: number
  relationships_created: number
  assets_marked_missing: number
  error_code: string | null
  error_message: string | null
}
