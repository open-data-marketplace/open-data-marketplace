import type { BusinessTermResponse } from './business_term_response'
import type { BusinessOriginOwner } from './business_origin_owner'

export interface BusinessTermPage {
  items: BusinessTermResponse[]
  total: number
  origin_counts: Record<string, number>
  used_in_counts: Record<string, number>
  kind_counts: Record<string, number>
  status_counts: Record<string, number>
  owners: BusinessOriginOwner[]
  letters: string[]
}
