import type { ReconciliationProductImpact } from './reconciliation_product_impact'

export interface ReconciliationImpact {
  path: string[]
  counts: Record<string, number>
  products: ReconciliationProductImpact[]
  can_confirm_removal: boolean
  token: string
}
