import type { UnusedDataProductItem } from './unused_data_product_item'
import type { ConsumptionMetadata } from './consumption_metadata'

export interface FindUnusedDataProductsResponse {
  items: UnusedDataProductItem[]
  metadata: ConsumptionMetadata
  limitations: string[]
}
