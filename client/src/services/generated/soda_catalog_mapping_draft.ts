import type { SodaTargetConnection } from './soda_target_connection'

export interface SodaCatalogMappingDraft {
  revision: string
  target_connections: SodaTargetConnection[]
  datasource_ids: string[]
  selected_catalog_locators: Record<string, string>
}
