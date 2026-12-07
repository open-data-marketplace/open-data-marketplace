import type { AssetMoveConflict } from './asset_move_conflict'

export interface AssetMoveValidation {
  valid: boolean
  conflicts: AssetMoveConflict[]
  validation_token?: string | null
}
