export interface QualityExposure {
  status: "at_risk" | "attention" | "healthy" | "not_monitored" | "no_data_products"
  label: string
  total_data_products: number
  red_products: number
  amber_products: number
  green_products: number
  unmonitored_products: number
  monitoring_gap_products: number
}
