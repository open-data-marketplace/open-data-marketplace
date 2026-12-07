import type { Frequency } from './frequency'
import type { RecurrencePeriod } from './recurrence_period'

export interface BusinessValueSummary {
  type: "quantitative" | "qualitative" | "unregistered"
  benefit_id?: number | null
  name?: string | null
  amount?: string | null
  unit?: string | null
  frequency?: Frequency | null
  recurrence_period?: RecurrencePeriod | null
  additional_benefits?: number
}
