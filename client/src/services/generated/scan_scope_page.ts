import type { ScanScopeItem } from './scan_scope_item'

export interface ScanScopePage {
  domain_id: number
  items: ScanScopeItem[]
  total: number
  offset: number
  limit: number
}
