import type { DataProductPredecessorChoice } from './data_product_predecessor_choice'

export interface DataProductPredecessorPage {
  items: DataProductPredecessorChoice[]
  total: number
  offset: number
  limit: number
}
