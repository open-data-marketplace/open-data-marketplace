export interface DomainMaturityMetric {
  key: "product_reuse" | "cde_coverage" | "missing_business_value"
  numerator: number
  denominator: number
  percentage: string | null
}
