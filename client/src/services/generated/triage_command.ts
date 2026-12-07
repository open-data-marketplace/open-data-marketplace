export interface TriageCommand {
  expected_version: number
  category?: "QUALITY" | "COVERAGE" | "SEMANTICS" | "GOVERNANCE" | "PRODUCT_CONTRACT" | "ACCESS" | null
  owner_id: number
  acceptance_criteria: string
}
