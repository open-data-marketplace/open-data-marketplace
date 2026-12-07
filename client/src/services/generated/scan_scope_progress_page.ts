import type { ScanScopeProgress } from './scan_scope_progress'

export interface ScanScopeProgressPage {
  items: ScanScopeProgress[]
  total: number
  available: boolean
}
