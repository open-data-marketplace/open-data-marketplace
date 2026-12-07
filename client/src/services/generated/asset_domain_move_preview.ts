import type { AssetDomainMoveBlocker } from './asset_domain_move_blocker'

export interface AssetDomainMovePreview {
  current_path: string
  destination_path: string
  column_count: number
  blockers: AssetDomainMoveBlocker[]
  token: string | null
}
