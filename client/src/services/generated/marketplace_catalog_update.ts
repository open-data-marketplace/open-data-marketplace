import type { MarketplaceCatalogRow } from './marketplace_catalog_row'

export interface MarketplaceCatalogUpdate {
  revision: string
  domains: MarketplaceCatalogRow[]
}
