export interface ConsumingUseCase {
  use_case_id: number
  use_case_name: string
  use_case_url: string
  evidence_sources: ("discovery_link" | "approved_contract")[]
}
