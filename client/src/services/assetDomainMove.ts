import { request } from './auth'
import type { AssetDomainMoveConfirmation } from './generated/asset_domain_move_confirmation'
import type { AssetDomainMovePreview } from './generated/asset_domain_move_preview'
import type { AssetDomainMoveSelection } from './generated/asset_domain_move_selection'

// Both requests carry the viewed Domain boundary so the server can enforce the same branch.
export function previewAssetDomainMove(
  branchId: number,
  assetId: number,
  selection: AssetDomainMoveSelection,
  signal: AbortSignal,
) {
  return request<AssetDomainMovePreview>(
    `/domains/${branchId}/data-assets/${assetId}/domain-move/preview`,
    'POST',
    selection,
    undefined,
    signal,
  )
}

// Confirmation applies only the exact handover reviewed for this selection.
export function confirmAssetDomainMove(
  branchId: number,
  assetId: number,
  confirmation: AssetDomainMoveConfirmation,
) {
  return request<void>(
    `/domains/${branchId}/data-assets/${assetId}/domain-move/confirm`,
    'POST',
    confirmation,
  )
}
