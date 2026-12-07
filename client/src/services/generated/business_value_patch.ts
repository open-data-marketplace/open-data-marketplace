import type { ValueType } from './value_type'
import type { Category } from './category'
import type { Frequency } from './frequency'
import type { RecurrencePeriod } from './recurrence_period'
import type { Impact } from './impact'
import type { BusinessValueSource } from './business_value_source'

export interface BusinessValuePatch {
  name?: string | null
  value_type?: ValueType | null
  category?: Category | null
  estimated_value?: number | string | null
  unit?: string | null
  frequency?: Frequency | null
  recurrence_period?: RecurrencePeriod | null
  impact?: Impact | null
  description?: string | null
  source?: BusinessValueSource | null
}
