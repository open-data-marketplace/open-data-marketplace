import type { ValueType } from './value_type'
import type { Category } from './category'
import type { Frequency } from './frequency'
import type { RecurrencePeriod } from './recurrence_period'
import type { Impact } from './impact'
import type { BusinessValueSource } from './business_value_source'

export interface BusinessValueResponse {
  name: string
  value_type: ValueType
  category: Category
  estimated_value?: string | null
  unit?: string | null
  frequency: Frequency
  recurrence_period?: RecurrencePeriod | null
  impact: Impact
  description?: string | null
  source: BusinessValueSource
  id: number
  use_case_id: number
  row_version: number
  created_at: string
  updated_at: string
}
