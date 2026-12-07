export interface ManualAssetEditorRow {
  description?: string | null
  data_type?: string | null
  nullable?: boolean | null
  ordinal_position?: number | null
  id: number
  global_asset_name: string
  parent_global_asset_name: string | null
  asset_type: "table" | "view" | "column"
  status: "active" | "deprecated" | "archived" | "missing"
  version: string
  name: string
}
