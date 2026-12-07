export interface BusinessValueEvidence {
  business_value_id: number
  name: string
  value_type: string
  category: string
  estimated_value: string | null
  unit: string | null
  frequency: string
  recurrence_period: string | null
  impact: string
  source: string
  meaningful: boolean
  failed_checks: ("invalid_measurement" | "invalid_recurrence" | "no_informative_name_or_description")[]
}
