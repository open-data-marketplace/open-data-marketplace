export interface FinalizationProgress {
  epoch: number
  phase: string
  enumerated: boolean
  identity_validated: boolean
  applied: boolean
  reconciled: boolean
  coverage_completed: boolean
  lineage_pending: boolean
  compatibility_pending: boolean
  required_complete: boolean
}
