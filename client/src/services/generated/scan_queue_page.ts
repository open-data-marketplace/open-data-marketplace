import type { ScanQueueItem } from './scan_queue_item'
import type { ScanQueueSource } from './scan_queue_source'
import type { ScanQueueSummary } from './scan_queue_summary'

export interface ScanQueuePage {
  items: ScanQueueItem[]
  total: number
  selected_source?: ScanQueueSource | null
  summary: ScanQueueSummary
  as_of: string
  day_started_at: string
}
