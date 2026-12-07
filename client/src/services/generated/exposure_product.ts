export interface ExposureProduct {
  id: number
  name: string
  rag_status: "red" | "amber" | "green" | "unknown"
  monitoring_gap: boolean
}
