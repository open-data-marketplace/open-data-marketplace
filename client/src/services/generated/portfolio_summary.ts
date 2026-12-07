import type { AnnualValueSummary } from './annual_value_summary'

export interface PortfolioSummary {
  total_use_cases: number
  critical_use_cases: number
  expected_annual_value: AnnualValueSummary
  critical_with_dq_risks: number
}
