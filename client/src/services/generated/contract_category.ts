export interface ContractCategory {
  code: "no_contract_associations" | "future_contract" | "expired_contract" | "pending_product_approval" | "rejected_evidence" | "proposed_contract" | "inactive_consuming_use_case"
  definition: string
  product_total: number
}
