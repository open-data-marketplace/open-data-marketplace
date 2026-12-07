import type { DataUseContractOverviewDomain } from './data_use_contract_overview_domain'
import type { DataProductAssetOverviewItem } from './data_product_asset_overview_item'

export interface DataUseContractOverviewDataProduct {
  id: number
  name: string
  description: string
  domain: DataUseContractOverviewDomain
  asset_overview: DataProductAssetOverviewItem[]
}
