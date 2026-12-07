import type { AccessRequestProduct } from './access_request_product'

export interface AccessRequestSummary {
  use_case_id: number
  use_case_name: string
  use_case_activity_id: number
  use_case_activity_name: string
  products: AccessRequestProduct[]
}
