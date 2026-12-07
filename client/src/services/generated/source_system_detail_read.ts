import type { ConnectorConfiguration } from './connector_configuration'
import type { SourceSystemSyncRunRead } from './source_system_sync_run_read'
import type { TechnicalAssetCounts } from './technical_asset_counts'

export interface SourceSystemDetailRead {
  id: number
  code: string
  name: string
  source_type: string
  environment: string | null
  is_active: boolean
  active_scan_policy_id?: number | null
  application_domain_id?: number | null
  application_domain_name?: string | null
  data_domain_id?: number | null
  data_domain_name?: string | null
  description: string | null
  external_url: string | null
  application_owner_id: number | null
  asset_count: number
  created_at: string
  updated_at: string
  connector_configuration?: ConnectorConfiguration | null
  connection_configured: boolean
  credentials_configured: boolean
  connection_health: "not_configured" | "untested" | "succeeded" | "failed"
  last_connection_test_at: string | null
  sync_status: "queued" | "running" | "succeeded" | "partially_succeeded" | "failed" | "cancelled" | null
  latest_sync_run: SourceSystemSyncRunRead | null
  active_sync_run?: SourceSystemSyncRunRead | null
  last_successful_sync_at: string | null
  next_scheduled_sync_at: string | null
  asset_counts: TechnicalAssetCounts
  relationship_count: number | null
}
