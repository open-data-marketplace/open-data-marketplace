export interface AnnualValueSummary {
  amount: string | null
  currency: string | null
  complete: boolean
  eligible_benefits: number
  excluded_benefits: number
  use_cases_without_eligible_value: number
  reason: string | null
}
