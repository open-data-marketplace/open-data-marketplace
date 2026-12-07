import { request } from './auth'
import type { MarketplaceCatalogOptions } from './generated/marketplace_catalog_options'
import type { MarketplaceCatalogSettings } from './generated/marketplace_catalog_settings'
import type { MarketplaceCatalogUpdate } from './generated/marketplace_catalog_update'

// Keep assignments and live Unity Catalog inventory scoped to the Source registration.
const path = (sourceId: number) => `/source-systems/${sourceId}/marketplace-catalogs`

export const getMarketplaceCatalogSettings = (sourceId: number) =>
  request<MarketplaceCatalogSettings>(path(sourceId), 'GET')

export const getMarketplaceCatalogOptions = (sourceId: number) =>
  request<MarketplaceCatalogOptions>(`${path(sourceId)}/available`, 'GET')

export const saveMarketplaceCatalogSettings = (sourceId: number, data: MarketplaceCatalogUpdate) =>
  request<MarketplaceCatalogSettings>(path(sourceId), 'PUT', data)
