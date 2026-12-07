export interface ProductMajorSummary {
  id: number
  name: string
  major_version: number
  environment: string
  predecessor_id: number | null
  current_published_version: string | null
  status: "ideation" | "design" | "build" | "published" | "contained" | "retired"
  is_viewing?: boolean
  is_latest_major?: boolean
}
