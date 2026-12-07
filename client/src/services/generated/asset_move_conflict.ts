export interface AssetMoveConflict {
  kind: "catalog" | "schema" | "database"
  name: string
  message: string
}
