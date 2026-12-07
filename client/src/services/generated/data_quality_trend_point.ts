export interface DataQualityTrendPoint {
  date: string
  average_score: string | null
  assessed_assets: number
  total_assets: number
  coverage: string
  rag_status?: "green" | "amber" | "red" | "unknown" | null
  assessed_at?: string | null
}
