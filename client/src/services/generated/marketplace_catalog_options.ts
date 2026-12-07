export interface MarketplaceCatalogOptions {
  catalogs: string[]
  eligible_domain_ids: number[]
  catalogs_by_domain: Record<string, string[]>
}
