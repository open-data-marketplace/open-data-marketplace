import type { ReviewedRequestScope } from './reviewed_request_scope'

export interface DataUseContractRequest {
  purpose: string
  justification: string
  start_date: string
  end_date?: string | null
  use_case_activity_id: number
  data_product_ids: number[]
  reviewed_scope?: ReviewedRequestScope | null
}
