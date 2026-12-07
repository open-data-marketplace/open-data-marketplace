import type { FindUnusedDataProductsResponse } from './find_unused_data_products_response'

export interface ConsumptionInsightsBlock {
  kind?: "consumption_insights"
  data: FindUnusedDataProductsResponse
}
