export interface AssetTypeCreate {
  code: string
  name: string
  description?: string | null
  icon?: string | null
  is_active?: boolean
  sort_order?: number
}
