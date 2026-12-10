export interface TagOverviewItem {
  id: number
  name: string
  description: string | null
  color: string | null
  is_active: boolean
  asset_count: number
}
