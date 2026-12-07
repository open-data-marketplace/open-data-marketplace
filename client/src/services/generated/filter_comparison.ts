export interface FilterComparison {
  op: "eq" | "ne" | "gt" | "gte" | "lt" | "lte" | "in" | "not_in" | "is_null" | "is_not_null"
  column_asset_id: number
  parameter?: string | null
}
