export interface DataProductCreate {
  data_format?: "structured" | "unstructured"
  name: string
  definition: string
  type: "source-system aligned" | "subject-oriented" | "use case-specific"
  update_frequency: "real-time" | "hourly" | "daily" | "weekly" | "monthly" | "one-off extract"
  data_product_owner_id: number
  domain_id: number
  certification_status: boolean
  icon?: string
  status?: "ideation" | "design" | "build" | "published" | "contained" | "retired"
  predecessor_id?: number | null
  exposed_asset_ids?: number[] | null
}
