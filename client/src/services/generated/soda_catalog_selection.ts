import type { SodaCatalogChoice } from './soda_catalog_choice'

export interface SodaCatalogSelection {
  source_system_id: number
  name: string
  catalogs: SodaCatalogChoice[]
}
