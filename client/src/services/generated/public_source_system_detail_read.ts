import type { ConnectorConfiguration } from './connector_configuration'
import type { PublicSourceScanRead } from './public_source_scan_read'
import type { TechnicalAssetCounts } from './technical_asset_counts'

export interface PublicSourceSystemDetailRead {
  id: number
  code: string
  name: string
  source_type: string
  environment: string | null
  is_active: boolean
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
  sync_status: "succeeded" | "partially_succeeded" | "failed" | "cancelled" | null
  latest_sync_run: PublicSourceScanRead | null
  last_successful_sync_at: string | null
  asset_counts: TechnicalAssetCounts
  relationship_count: number | null
}
