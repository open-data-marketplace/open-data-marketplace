export interface AssetMoveItem {
  id: number
  name: string
  source_system_id: number | null
  source_system_name: string
  catalog: string | null
  kind: "catalog" | "schema" | "database"
  child_count: number
}
