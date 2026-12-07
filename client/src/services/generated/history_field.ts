export interface HistoryField {
  field: string
  label: string
  value: string | null
  kind?: "text" | "date" | "value"
}
