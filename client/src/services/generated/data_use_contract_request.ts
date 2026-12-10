// OpenAPI schema: DataUseContractRequest-Input
import type { ReviewedRequestScopeInput } from './reviewed_request_scope_input'

export interface DataUseContractRequest {
  purpose: string
  justification: string
  start_date: string
  end_date?: string | null
  use_case_activity_id: number
  data_product_ids: number[]
  reviewed_scope?: ReviewedRequestScopeInput | null
}
