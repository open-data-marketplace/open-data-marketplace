import type { ScanHistoryRead } from './scan_history_read'

export interface ScanHistoryPage {
  items: ScanHistoryRead[]
  total: number
}
