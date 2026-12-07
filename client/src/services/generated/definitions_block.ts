import type { KPIDefinition } from './kpidefinition'

export interface DefinitionsBlock {
  kind?: "definitions"
  data: KPIDefinition[]
}
