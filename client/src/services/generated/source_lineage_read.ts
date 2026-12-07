import type { LineageFile } from './lineage_file'
import type { LineageCapability } from './lineage_capability'
import type { LineageOutcome } from './lineage_outcome'

export interface SourceLineageRead {
  import_lineage?: boolean
  provider?: "native" | "fixture_file"
  fixture?: LineageFile | null
  capability: LineageCapability
  last_outcome?: LineageOutcome | null
}
