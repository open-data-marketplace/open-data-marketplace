import type { LineageObservation } from './lineage_observation'

export interface LineageFile {
  version: 1
  provider_id: string
  complete?: boolean
  observations: LineageObservation[]
}
