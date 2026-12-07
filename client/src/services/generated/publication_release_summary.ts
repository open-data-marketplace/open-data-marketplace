import type { PublicationActor } from './publication_actor'
import type { ReleaseProvenance } from './release_provenance'

export interface PublicationReleaseSummary {
  id: number
  data_product_id: number
  version: string
  published_at: string
  publisher: PublicationActor | null
  channel: "api" | "mcp" | "native_assistant" | "steward_ui"
  provenance: ReleaseProvenance | null
  change_summary?: string[]
  compatibility: string
}
