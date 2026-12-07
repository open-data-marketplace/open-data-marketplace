import type { DataUseContractOverviewItem } from './data_use_contract_overview_item'

export interface DataUseContractOverviewPage {
  items: DataUseContractOverviewItem[]
  total: number
  page: number
  page_size: number
  total_pages: number
}
