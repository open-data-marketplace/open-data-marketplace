export interface DataProductUpdate {
  name?: string | null
  definition?: string | null
  type?: "source-system aligned" | "subject-oriented" | "use case-specific" | null
  update_frequency?: "real-time" | "hourly" | "daily" | "weekly" | "monthly" | "one-off extract" | null
  data_product_owner_id?: number | null
  domain_id?: number | null
  certification_status?: boolean | null
  icon?: string | null
  status?: "ideation" | "design" | "build" | "published" | "contained" | "retired" | null
  publication_version?: string | null
}
