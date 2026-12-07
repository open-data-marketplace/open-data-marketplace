export interface FilterPreviewAsset {
  identity: string
  catalog: string | null
  namespace: string | null
  name: string
  matched_by: string
  inherited?: boolean
}
