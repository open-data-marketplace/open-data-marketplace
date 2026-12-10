// OpenAPI schema: DataUseContractRequest-Output
import type { ReviewedRequestScopeOutput } from './reviewed_request_scope_output'

export interface DataUseContractRequestOutput {
  purpose: string
  justification: string
  start_date: string
  end_date?: string | null
  use_case_activity_id: number
  data_product_ids: number[]
  reviewed_scope?: ReviewedRequestScopeOutput | null
}
