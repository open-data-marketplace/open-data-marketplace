import type { AssetEditTypeReference } from './asset_edit_type_reference'
import type { AssetEditReference } from './asset_edit_reference'
import type { AssetEditOwner } from './asset_edit_owner'

export interface AssetEditRead {
  id: number
  name: string
  display_name: string | null
  external_qualified_name: string | null
  asset_type: AssetEditTypeReference
  source_system: AssetEditReference | null
  status: 'active' | 'deprecated' | 'archived' | 'missing'
  description: string | null
  owner: AssetEditOwner | null
  updated_at: string
}
