export interface AssetDataProductSummary {
  id: number
  name: string
  definition: string
  family_id?: number | null
  major_version?: number | null
  current_published_version?: string | null
}
