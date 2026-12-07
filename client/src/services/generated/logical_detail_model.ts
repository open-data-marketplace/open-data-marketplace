import type { LogicalDetailDomain } from './logical_detail_domain'

export interface LogicalDetailModel {
  id: number
  name: string
  code: string
  description: string | null
  version: string | null
  status: 'draft' | 'published' | 'retired'
  data_domain: LogicalDetailDomain | null
  application_domain: LogicalDetailDomain | null
}
