import type { SourceSystemCatalogueRead } from './source_system_catalogue_read'

export interface PublicSourceSystemPageResponse {
  items: SourceSystemCatalogueRead[]
  total: number
}
