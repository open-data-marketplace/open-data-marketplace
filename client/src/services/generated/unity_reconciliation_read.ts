import type { UnityReconciliationFinding } from './unity_reconciliation_finding'

export interface UnityReconciliationRead {
  findings: UnityReconciliationFinding[]
  evidence_available: boolean
}
