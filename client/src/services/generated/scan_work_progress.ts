export interface ScanWorkProgress {
  unit: "tables" | "views" | "relations" | "collections" | "datasets" | "observations"
  total: number
  completed: number
}
