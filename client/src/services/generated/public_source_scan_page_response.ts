import type { PublicSourceScanRead } from './public_source_scan_read'

export interface PublicSourceScanPageResponse {
  items: PublicSourceScanRead[]
  total: number
}
