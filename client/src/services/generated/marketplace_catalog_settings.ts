import type { MarketplaceCatalogRow } from './marketplace_catalog_row'

export interface MarketplaceCatalogSettings {
  revision: string
  domains: MarketplaceCatalogRow[]
}
