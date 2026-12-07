import type { LineageFile } from './lineage_file'

export interface SourceLineageSettings {
  import_lineage?: boolean
  provider?: "native" | "fixture_file"
  fixture?: LineageFile | null
}
