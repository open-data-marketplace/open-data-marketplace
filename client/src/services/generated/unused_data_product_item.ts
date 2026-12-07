import type { ConsumingUseCase } from './consuming_use_case'

export interface UnusedDataProductItem {
  data_product_id: number
  data_product_name: string
  data_product_url: string
  data_product_status: string
  data_domain_id: number
  data_domain_name: string
  finding_type: "no_consumption_evidence" | "limited_consumption_evidence"
  consuming_use_case_count: number
  linked_active_use_case_count: number
  approved_contract_count: number
  implemented_contract_count: number
  consuming_use_cases: ConsumingUseCase[]
  consuming_use_cases_truncated: boolean
  reason: string
  recommendation: string
}
