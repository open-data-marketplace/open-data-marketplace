import type { BusinessLogicalOption } from './business_logical_option'

export interface BusinessLogicalEditor {
  version: string
  model: BusinessLogicalOption | null
  logical: BusinessLogicalOption | null
  logical_count: number
}
