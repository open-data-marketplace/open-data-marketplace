import type { LineageIdentity } from './lineage_identity'

export interface LineageObservation {
  upstream: LineageIdentity
  downstream: LineageIdentity
  observation_id?: string | null
  evidence?: string | null
}
