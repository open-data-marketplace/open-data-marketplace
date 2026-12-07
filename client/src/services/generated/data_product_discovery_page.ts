import type { DataProductDiscoveryItem } from './data_product_discovery_item'
import type { DataProductFacets } from './data_product_facets'
import type { DataProductQualityCounts } from './data_product_quality_counts'
import type { DataProductCatalogSummary } from './data_product_catalog_summary'
import type { DataProductFamilyGroup } from './data_product_family_group'

export interface DataProductDiscoveryPage {
  items: DataProductDiscoveryItem[]
  total: number
  catalogue_total: number
  facets: DataProductFacets
  quality_counts?: DataProductQualityCounts | null
  summary?: DataProductCatalogSummary
  family_count?: number
  groups?: DataProductFamilyGroup[]
  pagination_total?: number
  pagination_unit?: "entries" | "families"
}
