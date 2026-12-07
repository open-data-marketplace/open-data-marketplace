export interface HistoryChange {
  field: string
  label: string
  before: string | null
  after: string | null
  kind?: "text" | "date" | "value"
}
