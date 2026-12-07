export interface DataProductBusinessTerm {
  id: number
  data_product_id: number
  business_term_id: number
  business_term_name: string
  business_term_definition: string
  glossary_id: number
  state: "draft" | "published" | "retired"
  pending_retirement: boolean
  introduced_revision_id: number | null
  retired_revision_id: number | null
  created_by_user_id: number
  updated_by_user_id: number
  row_version: number
  created_at: string
  updated_at: string
}
