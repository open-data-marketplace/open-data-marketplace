import type { SodaCatalogSelection } from './soda_catalog_selection'
import type { SodaDatasourceOption } from './soda_datasource_option'

export interface SodaCatalogMappingRead {
  revision: string
  targets: SodaCatalogSelection[]
  datasource_ids: string[]
  results: SodaDatasourceOption[]
}
