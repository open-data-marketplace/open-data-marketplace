import type { SodaReconciliationCheck } from './soda_reconciliation_check'

export interface SodaReconciliationPreview {
  catalog_asset_id: number
  missing_checks: SodaReconciliationCheck[]
  complete_inventory: boolean
  confirmation: string | null
}
