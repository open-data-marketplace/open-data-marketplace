export interface ContractDiagnosticsRequest {
  domain_ids?: number[] | null
  domain_scope?: "direct" | "descendants"
  include_enterprise_shared?: boolean | null
  include_unassigned?: boolean | null
  page?: number
  page_size?: number
  sort_order?: "asc" | "desc"
  category?: "no_contract_associations" | "future_contract" | "expired_contract" | "pending_product_approval" | "rejected_evidence" | "proposed_contract" | "inactive_consuming_use_case" | null
  sort_by?: "display_name" | "id"
  evidence_limit?: number
}
